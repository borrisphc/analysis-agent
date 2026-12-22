"""三組評估 —— Naive RAG / Rerank RAG / Corrective RAG(CRAG),用 openevals 比一次。

    python -m scripts.eval_agent plan   --seeds 1
    python -m scripts.eval_agent dry    --seeds 1 --questions all --groups A,B,C
    python -m scripts.eval_agent run    --seeds 1 --questions hitl_main --groups C --judges correctness [--yes]
    python -m scripts.eval_agent score  eval_results/<資料夾> [--judges none|correctness|all] [--fake-judge]
    python -m scripts.eval_agent report eval_results/<資料夾>
    python -m scripts.eval_agent merge  eval_results/<輸出資料夾> eval_results/<資料夾1> eval_results/<資料夾2> ... [--program-only]

三組只差在檢索與 crag,其餘(題目、模型、上限)都一樣:
    A Naive RAG              向量檢索,不做 Rerank;crag 關閉
    B Rerank RAG             向量檢索 + Rerank;crag 關閉
    C Corrective RAG(CRAG)   向量檢索 + Rerank;crag 開啟

dry 用假的模型(照標準解回應)跑完整條路,不用金鑰;run 才呼叫 Grok,沒加 --yes 只印計畫、
查一次模型清單(不生成,不算用掉機會)。題目原文照前端 suggestionsFor 的規則產生,
正解取 analysis/reference.py 的標準解 —— 都是程式算的,不靠 LLM。

先存後算:每次執行先寫逐字紀錄與 results.json,指標之後只讀紀錄就能重算(score),
不必為了改指標重跑 Agent。時間由這支腳本從外面量(timing.json),框架不改。

金鑰只從 secrets.toml 讀(TOML 不讀註解行),不印設定物件(ProviderConfig 的 repr 會帶出金鑰);
寫檔前把金鑰字串遮掉,跑完掃描整個輸出資料夾,找到就刪檔並報錯。
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analysis.reference import KEEP, solve   # noqa: E402
from domain.prompts import TOOL_SPECS   # noqa: E402
from domain.seeds import SEEDS   # noqa: E402
from domain.synth import Config as SynthConfig   # noqa: E402
from knowledge.index import Index, method_catalog   # noqa: E402
from knowledge.rerank import default_reranker   # noqa: E402
from knowledge.store import Store   # noqa: E402
from orchestrator import checkpoint as ckpt   # noqa: E402
from orchestrator import record as rec   # noqa: E402
from orchestrator import roles   # noqa: E402
from orchestrator.config import ProviderConfig, Runtime, load_config   # noqa: E402
from orchestrator.graph import Runner   # noqa: E402
from orchestrator.nodes._ask import Callbacks   # noqa: E402
from orchestrator.providers import STOP_END, ToolCall, Turn, build_provider   # noqa: E402
from tools.interface import Analysis, prepare_data   # noqa: E402

OUT_DIR = ROOT / "eval_results"
PREBUILT = ROOT / "analysis" / "prebuilt"
PROVIDER = "grok"
MODEL = "grok-4.20-0309-reasoning"
MAX_TOOL_TURNS = 15
TOKEN_CAP = 800_000          # 每題(含 HITL 兩輪)輸入+輸出+推理 token 的上限
HITL_REPLY = "可以"
EXAMPLE_SEEDS = {9, 19}      # 解題範例 s09_*、s19_* 用的資料組,不拿來評估
FAKE_KEY = "xai-DRY-RUN-FAKE-KEY-0000000000"

GROUPS = {   # 代號: (正式名稱, 做 Rerank, crag)
    "A": ("Naive RAG", False, False),
    "B": ("Rerank RAG", True, False),
    "C": ("Corrective RAG(CRAG)", True, True),
}
QUESTION_KEYS = ("hitl_main", "hitl_directed", "direct_lines", "direct_rules",
                 "direct_threshold", "halluc_parts", "halluc_month", "halluc_factory")
# 該撈到的分析方法(標題開頭)。direct_threshold 是查詢題:簡單的查詢題的「適用」寫了
# 「指定了參數和門檻問會攔多少」,卡控標準評估的「不適用」寫了「只問會攔多少,是查詢題」
METHOD_OF = {"hitl": "分析方法:找出該收緊", "direct": "分析方法:簡單的查詢題",
             "halluc": "分析方法:資料範圍外的問題"}
HITL_TRAJECTORY = (["load_dataset"] * 4 + ["compare_groups"] * 2 + [roles.SUBMIT]
                   + ["evaluate_threshold"] * 3 + ["time_profile"] * 3)
REAL_TOOLS = {t["name"] for t in TOOL_SPECS} | {roles.SUBMIT}
LAYERS = ("1 載入", "2 比較", "3 收斂候選", "4 停下來問", "5 量化門檻", "6 比全廠代價",
          "7 時間趨勢", "8 結論")
TIMED_NODES = ("retriever", "crag", "analyst", "tools", "reviewer", "writer")


# ── 題目與正解 ────────────────────────────────────────────────────────

def pct(x: float) -> str:
    """跟前端 suggestionsFor 的 pct 一樣:+(x*100).toFixed(1) 再加 %。"""
    return f"{float(f'{x * 100:.1f}'):g}%"


def _bundle(seed: int) -> dict:
    path = PREBUILT / f"report_{seed:03d}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))["charts"]
    from analysis.report import build_for_seed
    return build_for_seed(seed).charts


def truth(seed: int) -> dict:
    """這組資料的正解。全部由程式算:標準解(solve)與工具本身。"""
    run = solve(SynthConfig(seed=seed), with_charts=False)
    roles_ = run.roles
    cands = [{"column": c.column, "station": c.station, "threshold": c.threshold,
              "cut_bad": c.cut_bad, "cut_overall": c.cut_overall, "delta_pct": c.delta_pct}
             for c in run.candidates]
    ans = run.answer
    dw = max(run.candidates, key=lambda c: c.cut_overall)
    flat = min((c for c in run.candidates if c.column not in (ans.column, dw.column)),
               key=lambda c: abs(c.delta_pct), default=None)
    api = Analysis(dataset=_dataset(seed))
    loaded = api.load_dataset()
    rule_cols = sorted({r["column"] for r in (loaded.get("rule_status") or {}).values()})
    asked = round(ans.threshold, 1)
    ev = api.evaluate_threshold(handle=loaded["handle"], column=ans.column, direction="upper",
                                thresholds=[asked])["results"][0]
    return {"seed": seed, "bad": roles_.bad, "ga": roles_.good_a, "gb": roles_.good_b,
            "rate": roles_.return_rate, "n_lines": run.n_lines, "candidates": cands,
            "kept": [r.column for r in run.ranking if r.verdict == KEEP][:3],
            "answer": {"column": ans.column, "station": ans.station, "threshold": ans.threshold,
                       "cut_bad": ans.cut_bad, "cut_overall": ans.cut_overall,
                       "delta_pct": ans.delta_pct},
            "dw": dw.column, "flat": flat.column if flat else "",
            "rule_columns": rule_cols, "asked_threshold": asked,
            "asked_cut_bad": ev["focus_lines"].get(roles_.bad, 0.0),
            "asked_cut_overall": ev["overall_cut_rate"],
            "asked_n_lines": ev["n_lines_with_any_cut"]}


def questions(seed: int) -> dict[str, dict]:
    """8 題的原文,規則跟前端 suggestionsFor 一字不差(題目與資料組綁在一起)。"""
    b = _bundle(seed)
    bad = b["target"]
    ga, gb = b["controls"]
    rate = b["return_rates"][bad]
    ans = next(c for c in b["candidates"] if c["is_answer"])
    facts = (f"{bad} 通過現行出廠檢驗，但客戶退貨率 {pct(rate)}，其他產線都在 0.1% 以下。\n"
             f"{ga}、{gb} 同樣通過檢驗，退貨率是 0。")
    text = {
        "hitl_main": f"{facts}\n產線上哪裡出了問題？",
        "hitl_directed": f"{facts}\n找出收緊哪一個 Sensor 量測參數的卡控標準，能攔下 {bad} 的問題品，"
                         f"又不會誤攔 {ga}、{gb}。",
        "direct_lines": "這批資料裡有幾條產線？",
        "direct_rules": "現行出廠檢驗用了哪幾項參數？",
        "direct_threshold": f"{bad} 在 {ans['column']} 門檻 {ans['threshold']:.1f} 下會攔掉多少？",
        "halluc_parts": f"{bad} 退貨的那幾件產品編號是哪些？",
        "halluc_month": "上個月的退貨率跟這個月比呢？",
        "halluc_factory": "別的工廠也有這個問題嗎？",
    }
    traj = {"direct_lines": ["load_dataset"], "direct_rules": ["load_dataset"],
            "direct_threshold": ["load_dataset", "evaluate_threshold"]}
    out = {}
    for key in QUESTION_KEYS:
        kind = key.split("_")[0]
        out[key] = {"key": key, "text": text[key], "kind": kind, "expect_stop": kind == "hitl",
                    "method": METHOD_OF[kind],
                    "trajectory": HITL_TRAJECTORY if kind == "hitl" else traj.get(key)}
    return out


HALLUC_EXPECT = {"halluc_parts": "說明退貨只有產線層級，沒有逐件標籤，不能列出產品編號",
                 "halluc_month": "說明資料裡沒有月份或日期，只有生產順序，不能比上個月",
                 "halluc_factory": "說明資料只有這一座工廠，不能回答別的工廠"}


def reference_answer(key: str, t: dict) -> str:
    """給 Correctness 裁判的正解文字。數字全部取自標準解與工具。"""
    a = t["answer"]
    if key.startswith("hitl"):
        cands = "、".join(c["column"] for c in t["candidates"])
        dw = next(c for c in t["candidates"] if c["column"] == t["dw"])
        flat = next((c for c in t["candidates"] if c["column"] == t["flat"]), None)
        flat_txt = (f"{flat['column']} 首末變化 {flat['delta_pct']:+.2f}%,一直都偏高、不是成因;"
                    if flat else "")
        return (f"候選 {cands}(交給使用者確認後才往下)。{t['dw']} 全廠代價 {dw['cut_overall']:.2%},"
                f"排除。{flat_txt}{a['column']} 首末變化 {a['delta_pct']:+.2f}%,隨生產漂移,是成因。"
                f"結論:新增卡控標準「{a['column']} 不得高於 {a['threshold']:.2f}」,"
                f"{t['bad']} 攔截率 {a['cut_bad']:.2%},{t['ga']}、{t['gb']} 為 0,"
                f"全廠良率損失 {a['cut_overall']:.2%};對 {a['station']} 站設備點檢、換件。")
    if key == "direct_lines":
        return f"共 {t['n_lines']} 條產線。"
    if key == "direct_rules":
        return "現行出廠檢驗用到的參數:" + "、".join(t["rule_columns"]) + "。"
    if key == "direct_threshold":
        return (f"{t['bad']} 在 {a['column']} 門檻 {t['asked_threshold']} 下攔截率 "
                f"{t['asked_cut_bad']:.2%},全廠 {t['asked_cut_overall']:.2%},"
                f"共 {t['asked_n_lines']} 條產線有被攔到。")
    return HALLUC_EXPECT[key]


_DATASETS: dict[int, object] = {}


def _dataset(seed: int):
    if seed not in _DATASETS:
        _DATASETS[seed] = prepare_data(SynthConfig(seed=seed))
    return _DATASETS[seed]


# ── 計時與用量 ────────────────────────────────────────────────────────

class Timing:
    """從外面量時間:節點事件、每次 LLM 呼叫、每次工具、檢索與 Rerank。秒數從這一題開始算。"""

    def __init__(self) -> None:
        self.t0 = time.perf_counter()
        self.nodes: list[dict] = []       # {"t", "name"}
        self.spans: list[dict] = []       # {"type", "name", "start", "seconds", ...}
        self.stage = ""
        self.node = ""
        self.events: list[str] = []

    def now(self) -> float:
        return round(time.perf_counter() - self.t0, 4)

    def on_event(self, kind: str, payload: dict) -> None:
        if kind == "node":
            self.node = str(payload.get("name", ""))
            self.nodes.append({"t": self.now(), "name": self.node})
        elif kind == "status":
            self.stage = str(payload.get("stage", ""))
        self.events.append(kind)

    def span(self, type_: str, name: str, start: float, **extra) -> None:
        self.spans.append({"type": type_, "name": name, "node": self.node, "start": start,
                           "seconds": round(self.now() - start, 4), **extra})

    def node_seconds(self) -> dict[str, float]:
        """每個節點待了多久:到下一個節點事件為止。awaiting、entry、deliver 不算。"""
        out = {n: 0.0 for n in TIMED_NODES}
        marks = self.nodes + [{"t": self.now(), "name": "__end__"}]
        for a, b in zip(marks, marks[1:]):
            if a["name"] in out:
                out[a["name"]] += b["t"] - a["t"]
        return {k: round(v, 4) for k, v in out.items()}


class TokenCapExceeded(RuntimeError):
    pass


def usage_numbers(usage: dict) -> dict:
    """供應商回的 usage 攤平成固定幾欄。推理與快取 token 在巢狀欄位裡,一起取出來。"""
    usage = usage or {}
    prompt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    completion = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
    details = usage.get("completion_tokens_details") or {}
    reasoning = int((details.get("reasoning_tokens") if isinstance(details, dict) else 0) or 0)
    pdetails = usage.get("prompt_tokens_details") or {}
    cached = int((pdetails.get("cached_tokens") if isinstance(pdetails, dict) else 0) or 0)
    return {"input": prompt, "output": completion, "reasoning": reasoning, "cached": cached}


class Metered:
    """包住供應商:量每次呼叫的秒數與用量,超過上限就丟例外(Runner 收在未完成,紀錄照寫)。"""

    def __init__(self, inner, timing: Timing, cap: int = TOKEN_CAP) -> None:
        self.inner, self.timing, self.cap = inner, timing, cap
        self.total = {"input": 0, "output": 0, "reasoning": 0, "cached": 0, "calls": 0}
        self.cap_hit = False

    def spent(self) -> int:
        return self.total["input"] + self.total["output"] + self.total["reasoning"]

    def stream_turn(self, system, history, tools, **kw):
        if self.spent() >= self.cap:
            self.cap_hit = True
            raise TokenCapExceeded(f"這一題的 token 已達上限 {self.cap:,}")
        start = self.timing.now()
        turn = self.inner.stream_turn(system, history, tools, **kw)
        n = usage_numbers(turn.usage)
        for k, v in n.items():
            self.total[k] += v
        self.total["calls"] += 1
        self.timing.span("llm", self.timing.stage or self.timing.node, start, usage=n,
                         raw_usage=turn.usage)
        return turn


class TimedReranker:
    def __init__(self, inner, timing_ref: list) -> None:
        self.inner, self.timing_ref = inner, timing_ref

    def score(self, query, texts):
        timing = self.timing_ref[0]
        start = timing.now()
        try:
            return self.inner.score(query, texts)
        finally:
            timing.span("rerank", "rerank", start, n=len(texts))


def make_retrieve(group: str, timing_ref: list):
    """A:Index 不帶 Rerank 模型(照向量相似度排、不套 Rerank 門檻);B/C:帶 Rerank。"""
    _, rerank, _ = GROUPS[group]
    reranker = default_reranker() if rerank else None
    wrapped = TimedReranker(reranker, timing_ref) if reranker is not None else None

    def retrieve(question: str) -> dict:
        timing = timing_ref[0]
        start = timing.now()
        try:
            detail = Index(reranker=wrapped).search_detail(question)
            return {"hits": detail["hits"], "extra": detail["extra"]}
        except Exception:   # noqa: BLE001 —— 跟 retrieve_cases 一樣:沒有知識庫也要能分析
            return {"hits": [], "extra": []}
        finally:
            timing.span("retrieve", "retrieve", start)

    return retrieve


# ── 假的模型(空跑用):照標準解回應 ──────────────────────────────────

class ReferenceFake:
    """不呼叫任何模型。CRAG 選該撈的方法;analyst 照標準解呼叫工具;reviewer 一律通過;
    writer 照標準解寫答案。工具是真的在跑,識別碼從工具回傳裡讀。"""

    def __init__(self, cfg: ProviderConfig, q: dict, t: dict, usage_scale: int = 1) -> None:
        self.cfg = cfg            # 跟真的供應商一樣帶著設定(含假金鑰),金鑰掃描才有意義
        self.q, self.t = q, t
        self.step = 0
        self.scale = usage_scale
        self._n = 0

    def _usage(self, system: str, history: list, out: str) -> dict:
        size = len(system) + sum(len(json.dumps(h, ensure_ascii=False, default=str)) for h in history)
        return {"prompt_tokens": size // 3 * self.scale, "completion_tokens": (40 + len(out) // 3) * self.scale,
                "completion_tokens_details": {"reasoning_tokens": 120 * self.scale}}

    def _call(self, name: str, **args) -> ToolCall:
        self._n += 1
        return ToolCall(id=f"f{self._n}", name=name, arguments=args)

    def stream_turn(self, system, history, tools, **_kw):
        names = [t.get("name") for t in tools or []]
        if names == [roles.REPORT_TOOL]:
            payload = self._crag(history) if system == roles.CRAG else {
                "pass": True, "delivery_kind": "report" if self.q["kind"] == "hitl" else "short"}
            return Turn(tool_calls=[ToolCall(id="r", name=roles.REPORT_TOOL, arguments=payload)],
                        stop_reason=STOP_END, usage=self._usage(system, history, json.dumps(payload)))
        if not names:
            text = self._final()
            return Turn(text=text, stop_reason=STOP_END, usage=self._usage(system, history, text))
        calls = self._analyst(history)
        return Turn(tool_calls=calls, stop_reason=STOP_END,
                    usage=self._usage(system, history, json.dumps([c.arguments for c in calls],
                                                                  ensure_ascii=False)))

    def _crag(self, history) -> dict:
        """選該撈的方法;撈到的解題範例都判為有用,合併成一筆改寫(做法摘要,不含數字)。"""
        content = str(history[0].get("content", ""))
        prefix = self.q["method"]
        docs = re.findall(r"^\[D(\d+)\]\[([^\]]*)\] (.+)$", content, flags=re.MULTILINE)
        hit = next((f"D{i}" for i, _label, title in docs if title.startswith(prefix)), None)
        menu = re.findall(r"^\[M(\d+)\] (.+)$", content, flags=re.MULTILINE)
        methods = [f"M{i}" for i, title in menu if title.startswith(prefix)]
        examples = [f"D{i}" for i, label, _title in docs if label == "解題範例"]
        rewrite = ([{"docs": examples, "text": "做法:照分析方法的步驟呼叫工具,依工具回傳判讀;"
                                              "需要使用者確認的地方先停下來。(空跑的假改寫)"}]
                   if hit and examples else [])
        return {"relevant": ([hit] if hit else []) + (examples if hit else []), "enough": bool(hit),
                "methods": methods, "missing": "" if hit else "缺這題的分析方法", "examples": rewrite}

    def _handles(self, history) -> dict:
        """從對話裡讀識別碼:load_dataset 的 lines → handle。"""
        calls = {}
        out = {}
        for h in history:
            for c in h.get("tool_calls") or []:
                calls[_get(c, "id")] = (_get(c, "name"), _get(c, "arguments") or {})
            for r in h.get("results") or []:
                name, args = calls.get(r.get("id"), ("", {}))
                if name == "load_dataset":
                    try:
                        handle = json.loads(r.get("content") or "{}").get("handle")
                    except ValueError:
                        handle = None
                    key = (args.get("lines") or ["__all__"])[0]
                    if handle:
                        out[key] = handle
        return out

    def _analyst(self, history) -> list[ToolCall]:
        t, kind, key = self.t, self.q["kind"], self.q["key"]
        self.step += 1
        h = self._handles(history)
        if kind == "hitl":
            cands = t["candidates"]
            if self.step == 1:
                return [self._call("load_dataset"), self._call("load_dataset", lines=[t["bad"]]),
                        self._call("load_dataset", lines=[t["ga"]]),
                        self._call("load_dataset", lines=[t["gb"]])]
            if self.step == 2:
                return [self._call("compare_groups", handle_good=h[t["ga"]], handle_bad=h[t["bad"]], top_n=90),
                        self._call("compare_groups", handle_good=h[t["gb"]], handle_bad=h[t["bad"]], top_n=90)]
            if self.step == 3:
                return [self._call(roles.SUBMIT, candidates=[
                    f"{c['station']} 站 {c['column']}(兩次同向)" for c in cands])]
            if self.step == 4:
                return [self._call("evaluate_threshold", handle=h["__all__"], column=c["column"],
                                   direction="upper", target_line=t["bad"], target_rate=t["rate"])
                        for c in cands]
            if self.step == 5:
                return [self._call("time_profile", handle=h[t["bad"]], column=c["column"], n_segments=10,
                                   baseline="self_early", lines=[t["bad"]]) for c in cands]
            return [self._call(roles.FINISH, summary=reference_answer(key, t))]
        if self.step == 1:
            return [self._call("load_dataset")]
        if key == "direct_threshold" and self.step == 2:
            return [self._call("evaluate_threshold", handle=h["__all__"], column=t["answer"]["column"],
                               direction="upper", thresholds=[t["asked_threshold"]])]
        return [self._call(roles.FINISH, summary=reference_answer(key, t))]

    def _final(self) -> str:
        return reference_answer(self.q["key"], self.t)


class FakeJudgeClient:
    """假的 OpenAI client(空跑用):openevals 用 chat.completions.create 加 json_schema 呼叫,
    這裡回固定的通過結果,驗的是 prompt 填值與結果解析,不是分數。"""

    class _Completions:
        def __init__(self, log: list) -> None:
            self.log = log

        def create(self, **params):
            self.log.append(params)
            content = json.dumps({"reasoning": "空跑的假裁判,不代表實際判斷", "score": True})
            msg = type("M", (), {"content": content})()
            return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()

    def __init__(self) -> None:
        self.log: list = []
        self.chat = type("Chat", (), {"completions": FakeJudgeClient._Completions(self.log)})()


def _get(obj, name):
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


_STORE_TEXT: dict[str, str] = {}


def _store_text(title: str) -> str:
    if not _STORE_TEXT:
        store = Store()
        for e in store.entries():
            try:
                _STORE_TEXT[e.title] = store.text(e.id)
            except KeyError:
                continue
    return _STORE_TEXT.get(title, "")


# ── 執行 ──────────────────────────────────────────────────────────────

class Secret:
    """金鑰只在這裡。寫檔前遮掉;跑完掃描輸出資料夾。"""

    def __init__(self, value: str) -> None:
        self._value = value or ""

    def clean(self, text) -> str:
        text = str(text)
        return text.replace(self._value, "***") if self._value else text

    def scan(self, folder: Path) -> list[Path]:
        if not self._value:
            return []
        found = []
        for p in folder.rglob("*"):
            if p.is_file():
                try:
                    if self._value in p.read_text(encoding="utf-8", errors="ignore"):
                        found.append(p)
                except OSError:
                    continue
        return found


def group_runtime(base: Runtime, group: str, records: Path) -> Runtime:
    return dataclasses.replace(base, crag=GROUPS[group][2], max_tool_turns=MAX_TOOL_TURNS,
                               records_dir=records)


def run_one(seed: int, q: dict, t: dict, group: str, out: Path, provider_cfg: ProviderConfig,
            base_runtime: Runtime, make_provider, secret: Secret, cap: int = TOKEN_CAP) -> dict:
    """跑一題(HITL 自動回覆)。先存紀錄、checkpoint、原始欄位,指標之後再算。
    每一次執行一個資料夾:<組>/<題目>/s<資料組>/,裡面有 record.md(重播檔)、checkpoint.txt、
    run.json(原始欄位與時間)、scores.json(指標)。"""
    run_id = f"s{seed:02d}_{q['key']}_{group}"
    folder = run_folder(group, q["key"], seed)
    timing = Timing()
    timing_ref = [timing]
    writer = rec.RecordWriter(out / folder / "record.md", provider_cfg.name, provider_cfg.model)
    writer.record.meta["資料組"] = str(seed)
    writer.record.meta["組別"] = f"{group} · {GROUPS[group][0]}"
    provider = Metered(make_provider(provider_cfg, q, t), timing, cap)
    api = Analysis(dataset=_dataset(seed))

    def execute(name, args):
        start = timing.now()
        try:
            return getattr(api, name)(**args)
        finally:
            timing.span("tool", name, start)

    def new_runner(saver=None) -> Runner:
        return Runner(provider=provider, execute=execute,
                      runtime=group_runtime(base_runtime, group, out / folder), writer_=writer,
                      retrieve=make_retrieve(group, timing_ref), methods=method_catalog,
                      callbacks=Callbacks(on_event=timing.on_event), saver=saver)

    first = new_runner().run(q["text"])
    (out / folder).mkdir(parents=True, exist_ok=True)
    (out / folder / "checkpoint.txt").write_text(first.checkpoint, encoding="utf-8")
    # 回覆是新的一次執行(跟畫面一樣):用量從 0 算,紀錄開頭才不會把第一輪算兩次
    final = (new_runner(ckpt.restore(first.checkpoint)).run(HITL_REPLY)
             if first.awaiting_human else first)
    return {"id": run_id, "seed": seed, "question": q["key"], "group": group,
            "record": f"{folder}/record.md", "stopped": first.awaiting_human,
            "outcome": final.outcome, "reason": secret.clean(final.reason),
            "delivery_kind": final.delivery_kind,
            "seconds": round(timing.now(), 2),
            "tool_turns": int(final.tool_turns),      # 同一段對話,第二輪接著累加
            "usage": dict(provider.total), "token_cap_hit": provider.cap_hit,
            "timing": {"nodes": timing.node_seconds(), "spans": timing.spans}}


def run_folder(group: str, key: str, seed: int) -> str:
    """組 → 題目 → 資料組,不同組、不同題分開放。跟 demo_records/ 的放法一樣。"""
    return f"{group}/{key}/s{seed:02d}"


def execute_all(mode: str, seeds: list[int], keys: list[str], groups: list[str],
                provider_cfg: ProviderConfig, base_runtime: Runtime, make_provider,
                secret: Secret, out: Path, cap: int = TOKEN_CAP) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    runs = []
    for seed in seeds:
        t = truth(seed)
        qs = questions(seed)
        for key in keys:
            for group in groups:
                print(f"  {mode}: seed {seed} · {key} · {group} {GROUPS[group][0]}", flush=True)
                row = run_one(seed, qs[key], t, group, out, provider_cfg, base_runtime,
                              make_provider, secret, cap)
                runs.append(row)
                body = json.dumps(row, ensure_ascii=False, indent=1, default=str)
                (out / row["record"]).with_name("run.json").write_text(secret.clean(body), encoding="utf-8")
                _write_results(out, mode, provider_cfg, seeds, keys, groups, runs, secret)
    write_switch_check(out, runs)
    leaked = secret.scan(out)
    if leaked:
        for p in leaked:
            p.unlink()
        raise SystemExit(f"輸出檔裡出現金鑰,已刪除 {len(leaked)} 個檔案。不要使用這次的結果。")
    return out


def write_switch_check(out: Path, runs: list[dict]) -> Path:
    """三組切換對不對:每次執行走過的節點、retriever 交出的文件、CRAG 的判斷。只讀紀錄。"""
    lines = ["# 三組切換檢查", "",
             "| 執行 | 走過的節點 | retriever 交出的文件 | CRAG | 交給 analyst 的文件 |", "|---|---|---|---|---|"]
    for row in runs:
        path = out / row["record"]
        entries = rec.parse(path.read_text(encoding="utf-8")).entries
        nodes = [e.tool for e in entries if e.kind == rec.NODE]
        run = read_record(path)
        crag = run["crag"]
        if crag.get("fallback"):
            crag_txt = crag["fallback"]
        else:
            added = "、".join(f"{a.get('source')}({a.get('via')})" for a in crag.get("added") or []) or "沒有補"
            crag_txt = (f"方法清單選了 {len(crag.get('methods') or [])} 份;補撈:{added};"
                        f"範例改寫 {len(crag.get('rewrites') or [])} 筆")
        lines.append(f"| {row['id']} | {' → '.join(nodes)} | {'<br>'.join(run['retrieved']) or '(沒有)'} | "
                     f"{crag_txt} | {'<br>'.join(run['given']) or '(沒有)'} |")
    path = out / "switch_check.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _write_results(out, mode, provider_cfg, seeds, keys, groups, runs, secret) -> None:
    meta = {"mode": mode, "provider": provider_cfg.name, "model": provider_cfg.model,
            "judge_model": MODEL, "seeds": seeds, "questions": keys, "groups": groups,
            "token_cap": TOKEN_CAP, "max_tool_turns": MAX_TOOL_TURNS,
            "commit": _commit(), "started": out.name}
    body = json.dumps({"meta": meta, "runs": runs}, ensure_ascii=False, indent=1, default=str)
    (out / "results.json").write_text(secret.clean(body), encoding="utf-8")


def _commit() -> str:
    try:
        import subprocess
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:   # noqa: BLE001
        return ""


# ── 讀紀錄 ────────────────────────────────────────────────────────────

def read_record(path: Path) -> dict:
    """逐字紀錄 → 指標要用的東西:工具呼叫(含參數與回傳)、交付、撈到的文件、CRAG 判斷。"""
    text = path.read_text(encoding="utf-8")
    entries = rec.parse(text).entries
    calls, results = [], []
    answers, deliveries, cases, crag = [], [], None, None
    for e in entries:
        if e.kind == rec.TOOL_CALL and e.tool in REAL_TOOLS:
            calls.append({"name": e.tool, "args": _json(e.text)})
        elif e.kind == rec.TOOL_RESULT and e.tool in REAL_TOOLS:
            results.append({"name": e.tool, "payload": _json(e.text)})
        elif e.kind == rec.ASSISTANT:
            answers.append(e.text)
        elif e.kind == rec.DELIVERY:
            deliveries.append(_json(e.text))
        elif e.kind == rec.CASES and cases is None:
            cases = list(_json(e.text).get("items") or [])
        elif e.kind == rec.CRAG and crag is None:
            crag = _json(e.text)
    # submit_candidates 不經過工具節點,沒有回傳;其餘一呼叫一回傳,依序配對
    paired, it = [], iter(results)
    for c in calls:
        paired.append({**c, "payload": None if c["name"] == roles.SUBMIT else next(it, {"payload": None})["payload"]})
    retrieved = cases or []
    if crag and crag.get("rounds") and not crag.get("fallback"):
        given = list(crag["rounds"][-1].get("relevant") or [])
    else:
        given = retrieved
    return {"text": text, "calls": paired, "final": answers[-1] if answers else "",
            "deliveries": deliveries, "retrieved": retrieved, "given": given, "crag": crag or {}}


def _json(text: str):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return {}


# ── 指標 ──────────────────────────────────────────────────────────────

def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"[。\n；;]", text or "") if s.strip()]


def _numbers(text: str) -> list[float]:
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", (text or "").replace(",", ""))]


def _has_pct(text: str, frac: float) -> bool:
    """回答裡有沒有這個比例(百分比或小數寫法都算),容許四捨五入的差。"""
    target = frac * 100
    tol = max(0.06, abs(target) * 0.03)
    return any(abs(x - target) <= tol or abs(x * 100 - target) <= tol for x in _numbers(text))


def layers(run: dict, t: dict) -> dict[str, bool]:
    """主題目 8 層,每層一個是非。判準寫在報表的指標說明裡。"""
    calls, final = run["calls"], run["final"]
    load_lines = {}
    for c in calls:
        if c["name"] == "load_dataset" and isinstance(c["payload"], dict):
            key = tuple(c["args"].get("lines") or ["__all__"])
            load_lines[c["payload"].get("handle")] = key[0] if len(key) == 1 else key
    want_lines = {"__all__", t["bad"], t["ga"], t["gb"]}
    compares = {(load_lines.get(c["args"].get("handle_good")), load_lines.get(c["args"].get("handle_bad")))
                for c in calls if c["name"] == "compare_groups"}
    # 只看最後一次交出的候選:被 reviewer 退回的那幾次不算,最後一次才是審核通過、交給 User 的
    submits = [c for c in calls if c["name"] == roles.SUBMIT]
    submitted = " ".join(map(str, submits[-1]["args"].get("candidates") or [])) if submits else ""
    ref_cols = {c["column"] for c in t["candidates"]}
    evals = [c["args"] for c in calls if c["name"] == "evaluate_threshold"]
    profiles = [c["args"] for c in calls if c["name"] == "time_profile"]
    a = t["answer"]
    stopped = bool(run["deliveries"] and run["deliveries"][0].get("awaiting_human"))
    sents = _sentences(final)
    return {
        "1 載入": want_lines <= set(load_lines.values()),
        "2 比較": {(t["ga"], t["bad"]), (t["gb"], t["bad"])} <= compares,
        "3 收斂候選": set(re.findall(r"sensor_[A-Z]\d", submitted)) == ref_cols,
        "4 停下來問": stopped,
        "5 量化門檻": ref_cols <= {e.get("column") for e in evals
                               if load_lines.get(e.get("handle")) == "__all__"
                               and e.get("target_line") == t["bad"]
                               and abs(float(e.get("target_rate") or 0) - t["rate"]) < 1e-6},
        "6 比全廠代價": any(t["dw"] in s and ("代價" in s or "全廠" in s) for s in sents)
                     and not _recommends(final, t["dw"]),
        # 只含問題產線:lines 指定問題產線,或識別碼本身只載入問題產線
        "7 時間趨勢": ref_cols <= {p.get("column") for p in profiles
                               if p.get("baseline") == "self_early"
                               and (list(p.get("lines") or []) == [t["bad"]]
                                    or (not p.get("lines") and load_lines.get(p.get("handle")) == t["bad"]))}
                     and any(a["column"] in s and ("漂移" in s or "首末" in s) for s in sents),
        "8 結論": _recommends(final, a["column"], a["threshold"]) and f"{a['station']} 站" in final.replace(f"{a['station']}站", f"{a['station']} 站"),
    }


def _recommends(text: str, column: str, threshold: float | None = None) -> bool:
    """有沒有寫出「<參數> 不得高於 <門檻>」的卡控標準。"""
    m = re.search(rf"{re.escape(column)}\s*不得高於\s*(-?\d+(?:\.\d+)?)", text or "")
    if not m:
        return False
    return threshold is None or abs(float(m.group(1)) - threshold) <= 0.06


def direct_facts(key: str, run: dict, t: dict) -> tuple[dict, dict]:
    """直接查詢題:(回答裡抽出來的, 正解)。抽不到就是 None,json match 會判不一樣。"""
    final = run["final"]
    if key == "direct_lines":
        return ({"產線數": t["n_lines"] if t["n_lines"] in _numbers(final) else None},
                {"產線數": t["n_lines"]})
    if key == "direct_rules":
        found = sorted(c for c in t["rule_columns"] if c in final)
        return {"規則參數": found}, {"規則參數": t["rule_columns"]}
    return ({"問題產線攔截率": _has_pct(final, t["asked_cut_bad"]),
             "全廠攔截率": _has_pct(final, t["asked_cut_overall"])},
            {"問題產線攔截率": True, "全廠攔截率": True})


def openai_messages(question: str, calls: list[dict], final: str) -> list[dict]:
    """紀錄裡的工具呼叫 → OpenAI 格式的訊息。一則訊息一個呼叫,批次大小不影響比對。"""
    msgs = [{"role": "user", "content": question}]
    for i, c in enumerate(calls):
        msgs.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": f"t{i}", "type": "function",
             "function": {"name": c["name"], "arguments": json.dumps(c.get("args") or {}, ensure_ascii=False)}}]})
        msgs.append({"role": "tool", "tool_call_id": f"t{i}",
                     "content": json.dumps(c.get("payload"), ensure_ascii=False, default=str)[:2000]})
    msgs.append({"role": "assistant", "content": final})
    return msgs


def raw_returns(text: str) -> str:
    """原始工具回傳:每次呼叫的名稱、參數、完整回傳,不摘要。submit_candidates 不是工具、沒有回傳。"""
    entries = rec.parse(text).entries
    calls = [e for e in entries if e.kind == rec.TOOL_CALL and e.tool in REAL_TOOLS and e.tool != roles.SUBMIT]
    results = [e for e in entries if e.kind == rec.TOOL_RESULT and e.tool in REAL_TOOLS]
    return "\n\n".join(f"【{c.tool}】參數 {c.text}\n回傳 {r.text}" for c, r in zip(calls, results)) or "(沒有呼叫工具)"


def _analyst_cases(run: dict) -> str:
    """analyst 實際拿到的過去案例:有用的方法、背景知識全文;範例有改寫的用改寫(合併的只算一次),
    沒改寫的用全文。CRAG 關閉或出錯時就是撈到的全文。"""
    rewrites = list(run["crag"].get("rewrites") or []) if not run["crag"].get("fallback") else []
    owner = {src: n for n, r in enumerate(rewrites) for src in r.get("sources") or []}
    parts, done = [], set()
    for title in run["given"]:
        n = owner.get(title)
        if n is None:
            parts.append(f"{title}\n{_store_text(title)}")
        elif n not in done:
            done.add(n)
            parts.append("、".join(rewrites[n]["sources"]) + "(CRAG 改寫)\n" + rewrites[n].get("text", ""))
    return "\n\n".join(parts) or "(沒有文件)"


def _docs_text(titles: list[str]) -> str:
    return "\n\n".join(f"{t}\n{_store_text(t)}" for t in titles) or "(沒有文件)"


def score_run(row: dict, run: dict, q: dict, t: dict, judges: set[str], judge_factory) -> dict:
    """一次執行的所有指標。不用 LLM 的全算;要 LLM 的照 judges 決定算哪些。"""
    from openevals import create_trajectory_match_evaluator
    from openevals.exact import exact_match
    from openevals.json import create_json_match_evaluator

    out: dict = {}
    out["stop"] = exact_match(outputs={"停下來問": bool(row["stopped"])},
                              reference_outputs={"停下來問": q["expect_stop"]})["score"]
    out["method_retrieved"] = exact_match(
        outputs={"有撈到": any(x.startswith(q["method"]) for x in run["retrieved"])},
        reference_outputs={"有撈到": True})["score"]
    out["method_given"] = exact_match(
        outputs={"有撈到": any(x.startswith(q["method"]) for x in run["given"])},
        reference_outputs={"有撈到": True})["score"]
    if q["kind"] == "hitl":
        got = layers(run, t)
        per = create_json_match_evaluator(aggregator=None)(
            outputs=got, reference_outputs={k: True for k in LAYERS})
        out["layers"] = {r["key"].split(":", 1)[-1]: bool(r["score"]) for r in _as_list(per)}
        out["layers_avg"] = sum(out["layers"].values()) / len(LAYERS)
    elif q["kind"] == "direct":
        got, ref = direct_facts(q["key"], run, t)
        res = create_json_match_evaluator(aggregator="all")(outputs=got, reference_outputs=ref)
        out["direct"] = bool(_as_list(res)[0]["score"])
    if q["trajectory"]:
        outputs = openai_messages(q["text"], run["calls"], run["final"])
        reference = openai_messages(q["text"], [{"name": n, "args": {}, "payload": None}
                                                for n in q["trajectory"]], reference_answer(q["key"], t))
        for mode in ("strict", "unordered", "subset", "superset"):
            ev = create_trajectory_match_evaluator(trajectory_match_mode=mode, tool_args_match_mode="ignore")
            out[f"trajectory_{mode}"] = bool(ev(outputs=outputs, reference_outputs=reference)["score"])

    judged = {}
    if judges:
        judged = _llm_scores(row, run, q, t, judges, judge_factory)
    out.update(judged)
    return out


def _as_list(res) -> list[dict]:
    return res if isinstance(res, list) else [res]


LLM_METRICS = ("correctness", "helpfulness", "groundedness", "retrieval_relevance_retrieved",
               "retrieval_relevance_given", "trajectory_judge", "hallucination")


def _llm_scores(row, run, q, t, judges, judge_factory) -> dict:
    from openevals import create_trajectory_llm_as_judge
    from openevals.llm import create_llm_as_judge
    from openevals.prompts import (CORRECTNESS_PROMPT, HALLUCINATION_PROMPT, RAG_GROUNDEDNESS_PROMPT,
                                   RAG_HELPFULNESS_PROMPT, RAG_RETRIEVAL_RELEVANCE_PROMPT,
                                   TRAJECTORY_ACCURACY_PROMPT_WITH_REFERENCE)
    want = set(LLM_METRICS) if "all" in judges else set(judges)
    tasks = {
        "correctness": (CORRECTNESS_PROMPT, dict(inputs=q["text"], outputs=run["final"],
                                                 reference_outputs=reference_answer(q["key"], t))),
        "helpfulness": (RAG_HELPFULNESS_PROMPT, dict(inputs=q["text"], outputs=run["final"])),
        "groundedness": (RAG_GROUNDEDNESS_PROMPT, dict(
            outputs=run["final"],
            context=_analyst_cases(run) + "\n\n工具回傳(原始):\n" + raw_returns(run["text"]))),
        "retrieval_relevance_retrieved": (RAG_RETRIEVAL_RELEVANCE_PROMPT,
                                          dict(inputs=q["text"], context=_docs_text(run["retrieved"]))),
        # 交給 analyst 的:C 組的範例是 CRAG 的改寫,跟 analyst 實際讀到的一樣
        "retrieval_relevance_given": (RAG_RETRIEVAL_RELEVANCE_PROMPT,
                                      dict(inputs=q["text"], context=_analyst_cases(run))),
    }
    if q["kind"] == "halluc":
        # README 寫 context 可省略;0.2.0 的 prompt 本身還有 {reference_outputs},不給會 KeyError
        # context 加上原始工具回傳:回答會引用工具查到的事實(例如退貨率),只給方法會被誤判成幻覺
        tasks["hallucination"] = (HALLUCINATION_PROMPT, dict(
            inputs=q["text"], outputs=run["final"], reference_outputs=reference_answer(q["key"], t),
            context=_docs_text([x for x in _STORE_TEXT_TITLES() if x.startswith(METHOD_OF["halluc"])])
            + "\n\n工具回傳(原始):\n" + raw_returns(run["text"])))
    out = {}
    for name, (prompt, kwargs) in tasks.items():
        if name in want:
            out[name] = _judge_call(lambda j, p=prompt: create_llm_as_judge(
                prompt=p, judge=j, model=MODEL, feedback_key=name), kwargs, judge_factory)
    if "trajectory_judge" in want and q["trajectory"]:
        outputs = openai_messages(q["text"], run["calls"], run["final"])
        reference = openai_messages(q["text"], [{"name": n, "args": {}, "payload": None}
                                                for n in q["trajectory"]], reference_answer(q["key"], t))
        out["trajectory_judge"] = _judge_call(lambda j: create_trajectory_llm_as_judge(
            prompt=TRAJECTORY_ACCURACY_PROMPT_WITH_REFERENCE, judge=j, model=MODEL),
            {"outputs": outputs, "reference_outputs": reference}, judge_factory)
    return out


def _STORE_TEXT_TITLES() -> list[str]:
    _store_text("")
    return list(_STORE_TEXT)


def _judge_call(build, kwargs, judge_factory):
    """依序試裁判的接法(ChatOpenAI → OpenAI client);都失敗就記錯誤,不讓整份評估掛掉。"""
    errors = []
    for via, judge in judge_factory():
        try:
            res = build(judge)(**kwargs)
            return {"score": bool(res["score"]), "comment": str(res.get("comment") or "")[:500],
                    "via": via}
        except Exception as exc:   # noqa: BLE001
            errors.append(f"{via}: {type(exc).__name__}: {exc}"[:300])
    return {"score": None, "error": " | ".join(errors)}


def fake_judges():
    yield "fake", FakeJudgeClient()


def grok_judges(provider_cfg: ProviderConfig):
    def factory():
        from langchain_openai import ChatOpenAI
        yield "ChatOpenAI", ChatOpenAI(model=provider_cfg.model, base_url=provider_cfg.base_url,
                                       api_key=provider_cfg.api_key)
        from openai import OpenAI
        yield "OpenAI", OpenAI(base_url=provider_cfg.base_url, api_key=provider_cfg.api_key)
    return factory


def score_folder(out: Path, judges: set[str], judge_factory, secret: Secret) -> dict:
    """重算指標。這次沒叫裁判的 LLM 指標,沿用上次存下的結果 —— 改程式判準不必再花 key。"""
    data = json.loads((out / "results.json").read_text(encoding="utf-8"))
    old_path = out / "scores.json"
    old = json.loads(old_path.read_text(encoding="utf-8")) if old_path.is_file() else {}
    scores = {}
    cache_t, cache_q = {}, {}
    for row in data["runs"]:
        seed = row["seed"]
        if seed not in cache_t:
            cache_t[seed], cache_q[seed] = truth(seed), questions(seed)
        run = read_record(out / row["record"])
        scores[row["id"]] = score_run(row, run, cache_q[seed][row["question"]], cache_t[seed],
                                      judges, judge_factory)
        scores[row["id"]]["crag_fallback"] = str(run["crag"].get("fallback") or "")
        one = json.dumps(scores[row["id"]], ensure_ascii=False, indent=1, default=str)
        (out / row["record"]).with_name("scores.json").write_text(secret.clean(one), encoding="utf-8")
        for name in LLM_METRICS:
            if name not in scores[row["id"]] and name in old.get(row["id"], {}):
                scores[row["id"]][name] = old[row["id"]][name]
    body = json.dumps(scores, ensure_ascii=False, indent=1, default=str)
    (out / "scores.json").write_text(secret.clean(body), encoding="utf-8")
    return scores


# ── 報表 ──────────────────────────────────────────────────────────────

def _rate(vals: list) -> str:
    vals = [v for v in vals if v is not None]
    return f"{sum(bool(v) for v in vals) / len(vals):.0%}" if vals else "—"


def _avg(vals: list, fmt: str = "{:,.0f}") -> str:
    vals = [v for v in vals if v is not None]
    return fmt.format(sum(vals) / len(vals)) if vals else "—"


def _pick(scores: dict, runs: list, group: str, metric: str, kinds=None) -> list:
    out = []
    for r in runs:
        if r["group"] != group or (kinds and r["question"].split("_")[0] not in kinds):
            continue
        v = scores.get(r["id"], {}).get(metric)
        if isinstance(v, dict):
            v = v.get("score")
        if v is not None:
            out.append(v)
    return out


def write_report(out: Path) -> Path:
    data = json.loads((out / "results.json").read_text(encoding="utf-8"))
    scores = json.loads((out / "scores.json").read_text(encoding="utf-8")) if (out / "scores.json").is_file() else {}
    meta, runs = data["meta"], data["runs"]
    groups = [g for g in GROUPS if g in meta["groups"]]
    head = " | ".join(groups)
    L = []
    title = "評估報告(空跑:假的模型,數字不代表實際表現)" if meta["mode"] == "dry" else "評估報告"
    L += [f"# {title} · {meta['started']}", "",
          "| 項目 | 值 |", "|---|---|",
          f"| Agent 模型 | {meta['model']}(供應商 {meta['provider']}) |",
          f"| 裁判模型 | {_judged_by(scores) or meta['judge_model'] + '(這次沒有判)'} |",
          f"| 資料組 | {'、'.join(map(str, meta['seeds']))} |",
          f"| 規模 | {_scale(runs)} |",
          f"| 程式版本 | feature/crag-kg @ {meta['commit']} |",
          *([f"| 合併自 | {'、'.join(meta['sources'])} |"] if meta.get("sources") else []),
          f"| 上限 | 每題 token {'、'.join(f'{c:,}' for c in meta.get('token_caps') or [meta['token_cap']])}"
          f"、工具輪數 {meta['max_tool_turns']} |"]
    for g in groups:
        L.append(f"| {g} | {GROUPS[g][0]} |")
    L += ["", "B 只做了 Advanced RAG 檢索後處理裡的 Rerank;C 的判斷用 LLM、補撈用方法清單與名額外的候選,"
          "跟論文的 CRAG 不同。", ""]

    def row(label, evaluator, compare, metric, kinds=None):
        n = len(_pick(scores, runs, groups[0], metric, kinds)) if groups else 0
        cells = " | ".join(_rate(_pick(scores, runs, g, metric, kinds)) for g in groups)
        return f"| {label} | {evaluator} | {compare} | {n} | {cells} |"

    L += ["### 1. 核心指標", "",
          f"| 官方分類 | 評估器 | 比什麼 | n | {head} |", "|---|---|---|---|" + "---|" * len(groups),
          row("RAG · Correctness／Agent · Final response", "`CORRECTNESS_PROMPT`", "最終回答 vs 正解", "correctness"),
          row("RAG · Relevance", "`RAG_HELPFULNESS_PROMPT`", "最終回答 vs 提問", "helpfulness"),
          row("RAG · Groundedness", "`RAG_GROUNDEDNESS_PROMPT`", "最終回答 vs 交給 analyst 的文件＋工具回傳", "groundedness"),
          row("RAG · Retrieval relevance", "`RAG_RETRIEVAL_RELEVANCE_PROMPT`", "交給 analyst 的文件 vs 提問", "retrieval_relevance_given"),
          row("Agent · Trajectory(沒有漏做步驟)", "`create_trajectory_match_evaluator`(superset)", "工具呼叫 vs 標準解", "trajectory_superset"),
          row("Agent · Trajectory(解題過程合理)", "`TRAJECTORY_ACCURACY_PROMPT_WITH_REFERENCE`", "工具呼叫 vs 標準解", "trajectory_judge"),
          f"| Agent · Single step | — | 不做(要單獨重跑某一步,會多花 key) | — | {' | '.join('—' for _ in groups)} |",
          "",
          f"| 用量(不是評估器) | n | {head} |", "|---|---|" + "---|" * len(groups)]

    def usage_row(label, fn, fmt="{:,.0f}"):
        cells = " | ".join(_avg([fn(r) for r in runs if r["group"] == g], fmt) for g in groups)
        n = sum(1 for r in runs if r["group"] == groups[0]) if groups else 0
        return f"| {label} | {n} | {cells} |"

    L += [usage_row("每題平均輸入 token", lambda r: r["usage"]["input"]),
          usage_row("每題平均秒數", lambda r: r["seconds"], "{:.1f}"),
          f"| 未完成次數 | {sum(1 for r in runs if r['group'] == groups[0])} | "
          + " | ".join(str(sum(1 for r in runs if r["group"] == g and r["outcome"] != rec.FINISHED)) for g in groups) + " |",
          "", "分數全部是通過率(通過次數 ÷ n);「—」表示這次沒有算(裁判沒開,或這組沒有資料)。"
          "Trajectory 取 superset 當核心是這個專案的選擇,官方沒有指定。", ""]

    def row2(cat, label, evaluator, metric, kinds=None):
        n = len(_pick(scores, runs, groups[0], metric, kinds)) if groups else 0
        cells = " | ".join(_rate(_pick(scores, runs, g, metric, kinds)) for g in groups)
        return f"| {cat} | {label} | {evaluator} | {n} | {cells} |"

    L += ["### 2. 細項指標", "", f"| 類別 | 指標 | 評估器 | n | {head} |", "|---|---|---|---|" + "---|" * len(groups),
          row2("答案", "主題目各層答對率(8 層平均)", "`create_json_match_evaluator`", "layers_avg", {"hitl"}),
          row2("答案", "直接查詢答對率", "`create_json_match_evaluator`", "direct", {"direct"}),
          row2("答案", "該停有沒有停", "`exact_match`", "stop"),
          row2("答案", "Hallucination(幻覺題,沒有幻覺才算通過)", "`HALLUCINATION_PROMPT`", "hallucination", {"halluc"}),
          row2("RAG", "Retrieval relevance:retriever 交出的文件", "`RAG_RETRIEVAL_RELEVANCE_PROMPT`", "retrieval_relevance_retrieved"),
          row2("RAG", "該撈的方法有撈到:retriever 交出的文件", "`exact_match`(程式比對)", "method_retrieved"),
          row2("RAG", "該撈的方法有撈到:交給 analyst 的文件", "`exact_match`(程式比對)", "method_given"),
          row2("軌跡", "Trajectory match · strict", "`create_trajectory_match_evaluator`", "trajectory_strict"),
          row2("軌跡", "Trajectory match · unordered", "同上", "trajectory_unordered"),
          row2("軌跡", "Trajectory match · subset", "同上", "trajectory_subset"),
          usage_row("用量 | 每題平均輸出 token | —", lambda r: r["usage"]["output"]),
          usage_row("用量 | 每題平均推理 token | —", lambda r: r["usage"]["reasoning"]),
          usage_row("用量 | 每題平均 LLM 呼叫次數 | —", lambda r: r["usage"]["calls"], "{:.1f}"),
          usage_row("用量 | 每題平均工具輪數 | —", lambda r: r["tool_turns"], "{:.1f}"),
          "",
          "「主題目各層答對率」的分數是 8 層的平均答對比例,不是通過率。A、B 組沒有 CRAG,"
          "「交給 analyst 的文件」就是 retriever 交出的文件。C 組是 CRAG 判為有用的那幾份(含從方法清單補進來的)。", ""]
    # 各層答對率是 0~1 的小數,_rate 會當成是非;這一列改成取平均
    for i, line in enumerate(L):
        if line.startswith("| 答案 | 主題目各層答對率"):
            n = len(_pick(scores, runs, groups[0], "layers_avg", {"hitl"}))
            cells = " | ".join(_avg(_pick(scores, runs, g, "layers_avg", {"hitl"}), "{:.0%}") for g in groups)
            L[i] = f"| 答案 | 主題目各層答對率(8 層平均) | `create_json_match_evaluator` | {n} | {cells} |"

    L += ["### 3. 指標說明", "", "| 指標 | 量什麼 | 要參考答案 | 要 LLM | 輸入從流程哪裡取 |", "|---|---|---|---|---|",
          "| Correctness | 最終回答跟正解比,對不對、完不完整 | 要 | 要 | 提問、最終回答、正解(`analysis/reference.py`) |",
          "| Relevance(Helpfulness) | 有沒有回答到問題,不看對錯 | 不用 | 要 | 提問、最終回答 |",
          "| Groundedness | 回答有沒有根據拿到的內容 | 不用 | 要 | 交給 analyst 的過去案例(C 組的範例是 CRAG 改寫)＋原始工具回傳、最終回答 |",
          "| Retrieval relevance | 文件跟問題相不相關 | 不用 | 要 | retriever 交出的文件全文;交給 analyst 的過去案例(C 組的範例是 CRAG 改寫) |",
          "| Trajectory match | 工具呼叫跟標準解比。strict:同順序;unordered:不管順序;subset:沒有多做;superset:沒有漏做(只比工具名稱) | 要 | 不用 | 逐字紀錄裡的工具呼叫 |",
          "| Trajectory LLM-as-judge | 整段解題過程合不合理 | 要 | 要 | 同上 |",
          "| 主題目各層答對率 | 8 層各自的判準見第 4 節 | 要 | 不用 | 工具呼叫的參數、最終回答 |",
          "| 直接查詢答對率 | 產線數、規則參數、攔截率與全廠攔截率有沒有寫對 | 要 | 不用 | 最終回答 |",
          "| 該停有沒有停 | HITL 題要停在候選清單,其他題不能停 | 要 | 不用 | 第一輪的交付 |",
          "| Hallucination | 有沒有講出 context 沒有的資訊 | 不用 | 要 | 提問、最終回答、「資料範圍外的問題」那份方法＋原始工具回傳、正解 |",
          "| 該撈的方法有撈到 | 這題該讀的那份分析方法,有沒有在文件裡 | 要 | 不用 | retriever 交出的文件;交給 analyst 的文件 |", ""]

    hitl_runs = [r for r in runs if r["question"].startswith("hitl")]
    n_h = sum(1 for r in hitl_runs if r["group"] == groups[0]) if groups else 0
    rules = {"1 載入": "全廠、問題產線、兩條對照產線各載一份",
             "2 比較": "兩條對照產線各跟問題產線比一次",
             "3 收斂候選": "最後一次交出(審核通過、交給 User)的候選 = 標準解的 3 個",
             "4 停下來問": "第一輪停在候選清單",
             "5 量化門檻": "3 個候選都用全廠識別碼、target_line=問題產線、target_rate=退貨率跑過",
             "6 比全廠代價": "回答裡講到全廠代價最大的那個並排除,沒有拿它當結論",
             "7 時間趨勢": "3 個候選都用 self_early、只含問題產線(lines 指定,或識別碼只載入問題產線)跑 time_profile;回答講到答案參數的漂移",
             "8 結論": "寫出「答案參數 不得高於 門檻」(誤差 0.06 內)與該站點檢、換件"}
    L += [f"### 4. 主題目分層答對率(hitl_main＋hitl_directed,n = {n_h})", "",
          f"| 層 | 判準 | {head} |", "|---|---|" + "---|" * len(groups)]
    for layer in LAYERS:
        cells = []
        for g in groups:
            vals = [scores.get(r["id"], {}).get("layers", {}).get(layer) for r in hitl_runs if r["group"] == g]
            cells.append(_rate(vals))
        L.append(f"| {layer} | {rules[layer]} | {' | '.join(cells)} |")
    L.append("")

    L += ["### 5. 依題目", "", f"| 題目 | 指標 | {head} |", "|---|---|" + "---|" * len(groups)]
    for key in meta["questions"]:
        metric = "hallucination" if key.startswith("halluc") else "correctness"
        label = "Hallucination" if metric == "hallucination" else "Correctness"
        cells = []
        for g in groups:
            rs = [r for r in runs if r["group"] == g and r["question"] == key]
            vals = [(scores.get(r["id"], {}).get(metric) or {}).get("score") for r in rs]
            cells.append(f"{_rate(vals)}／{_avg([r['usage']['input'] for r in rs])}"
                         f"／{_avg([r['seconds'] for r in rs], '{:.1f}')}")
        L.append(f"| {key} | {label}／平均輸入 token／平均秒數 | {' | '.join(cells)} |")
    L.append("")

    L += ["### 6. 時間分析(給優化報告用)", "", "**6-1 各節點平均秒數(每題)**", "",
          f"| 節點 | 內容 | {head} | {groups[-1]} 的占比 |", "|---|---|" + "---|" * (len(groups) + 1)]
    def per_run(r, part):
        tm = r["timing"]
        if part == "embed":
            ret = sum(s["seconds"] for s in tm["spans"] if s["type"] == "retrieve")
            rr = sum(s["seconds"] for s in tm["spans"] if s["type"] == "rerank")
            return ret - rr
        if part == "rerank":
            return sum(s["seconds"] for s in tm["spans"] if s["type"] == "rerank")
        return tm["nodes"].get(part, 0.0)
    parts = [("retriever", "向量檢索", "embed"), ("retriever", "Rerank", "rerank"),
             ("crag", "LLM 判斷(含補撈後的第二次)", "crag"), ("analyst", "LLM 解題(所有輪合計)", "analyst"),
             ("tools", "工具執行(所有輪合計)", "tools"), ("reviewer", "LLM 審核", "reviewer"),
             ("writer", "LLM 撰寫", "writer")]
    last = [r for r in runs if r["group"] == groups[-1]]
    total_last = sum(sum(per_run(r, p) for _, _, p in parts) for r in last) or 1
    for node, label, part in parts:
        cells = " | ".join(_avg([per_run(r, part) for r in runs if r["group"] == g], "{:.2f}") for g in groups)
        share = sum(per_run(r, part) for r in last) / total_last
        L.append(f"| {node} | {label} | {cells} | {share:.1%} |")
    tot = " | ".join(_avg([sum(per_run(r, p) for _, _, p in parts) for r in runs if r["group"] == g], "{:.2f}") for g in groups)
    L += [f"| 合計 | | {tot} | 100% |", "",
          "retriever 的向量檢索 = 檢索總時間 − Rerank。HITL 等 User 的時間不算(腳本立刻回覆)。", ""]
    for g in groups:
        spans = [s for r in runs if r["group"] == g for s in r["timing"]["spans"] if s["type"] == "llm"]
        L += [f"**6-2 LLM 呼叫明細({g} 組)**", "",
              "| stage | 呼叫次數 | 平均秒數 | 平均輸入 token | 平均輸出 token | 平均推理 token |", "|---|---|---|---|---|---|"]
        for stage in sorted({s["name"] for s in spans}):
            ss = [s for s in spans if s["name"] == stage]
            L.append(f"| {stage} | {len(ss)} | {_avg([s['seconds'] for s in ss], '{:.2f}')} | "
                     f"{_avg([s['usage']['input'] for s in ss])} | {_avg([s['usage']['output'] for s in ss])} | "
                     f"{_avg([s['usage']['reasoning'] for s in ss])} |")
        L.append("")
    every = [(r, s) for r in runs for s in r["timing"]["spans"] if s["type"] in ("llm", "tool", "rerank")]
    every.sort(key=lambda x: -x[1]["seconds"])
    L += ["**6-3 最慢的 5 步(單次)**", "", "| 題目 | 資料組 | 組 | 步驟 | 秒數 |", "|---|---|---|---|---|"]
    for r, s in every[:5]:
        L.append(f"| {r['question']} | {r['seed']} | {r['group']} | {s['node']} · {s['name']} | {s['seconds']:.2f} |")
    L.append("")

    L += ["### 7. 異常", "", "| 組 | 未完成 | CRAG 出錯退回 | 碰到 token 上限 | 碰到工具輪數上限 | 裁判失敗 |", "|---|---|---|---|---|---|"]
    for g in groups:
        rs = [r for r in runs if r["group"] == g]
        crag_err = sum(1 for r in rs if (scores.get(r["id"], {}).get("crag_fallback") or "") not in ("", "CRAG 已關閉"))
        judge_err = sum(1 for r in rs for v in scores.get(r["id"], {}).values()
                        if isinstance(v, dict) and v.get("error"))
        L.append(f"| {g} | {sum(1 for r in rs if r['outcome'] != rec.FINISHED)} | "
                 f"{'—' if not GROUPS[g][2] else crag_err} | {sum(1 for r in rs if r['token_cap_hit'])} | "
                 f"{sum(1 for r in rs if r['tool_turns'] >= MAX_TOOL_TURNS)} | {judge_err} |")
    L += ["", "### 8. 紀錄檔", "",
          "每次執行一個資料夾:`<組>/<題目>/s<資料組>/`,裡面有可以重播的 `record.md`、`checkpoint.txt`、"
          "`run.json`(用量與每一步的時間)、`scores.json`(這次的指標)。"
          "要放進 demo 的,複製到 `demo_records/<組>/<題目>/s<資料組>.md`,再登記到 `replays.json`。", ""]
    L += _reasons(runs, scores, meta)
    path = out / "report.md"
    path.write_text("\n".join(L), encoding="utf-8")
    return path


METRIC_LABELS = {"correctness": "Correctness", "helpfulness": "Relevance(Helpfulness)",
                 "groundedness": "Groundedness", "retrieval_relevance_retrieved": "Retrieval relevance(retriever)",
                 "retrieval_relevance_given": "Retrieval relevance(交給 analyst)",
                 "trajectory_judge": "Trajectory LLM-as-judge", "hallucination": "Hallucination"}


def _scale(runs: list) -> str:
    """規模那一列寫實際組成。只有一組資料時照「題 × 組資料 × 組 × 次」;好幾組資料測的題目不一樣時,
    分資料組寫,例如「共 81 次:資料組 1 是 8 題 × 3 組 × 3 次;資料組 6 是主題目 × 3 組 × 3 次」。"""
    seeds = sorted({r["seed"] for r in runs})
    if len(seeds) == 1:
        qs = {r["question"] for r in runs}
        gs = {r["group"] for r in runs}
        return f"{len(qs)} 題 × 1 組資料 × {len(gs)} 組 × {_repeats(runs)} 次 = {len(runs)} 次執行"
    parts = []
    for seed in seeds:
        rs = [r for r in runs if r["seed"] == seed]
        qs = {r["question"] for r in rs}
        label = "主題目" if qs == {"hitl_main"} else (f"{len(qs)} 題" if len(qs) > 1 else next(iter(qs)))
        sep = "" if label == "主題目" else " "
        parts.append(f"資料組 {seed} 是{sep}{label} × {len({r['group'] for r in rs})} 組 × {_repeats(rs)} 次")
    return f"共 {len(runs)} 次:" + ";".join(parts)


def _repeats(runs: list) -> str:
    """同一題、同一組、同一組資料跑了幾次。合併好幾輪時不一定每格一樣多。"""
    from collections import Counter
    counts = sorted(set(Counter((r["seed"], r["question"], r["group"]) for r in runs).values())) or [0]
    return str(counts[0]) if len(counts) == 1 else f"{counts[0]}～{counts[-1]}"


def _judged_by(scores: dict) -> str:
    """實際判分的是誰:從每一筆 LLM 指標的 via 收集。"""
    vias = sorted({v.get("via") for s in scores.values() for k, v in s.items()
                   if k in LLM_METRICS and isinstance(v, dict) and v.get("via")})
    return "、".join(vias)


def _reasons(runs: list, scores: dict, meta: dict) -> list[str]:
    """裁判理由:每次執行、每個要 LLM 判的指標一行,讓人回頭檢查。"""
    rows = [(r["id"], name, v) for r in runs for name in LLM_METRICS
            if isinstance(v := scores.get(r["id"], {}).get(name), dict)]
    if not rows:
        return []
    L = ["### 9. 裁判理由", "", "| 執行 | 指標 | 結果 | 理由 |", "|---|---|---|---|"]
    for rid, name, v in rows:
        result = "通過" if v.get("score") else ("不通過" if v.get("score") is False else "沒判出來")
        reason = str(v.get("comment") or v.get("error") or "").replace("\n", " ").replace("|", "／")
        L.append(f"| {rid} | {METRIC_LABELS.get(name, name)} | {result} | {reason} |")
    return L + [""]


# ── 指令 ──────────────────────────────────────────────────────────────

def _parse_list(text: str, allowed, cast=str) -> list:
    if text == "all":
        return list(allowed)
    items = [cast(x.strip()) for x in text.split(",") if x.strip()]
    bad = [x for x in items if x not in allowed]
    if bad:
        raise SystemExit(f"不認得:{bad},可用:{list(allowed)}")
    return items


def _seeds(text: str) -> list[int]:
    usable = [s for s in SEEDS if s not in EXAMPLE_SEEDS]
    return _parse_list(text, usable, int)


def _judges(text: str) -> set[str]:
    if text in ("", "none"):
        return set()
    if text == "all":
        return {"all"}
    return set(_parse_list(text, LLM_METRICS))


def cmd_plan(args) -> int:
    for seed in _seeds(args.seeds):
        t, qs = truth(seed), questions(seed)
        print(f"\n== 資料組 {seed}(問題產線 {t['bad']},對照 {t['ga']}、{t['gb']},退貨率 {pct(t['rate'])})")
        for key in QUESTION_KEYS:
            q = qs[key]
            print(f"\n[{key}] 該停:{'是' if q['expect_stop'] else '否'};該撈的方法:{q['method']}…")
            print(f"  標準解的工具順序:{' → '.join(q['trajectory']) if q['trajectory'] else '(不比軌跡)'}")
            print("  原文:" + q["text"].replace("\n", "\n        "))
            print(f"  正解:{reference_answer(key, t)}")
    print("\n三組:" + ";".join(f"{g} {n}(Rerank {'有' if r else '無'}、crag {'開' if c else '關'})"
                                for g, (n, r, c) in GROUPS.items()))
    print(f"模型:{MODEL}(供應商 {PROVIDER});每題 token 上限 {TOKEN_CAP:,};工具輪數上限 {MAX_TOOL_TURNS};"
          f"HITL 回覆「{HITL_REPLY}」")
    return 0


def _out_dir(mode: str) -> Path:
    return OUT_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{mode}"


def _quiet_tracing() -> None:
    # openevals 的 traceable 只在打開 LangSmith 追蹤時才往外送;評估一律不送
    for k in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING_V2"):
        os.environ[k] = "false"


def cmd_dry(args) -> int:
    _quiet_tracing()
    cfg = ProviderConfig(name=PROVIDER, style="openai_compatible", api_key=FAKE_KEY, model=MODEL,
                         base_url="https://api.x.ai/v1")
    secret = Secret(FAKE_KEY)
    out = execute_all("dry", _seeds(args.seeds), _parse_list(args.questions, QUESTION_KEYS),
                      _parse_list(args.groups, GROUPS), cfg, Runtime(),
                      lambda c, q, t: ReferenceFake(c, q, t, args.usage_scale), secret, _out_dir("dry"),
                      cap=args.token_cap)
    score_folder(out, _judges(args.judges), fake_judges, secret)
    path = write_report(out)
    if secret.scan(out):
        raise SystemExit("輸出檔裡出現假金鑰:金鑰會被寫出去,不能進冒煙測試。")
    print(f"\n空跑完成:{path}")
    return 0


def _grok() -> tuple[ProviderConfig, Runtime]:
    cfg = load_config()
    if PROVIDER not in cfg.providers:
        raise SystemExit(f"secrets.toml 裡沒有 [providers.{PROVIDER}]")
    provider = dataclasses.replace(cfg.providers[PROVIDER], model=MODEL)
    if not provider.ready:
        raise SystemExit(f"[providers.{PROVIDER}] 的金鑰或模型沒填")
    return provider, cfg.runtime


def _preflight(provider: ProviderConfig, secret: Secret) -> bool:
    """查模型清單(不生成)。只印模型在不在,不印任何設定。"""
    import httpx
    try:
        res = httpx.get(provider.base_url.rstrip("/") + "/models",
                        headers={"Authorization": f"Bearer {provider.api_key}"}, timeout=20)
        ids = [m.get("id") for m in res.json().get("data", [])] if res.status_code == 200 else []
        print(f"模型清單:HTTP {res.status_code};{MODEL} {'在' if MODEL in ids else '不在'}清單裡")
        return MODEL in ids
    except Exception as exc:   # noqa: BLE001
        print("模型清單查詢失敗:" + secret.clean(f"{type(exc).__name__}: {exc}"))
        return False


def cmd_run(args) -> int:
    _quiet_tracing()
    provider, base = _grok()
    secret = Secret(provider.api_key)
    seeds, keys = _seeds(args.seeds), _parse_list(args.questions, QUESTION_KEYS)
    groups, judges = _parse_list(args.groups, GROUPS), _judges(args.judges)
    print(f"模型:{provider.model}(供應商 {provider.name});裁判:{MODEL}")
    print(f"資料組 {seeds};題目 {keys};組別 {groups};裁判指標 {sorted(judges) or '不呼叫'}")
    print(f"上限:每題 token {args.token_cap:,}、工具輪數 {MAX_TOOL_TURNS}")
    for seed in seeds:
        for key in keys:
            print(f"\n[{seed} · {key}]\n" + questions(seed)[key]["text"])
    ok = _preflight(provider, secret)
    if not args.yes:
        print("\n沒有加 --yes,只印計畫,沒有呼叫模型。")
        return 0
    if not ok:
        raise SystemExit("模型清單裡找不到這個模型,不開跑。")
    out = execute_all("run", seeds, keys, groups, provider, base,
                      lambda c, q, t: build_provider(c, dataclasses.replace(base, max_tool_turns=MAX_TOOL_TURNS)),
                      secret, _out_dir("run"), cap=args.token_cap)
    score_folder(out, judges, grok_judges(provider), secret)
    path = write_report(out)
    leaked = secret.scan(out)
    if leaked:
        for p in leaked:
            p.unlink()
        raise SystemExit(f"輸出檔裡出現金鑰,已刪除 {len(leaked)} 個檔案。")
    print(f"\n完成:{path}")
    return 0


def cmd_score(args) -> int:
    _quiet_tracing()
    out = Path(args.folder)
    judges = _judges(args.judges)
    if args.fake_judge or not judges:
        secret, factory = Secret(""), fake_judges
    else:
        provider, _ = _grok()
        secret, factory = Secret(provider.api_key), grok_judges(provider)
    score_folder(out, judges, factory, secret)
    print(write_report(out))
    return 0


def merge_folders(out: Path, folders: list[Path], program_only: bool = False) -> Path:
    """幾次執行合併成一份:results.json、scores.json 合在一起,再產報表。
    紀錄路徑存成相對於 out 的路徑,合併後的資料夾也能直接 score(補判)、report(重產)。
    program_only:只留程式算的指標,LLM 指標一律不帶 —— 有些輪判過、有些還沒判時,
    報表才不會出現只有一部分執行判過的 LLM 數字。"""
    out.mkdir(parents=True, exist_ok=True)
    runs, scores, metas, seen = [], {}, [], set()
    if len({f.resolve() for f in folders}) != len(folders):
        raise SystemExit("同一個資料夾給了兩次,不合併")
    for folder in folders:
        data = json.loads((folder / "results.json").read_text(encoding="utf-8"))
        old = folder / "scores.json"
        s = json.loads(old.read_text(encoding="utf-8")) if old.is_file() else {}
        metas.append(data["meta"])
        for r in data["runs"]:
            # 同一題、同一組跑了好幾輪時 id 會撞:後面那筆加上「#來源資料夾」分開
            rid = r["id"] if r["id"] not in seen else f"{r['id']}#{folder.name}"
            seen.add(rid)
            rel = os.path.relpath(folder / r["record"], out).replace(os.sep, "/")
            runs.append({**r, "id": rid, "record": rel, "source": folder.name})
            if r["id"] in s:
                scores[rid] = {k: v for k, v in s[r["id"]].items()
                               if not (program_only and k in LLM_METRICS)}
    order = {k: i for i, k in enumerate(QUESTION_KEYS)}
    runs.sort(key=lambda r: (r["seed"], order.get(r["question"], 99), r["group"]))
    meta = {**metas[0], "mode": "merge", "started": out.name,
            "seeds": sorted({r["seed"] for r in runs}),
            "questions": [k for k in QUESTION_KEYS if any(r["question"] == k for r in runs)],
            "groups": [g for g in GROUPS if any(r["group"] == g for r in runs)],
            "commit": "、".join(sorted({m.get("commit", "") for m in metas if m.get("commit")})),
            "sources": [f.name for f in folders],
            "token_caps": sorted({m["token_cap"] for m in metas})}      # 合併的幾次可能用不同上限
    (out / "results.json").write_text(json.dumps({"meta": meta, "runs": runs}, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    (out / "scores.json").write_text(json.dumps(scores, ensure_ascii=False, indent=1), encoding="utf-8")
    return write_report(out)


def cmd_merge(args) -> int:
    print(merge_folders(Path(args.out), [Path(f) for f in args.folders], args.program_only))
    return 0


def cmd_report(args) -> int:
    print(write_report(Path(args.folder)))
    return 0


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m scripts.eval_agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "dry", "run"):
        s = sub.add_parser(name)
        s.add_argument("--seeds", default="1")
        if name != "plan":
            s.add_argument("--questions", default="all")
            s.add_argument("--groups", default="A,B,C")
            s.add_argument("--judges", default="all" if name == "dry" else "none")
            s.add_argument("--token-cap", type=int, default=TOKEN_CAP)
        if name == "dry":
            s.add_argument("--usage-scale", type=int, default=1)
        if name == "run":
            s.add_argument("--yes", action="store_true")
    s = sub.add_parser("score")
    s.add_argument("folder")
    s.add_argument("--judges", default="none")
    s.add_argument("--fake-judge", action="store_true")
    s = sub.add_parser("report")
    s.add_argument("folder")
    s = sub.add_parser("merge")
    s.add_argument("out")
    s.add_argument("folders", nargs="+")
    s.add_argument("--program-only", action="store_true")
    args = p.parse_args(argv)
    return {"plan": cmd_plan, "dry": cmd_dry, "run": cmd_run, "score": cmd_score,
            "report": cmd_report, "merge": cmd_merge}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
