"""L4 驗收 — analyst ⇄ tools 一段連續對話,graph 只管外圈。

最重要的幾條:
  * 簡單問題直接用工具回答,不停下來問人
  * 先比較、再評門檻的題目,候選沒交給使用者確認前,程式擋下評門檻
  * 候選清單交出去就停在 awaiting,checkpoint 交給瀏覽器;回一次就從 awaiting 接著做完
  * 審核看得到完整的工具回傳;沒過就把意見接回分析對話
  * 每個 tool_call 後面都要接一則結果,否則下一次請求格式不合法
  * 模型只講話不算完成;被截斷、出錯收在「未完成」,不交半成品
"""
import ast
import json
import pathlib

from orchestrator import checkpoint as ckpt
from orchestrator import record as rec
from orchestrator import roles
from orchestrator import state as st
from orchestrator.config import Runtime
from orchestrator.graph import NODES, Runner
from orchestrator.nodes._ask import Callbacks
from orchestrator.providers import STOP_END, STOP_LENGTH, ToolCall, Turn

# ── 腳本化的模型回答 ──────────────────────────────────────────────
# Turn = 分析者這一輪的回合;dict = 審核的結構化回報;str = 純文字(撰寫或過場話)

_ids = iter(range(1, 10_000))


def call(name: str, **arguments) -> ToolCall:
    return ToolCall(id=f"c{next(_ids)}", name=name, arguments=arguments)


def turn(*calls: ToolCall, text: str = "") -> Turn:
    return Turn(text=text, tool_calls=list(calls), stop_reason=STOP_END,
                usage={"output_tokens": 5})


LOAD = lambda: turn(call("load_dataset", lines=["L008"]))                     # noqa: E731
LOAD_ALL = lambda: turn(call("load_dataset"))                                # noqa: E731
COMPARE = lambda: turn(call("compare_groups", handle_good="h2", handle_bad="h1"))  # noqa: E731
EVALUATE = lambda: turn(call("evaluate_threshold", handle="h0", column="sensor_X3",  # noqa: E731
                             direction="upper", thresholds=[1.0]))
CANDIDATES = ["X 站 sensor_X3(比值 0.30、兩次同向、u_percent 倍數 1.1)",
              "Y 站 sensor_Y1(比值 0.22、兩次同向、u_percent 倍數 0.9)"]
SUBMIT = lambda: turn(call(roles.SUBMIT, candidates=CANDIDATES))              # noqa: E731
FINISH = lambda summary="結論:共 20 條產線,依 [load_dataset] 回傳。": turn(  # noqa: E731
    call(roles.FINISH, summary=summary))

REVIEW_PASS = {"pass": True}
REVIEW_SHORT = {"pass": True, "delivery_kind": "short"}
REVIEW_REPORT = {"pass": True, "delivery_kind": "report"}
REVIEW_BAD = {"pass": False, "comment": "H 站 u_percent 倍數 10 倍,不該列成候選"}


def crag_ok(doc: str = "D1", enough: bool = True, examples: list | None = None) -> dict:
    """CRAG 的回報:doc 有用;examples 是範例的改寫(預設沒有)。"""
    return {"relevant": [doc], "enough": enough, "missing": "",
            "examples": list(examples or [])}


CRAG_NOT_ENOUGH = {"relevant": [], "enough": False, "missing": "缺判讀方式", "examples": []}


class FakeProvider:
    def __init__(self, script):
        self.script = list(script)
        self.seen: list[dict] = []

    def stream_turn(self, system, history, tools, on_text=None, on_thinking=None,
                    force_tool=None):
        self.seen.append({"system": system, "history": [dict(h) for h in history],
                          "tools": [t["name"] for t in tools], "forced": force_tool})
        item = self.script.pop(0) if self.script else "(腳本用完了)"
        if isinstance(item, Turn):
            return item
        if isinstance(item, str):
            if on_text:
                on_text(item)
            return Turn(text=item, stop_reason=STOP_END, usage={"output_tokens": 3})
        return Turn(tool_calls=[ToolCall(id="r1", name=roles.REPORT_TOOL, arguments=item)],
                    stop_reason=STOP_END, usage={"output_tokens": 5})


def _run(tmp_path, script, question="這批資料裡有幾條產線?", execute=None,
         runtime=None, cases=None, checkpoint="", extra=None, methods=None, **kw):
    """checkpoint:上一次執行交出的字串。照外殼的做法,還原進一個全新的 MemorySaver。"""
    events: list[tuple[str, dict]] = []
    ran: list[str] = []

    def default_execute(name, args):
        ran.append(name)
        return {"handle": "h1", "tool": name}

    provider = FakeProvider(script)
    runner = Runner(provider=provider,
                    execute=execute or default_execute,
                    runtime=runtime or Runtime(records_dir=tmp_path),
                    writer_=rec.RecordWriter(tmp_path / "r.md", "fake", "fake-1"),
                    retrieve=lambda _q: {"hits": list(cases or []), "extra": list(extra or [])},
                    methods=lambda: list(methods or []),
                    callbacks=Callbacks(on_event=lambda k, p: events.append((k, p))),
                    saver=ckpt.restore(checkpoint))
    result = runner.run(question, **kw)
    return result, provider, events, ran


def _nodes(events) -> list[str]:
    return [p["name"] for k, p in events if k == "node"]


def _assert_wire_valid(history: list[dict]) -> None:
    """每一則帶 tool_calls 的 assistant 後面,緊接著一則涵蓋所有 id 的 tool 結果。"""
    for i, item in enumerate(history):
        calls = item.get("tool_calls") or [] if item.get("role") == "assistant" else []
        if not calls:
            continue
        nxt = history[i + 1] if i + 1 < len(history) else {}
        assert nxt.get("role") == "tool", f"第 {i} 則的 tool_calls 後面沒有接結果"
        assert {r["id"] for r in nxt["results"]} == {c.id for c in calls}


# ── 兩種題目 ──────────────────────────────────────────────────────

def test_簡單問題直接用工具回答不停下來問人(tmp_path):
    result, provider, events, ran = _run(tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT,
                                                    "共 20 條產線。"])
    assert result.outcome == rec.FINISHED
    assert result.delivery_kind == st.SHORT
    assert result.delivery == "共 20 條產線。"
    assert not result.awaiting_human
    assert ran == ["load_dataset"]
    assert _nodes(events) == ["entry", "retriever", "crag", "analyst", "tools", "analyst", "reviewer",
                              "writer", "deliver"]
    assert provider.script == []


def test_threshold問題比較完提交候選就停下來(tmp_path):
    result, _, events, ran = _run(tmp_path, [LOAD(), COMPARE(), SUBMIT(), REVIEW_PASS],
                                  question="找出收緊哪個參數能攔下 L008")
    assert result.awaiting_human
    assert result.outcome == rec.FINISHED            # 正常停下,不是失敗
    assert ran == ["load_dataset", "compare_groups"]
    assert all(c in result.delivery for c in CANDIDATES)
    assert roles.CONFIRM_ASK in result.delivery
    kept = ckpt.values(ckpt.restore(result.checkpoint))
    assert kept["submitted"] is True
    assert kept["history"]                           # 對話跟著 checkpoint 交給瀏覽器保管
    assert _nodes(events)[-2:] == ["reviewer", "awaiting"]


def test_使用者回一次之後從awaiting接著評門檻一路跑完(tmp_path):
    first, _, _, _ = _run(tmp_path, [LOAD(), COMPARE(), SUBMIT(), REVIEW_PASS],
                          question="找出收緊哪個參數能攔下 L008")
    result, provider, events, ran = _run(
        tmp_path, [EVALUATE(), FINISH("sensor_X3 門檻 1.0"), REVIEW_REPORT, "# 報告"],
        question="可以", checkpoint=first.checkpoint)
    assert result.delivery == "# 報告"
    assert not result.awaiting_human
    assert ran == ["evaluate_threshold"]             # 確認過,不再擋
    # 使用者的回覆接在原本那段對話最後,不是開一段新的
    first_call = provider.seen[0]["history"]
    assert "可以" in first_call[-1]["content"]
    assert any(h.get("role") == "tool" for h in first_call)
    assert provider.script == []


# ── 確認點守門 ────────────────────────────────────────────────────

def test_比較過還沒提交候選就評門檻會被擋(tmp_path):
    result, provider, _, ran = _run(
        tmp_path, [LOAD(), COMPARE(), EVALUATE(), SUBMIT(), REVIEW_PASS],
        question="找出收緊哪個參數能攔下 L008")
    assert "evaluate_threshold" not in ran
    blocked = provider.seen[3]["history"][-1]        # 第 4 輪看到的最後一則 = 被擋的結果
    assert blocked["role"] == "tool"
    assert "還沒提交候選清單" in blocked["results"][0]["content"]
    assert result.awaiting_human


def test_沒比較過直接評門檻不擋(tmp_path):
    """「L008 在 sensor_B5 門檻 48.2 下的良率」:參數是使用者指定的,不需要確認。"""
    result, _, _, ran = _run(tmp_path, [LOAD(), EVALUATE(), FINISH(), REVIEW_SHORT, "攔 4%。"],
                             question="L008 在 sensor_B5 門檻 48.2 下的良率")
    assert ran == ["load_dataset", "evaluate_threshold"]
    assert result.delivery == "攔 4%。"


# ── 只講話、被截斷、出錯 ──────────────────────────────────────────

def test_只講話不算完成會被提醒(tmp_path):
    result, provider, _, _ = _run(tmp_path, ["我接下來會載入資料", LOAD_ALL(), FINISH(),
                                             REVIEW_SHORT, "20 條。"])
    assert result.delivery == "20 條。"
    reminded = provider.seen[1]["history"][-1]
    assert reminded["role"] == "user" and roles.FINISH in reminded["content"]


def test_一直只講話超過兩次收在未完成(tmp_path):
    result, _, events, _ = _run(tmp_path, ["我想想", "再想想", "還在想"])
    assert result.outcome == rec.INCOMPLETE
    assert result.delivery == ""
    assert "incomplete" in [k for k, _ in events]
    assert _nodes(events)[-1] == "analyst"         # 停在出事的那一站,不再往下亮


def test_被截斷不是完成(tmp_path):
    cut = Turn(text="我正在寫結", stop_reason=STOP_LENGTH)
    result, _, _, _ = _run(tmp_path, [cut])
    assert result.outcome == rec.INCOMPLETE
    assert "截斷" in result.reason


def test_供應商掛掉要送error事件而不是無聲結束(tmp_path):
    class Broken(FakeProvider):
        def stream_turn(self, *a, **kw):
            return Turn(ok=False, error="連不上")

    events: list[tuple[str, dict]] = []
    runner = Runner(provider=Broken([]), execute=lambda n, a: {},
                    runtime=Runtime(records_dir=tmp_path),
                    writer_=rec.RecordWriter(tmp_path / "r.md", "fake", "fake-1"),
                    callbacks=Callbacks(on_event=lambda k, p: events.append((k, p))))
    result = runner.run("查原因")
    kinds = [k for k, _ in events]
    assert result.outcome == rec.INCOMPLETE
    assert "error" in kinds and "incomplete" in kinds


def test_工具輪數到上限就不再執行並送審(tmp_path):
    result, provider, _, ran = _run(
        tmp_path, [LOAD_ALL(), LOAD(), FINISH(), REVIEW_SHORT, "到頂了。"],
        runtime=Runtime(records_dir=tmp_path, max_tool_turns=1))
    assert ran == ["load_dataset"]                   # 第二次沒有執行
    assert "上限" in provider.seen[2]["history"][-1]["results"][0]["content"]
    assert result.delivery == "到頂了。"


# ── 審核:監視者 ──────────────────────────────────────────────────

def test_審核看得到完整的工具回傳與過去案例(tmp_path):
    cases = [{"source": "分析方法:門檻", "text": "步驟:1. 載入\n審核要檢查:同一站有沒有出現兩個",
              "kind": "method"}]
    _, provider, _, _ = _run(
        tmp_path, [crag_ok(), LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        execute=lambda n, a: {"handle": "h1", "n_lines": 20, "marker": "原始回傳"},
        cases=cases)
    review_input = provider.seen[3]["history"][0]["content"]
    assert "原始回傳" in review_input and '"n_lines": 20' in review_input
    assert "同一站有沒有出現兩個" in review_input        # 審核讀全文:摘錄沒摘到的也看得到
    assert provider.seen[3]["forced"] == roles.REPORT_TOOL


def test_候選沒過審就退回分析再提交(tmp_path):
    result, provider, _, _ = _run(
        tmp_path, [LOAD(), COMPARE(), SUBMIT(), REVIEW_BAD, SUBMIT(), REVIEW_PASS],
        question="找出收緊哪個參數能攔下 L008")
    assert result.awaiting_human
    back = provider.seen[4]["history"]
    assert "審核沒有通過" in back[-1]["content"] and "H 站" in back[-1]["content"]
    _assert_wire_valid(back)


def test_結論沒過審就退回分析(tmp_path):
    result, provider, _, _ = _run(
        tmp_path, [LOAD_ALL(), FINISH(), REVIEW_BAD, FINISH("補好了"), REVIEW_SHORT, "好。"])
    assert result.delivery == "好。"
    _assert_wire_valid(provider.seen[3]["history"])


def test_審核退太多次就照現況交付並把意見寫進去(tmp_path):
    result, provider, _, _ = _run(
        tmp_path, [LOAD_ALL(), FINISH(), REVIEW_BAD, FINISH(), REVIEW_BAD, "只能這樣了。"])
    assert result.delivery == "只能這樣了。"
    assert "H 站" in provider.seen[-1]["history"][0]["content"]   # 撰寫者被告知沒過的地方


# ── 各角色拿到的東西 ──────────────────────────────────────────────

def test_分析者拿到完整工具說明與過去案例而且不被強制呼叫工具(tmp_path):
    cases = [{"source": "分析方法:門檻", "text": "步驟:1. 載入", "kind": "method"}]
    _, provider, _, _ = _run(tmp_path, [crag_ok(), LOAD_ALL(), FINISH(),
                                        REVIEW_SHORT, "好。"], cases=cases)
    first = provider.seen[1]
    assert "遠高於多數的" in first["system"] and "handle 用全廠的識別碼" in first["system"]
    assert "步驟:1. 載入" in first["system"]
    assert {"load_dataset", roles.FINISH, roles.SUBMIT} <= set(first["tools"])
    assert first["forced"] is None


def test_撰寫是純文字不綁工具(tmp_path):
    _, provider, _, _ = _run(tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"])
    assert provider.seen[-1]["tools"] == [] and provider.seen[-1]["forced"] is None


# ── checkpoint 與對話記憶 ─────────────────────────────────────────

def test_checkpoint換一個全新的saver還原後對話一致(tmp_path):
    first, _, _, _ = _run(tmp_path, [LOAD(), COMPARE(), SUBMIT(), REVIEW_PASS],
                          question="找出收緊哪個參數能攔下 L008")
    history = ckpt.values(ckpt.restore(first.checkpoint))["history"]
    calls = [c for h in history if h.get("role") == "assistant" for c in h["tool_calls"]]
    assert calls and all(isinstance(c, ToolCall) for c in calls)   # 白名單裡的型別照原樣回來
    _assert_wire_valid(history)
    # 再匯出一次,內容不變
    assert ckpt.values(ckpt.restore(ckpt.export(ckpt.restore(first.checkpoint))))["history"] \
        == history


def test_做完的題目收進對話記憶_下一題從頭開始(tmp_path):
    first, _, _, _ = _run(tmp_path, [LOAD(), COMPARE(), SUBMIT(), REVIEW_PASS],
                          question="找出收緊哪個參數能攔下 L008")
    done, _, _, _ = _run(tmp_path, [EVALUATE(), FINISH("答案"), REVIEW_SHORT, "收緊 sensor_X3。"],
                         question="可以", checkpoint=first.checkpoint)
    result, provider, events, _ = _run(tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT, "20 條。"],
                                       question="這批資料裡有幾條產線?",
                                       checkpoint=done.checkpoint)
    opening = provider.seen[0]["history"]
    assert len(opening) == 1                          # 上一題的工具對話不帶
    assert "找出收緊哪個參數能攔下 L008" in opening[0]["content"]   # 只帶問題與結論
    assert "收緊 sensor_X3。" in opening[0]["content"]
    entry = next(p for k, p in events if k == "node" and p["name"] == "entry")
    assert not entry["resuming"]
    assert entry["state"]["比較過"] is False and entry["state"]["使用者已確認"] is False
    kept = ckpt.values(ckpt.restore(result.checkpoint))
    # 這一題要等下一題開始時才收進對話記憶
    assert [p["question"] for p in kept["prior"]] == ["找出收緊哪個參數能攔下 L008"]
    assert kept["question"] == "這批資料裡有幾條產線?"
    assert kept["oplog"] == [{"tool": "load_dataset", "lines": ["L008"]},
                             {"tool": "load_dataset"}]


def test_沒有或壞掉的checkpoint都當成新對話(tmp_path):
    for blob in ("", "不是 JSON", '{"checkpoint": 1}', "x" * (ckpt.MAX_CHARS + 1)):
        result, provider, events, _ = _run(tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT, "20 條。"],
                                           checkpoint=blob)
        assert result.delivery == "20 條。"
        assert len(provider.seen[0]["history"]) == 1


def test_每個節點都有送事件而且附上State摘要(tmp_path):
    _, _, events, _ = _run(tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"])
    node_events = [p for k, p in events if k == "node"]
    ran = {n for n in NODES if n != "awaiting"}       # 簡單題不會停下來等 User
    assert {p["name"] for p in node_events} == {"entry", *ran, "deliver"}   # 入口與收尾是程式的站
    assert all("工具輪數" in p["state"] for p in node_events)


# ── 紀錄 ──────────────────────────────────────────────────────────

def test_逐字紀錄收得下工具呼叫與最終回覆(tmp_path):
    result, _, _, _ = _run(tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT, "結論在這。"])
    text = pathlib.Path(result.record_path).read_text(encoding="utf-8")
    assert "load_dataset" in text and "結論在這。" in text
    parsed = rec.parse(text)
    assert parsed.entries and parsed.entries[0].kind == rec.USER


# ── 層界線 ────────────────────────────────────────────────────────

def test_編排層不匯入前端與運算層(tmp_path):
    """L4 只能向 L1 取文字、向 L3 取工具。不准 import 畫面或運算層。"""
    banned = {"streamlit", "fastapi", "pandas", "numpy", "compute"}
    for path in pathlib.Path("orchestrator").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            assert not (set(names) & banned), f"{path} 不該 import {names}"


def test_State的欄位都有人寫(tmp_path):
    """State 不留沒人用的欄位 —— 沒人寫的欄位遲早變成謊言。"""
    source = "\n".join(p.read_text(encoding="utf-8")
                       for p in pathlib.Path("orchestrator/nodes").rglob("*.py"))
    for field in ("history", "compared", "submitted", "candidates", "conclusion",
                  "nudges", "limit_hit", "review_stage", "review", "reviews",
                  "delivery_kind", "delivery", "oplog", "tool_turns"):
        assert f'"{field}"' in source, f"State 的 {field} 沒有任何節點寫"


def test_撰寫報告時看得到分析方法指定的報告格式(tmp_path):
    cases = [{"source": "分析方法:門檻", "text": "步驟:1. 載入\n報告格式:結論卡、異常項目定位",
              "kind": "method"}]
    _, provider, _, _ = _run(tmp_path, [crag_ok(), LOAD_ALL(), FINISH(),
                                        REVIEW_REPORT, "# 報告"], cases=cases)
    writer_input = provider.seen[-1]["history"][0]["content"]
    assert "報告格式:結論卡、異常項目定位" in writer_input
    assert "照那個格式" in provider.seen[-1]["system"]
    assert "markdown" in provider.seen[-1]["system"]


def test_逐字紀錄記下重播需要的節點檢索與交付(tmp_path):
    """重播把紀錄轉回事件、送進跟實際跑時同一個處理函式。畫面會動的東西都要在紀錄裡。"""
    cases = [{"source": "分析方法:門檻", "text": "步驟", "kind": "method"}]
    result, _, events, _ = _run(tmp_path, [crag_ok(), LOAD(), COMPARE(), SUBMIT(), REVIEW_PASS],
                                question="找出收緊哪個參數能攔下 L008", cases=cases)
    parsed = rec.parse(pathlib.Path(result.record_path).read_text(encoding="utf-8"))
    nodes = [e.tool for e in parsed.entries if e.kind == rec.NODE]
    assert nodes == _nodes(events)                     # 跟即時事件一模一樣的順序
    node = json.loads(next(e.text for e in parsed.entries if e.kind == rec.NODE))
    assert "工具輪數" in node["state"]
    assert json.loads(next(e.text for e in parsed.entries if e.kind == rec.CASES))["items"] \
        == ["分析方法:門檻"]
    crag_log = json.loads(next(e.text for e in parsed.entries if e.kind == rec.CRAG))
    assert crag_log["route"] == st.ROUTE_METHOD
    assert crag_log["chars_before"] > 0 and "rewrites" in crag_log
    delivery = json.loads([e for e in parsed.entries if e.kind == rec.DELIVERY][-1].text)
    assert delivery["awaiting_human"] is True and delivery["delivery_kind"] == st.PLAN_CONFIRM


def test_紀錄開頭的組別寫得出去也讀得回來(tmp_path):
    """評估腳本會在開頭寫「組別」(A/B/C);畫面跑的紀錄沒有這一欄,照舊。"""
    w = rec.RecordWriter(tmp_path / "g.md", "grok", "grok-4.20-0309-reasoning")
    w.record.meta["資料組"] = "1"
    w.record.meta["組別"] = "C · Corrective RAG(CRAG)"
    w.add(rec.USER, "這批資料裡有幾條產線?")
    meta = rec.parse(w.finalize("完成", {}).read_text(encoding="utf-8")).meta
    assert meta["組別"] == "C · Corrective RAG(CRAG)" and meta["供應商"] == "grok"
    plain = rec.RecordWriter(tmp_path / "p.md", "fake", "fake-1")
    plain.add(rec.USER, "這批資料裡有幾條產線?")
    assert "組別" not in rec.parse(plain.finalize("完成", {}).read_text(encoding="utf-8")).meta


def test_解題軌跡不受重播用的新則別影響(tmp_path):
    result, _, _, _ = _run(tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT, "20 條。"])
    text = pathlib.Path(result.record_path).read_text(encoding="utf-8")
    out = rec.trajectory(text, "這批資料裡有幾條產線?")
    assert "節點" not in out and "交付" not in out
    assert "【呼叫 load_dataset】" in out and "【交出結論】" in out


def test_同一份紀錄跨兩次執行_交付等確認之後緊接著User的回覆(tmp_path):
    """重播靠這個順序決定停點:交付(等確認)→ 使用者回覆 → 後半段。
    一個對話一份紀錄,兩次執行寫進同一份。"""
    writer = rec.RecordWriter(tmp_path / "conv.md", "fake", "fake-1")

    def runner(script, checkpoint=""):
        return Runner(provider=FakeProvider(script),
                      execute=lambda n, a: {"handle": "h1", "tool": n},
                      runtime=Runtime(records_dir=tmp_path), writer_=writer,
                      saver=ckpt.restore(checkpoint))

    first = runner([LOAD(), COMPARE(), SUBMIT(), REVIEW_PASS]).run("找出收緊哪個參數能攔下 L008")
    runner([EVALUATE(), FINISH("答案"), REVIEW_REPORT, "## 結論\n報告"],
           checkpoint=first.checkpoint).run("可以")

    entries = rec.parse((tmp_path / "conv.md").read_text(encoding="utf-8")).entries
    kinds = [e.kind for e in entries]
    first_delivery = kinds.index(rec.DELIVERY)
    assert json.loads(entries[first_delivery].text)["awaiting_human"] is True
    assert entries[first_delivery + 1].kind == rec.USER
    assert entries[first_delivery + 1].text == "可以"
    last = json.loads([e for e in entries if e.kind == rec.DELIVERY][-1].text)
    assert last["delivery_kind"] == st.REPORT and not last["awaiting_human"]
    # 最後交付的報告,緊接在 deliver 站之後(重播用這個分辨「交付」與「過程中的話」)
    deliver_at = max(i for i, e in enumerate(entries) if e.kind == rec.NODE and e.tool == "deliver")
    assert entries[deliver_at + 1].kind == rec.ASSISTANT and "報告" in entries[deliver_at + 1].text
    # 候選清單則緊接在 awaiting 站之後
    awaiting_at = min(i for i, e in enumerate(entries) if e.kind == rec.NODE and e.tool == "awaiting")
    assert entries[awaiting_at + 1].kind == rec.ASSISTANT and roles.CONFIRM_ASK in entries[awaiting_at + 1].text


def test_範例紀錄都跟現在的收尾站一致():
    """demo_records/ 進 image 給沒有金鑰的人重播。重播靠 deliver / awaiting 站認出最終交付,
    舊格式(finish 節點、改名前的 analyze / review / write)的檔丟進來就要被擋。"""
    files = sorted(pathlib.Path("demo_records").rglob("*.md"))      # 評估的紀錄在 組/題目/ 子資料夾
    # 目前沒有範例紀錄也可以;有的話,節點名稱必須是現在的節點(舊節點名稱的紀錄會亮在不存在的站上)
    for path in files:
        entries = rec.parse(path.read_text(encoding="utf-8")).entries
        nodes = [e.tool for e in entries if e.kind == rec.NODE]
        assert set(nodes) <= {"entry", "deliver", *NODES}, path.name
        for i, e in enumerate(entries):
            # 未完成(token 上限、模型只講話)是從途中結束,沒有收尾站;只檢查完成的交付
            if e.kind == rec.DELIVERY and json.loads(e.text).get("outcome") == rec.FINISHED:
                stop = entries[i - 2]
                assert stop.kind == rec.NODE and stop.tool in ("deliver", "awaiting"), path.name
                assert entries[i - 1].kind == rec.ASSISTANT, path.name


# ── CRAG ──────────────────────────────────────────────────────────
# 撈到的文件先給 CRAG 判斷,另外附方法清單:清單選到、沒撈到的方法補全文;不夠再補名額外的候選。
# 有補就再判斷一次,最多補撈一次。
# analyst 讀方法、背景知識全文與範例改寫,review / write 讀有用的那幾份全文。

METHOD_DOC = {"source": "分析方法:時間趨勢", "kind": "method", "entry_id": "m1",
              "text": "步驟:\n1. time_profile 看首末變化百分比。\n審核要檢查:baseline 有沒有用 self_early。"}
BG_DOC = {"source": "背景知識:分群", "kind": "background", "entry_id": "b1",
          "text": "現有工具沒有分群功能。替代做法是用 compare_groups 比較問題產線與對照產線。"}
DECOY = {"source": "無塵室管理規範", "kind": "background", "entry_id": "d1",
         "text": "進入無塵室要穿無塵衣,站點之間不得奔跑。"}
EXTRA_DOC = {"source": "分析方法:子集分析", "kind": "method", "entry_id": "m2",
             "text": "步驟:\n1. filter_dataset 篩出子集。\n2. 條件反過來篩一份當對照。"}
EXAMPLE_A = {"source": "解題範例:L009 退貨率 8%", "kind": "example", "entry_id": "e1",
             "text": "## 原始提問\nL009 退貨率 8%,原因在哪?\n## 解題軌跡\n【呼叫 compare_groups】L005 對 L009"}
EXAMPLE_B = {"source": "解題範例:L019 退貨率 3%", "kind": "example", "entry_id": "e2",
             "text": "## 原始提問\nL019 退貨率 3%,問題出在哪?\n## 解題軌跡\n【呼叫 compare_groups】L002 對 L019"}
REWRITE = "做法:問題產線分別跟兩條對照產線各比一次,不合併;排除自身變異太大的參數。"


def _crag_event(events) -> dict:
    return next(p for k, p in events if k == "crag")


def test_CRAG判斷夠_analyst讀方法全文_review讀有用的全文_不補撈(tmp_path):
    result, provider, events, _ = _run(
        tmp_path, [crag_ok(), LOAD_ALL(), FINISH(),
                   REVIEW_SHORT, "好。"],
        cases=[METHOD_DOC, DECOY], extra=[EXTRA_DOC])
    assert provider.seen[0]["tools"] == [roles.REPORT_TOOL]          # 第一個呼叫是 CRAG
    analyst = provider.seen[1]["system"]
    assert "time_profile 看首末變化百分比" in analyst
    assert "baseline 有沒有用 self_early" in analyst                  # 方法給全文
    assert "無塵室" not in analyst                                     # 沒用的文件不給
    assert roles.ROUTE_RULES[st.ROUTE_METHOD].splitlines()[0] in analyst
    review = provider.seen[3]["history"][0]["content"]
    assert "baseline 有沒有用 self_early" in review                   # review 讀全文
    assert "無塵室" not in review
    log = _crag_event(events)
    assert log["added"] == []                                         # 夠就不補撈
    assert log["route"] == st.ROUTE_METHOD and len(log["rounds"]) == 1
    assert log["chars_before"] > 0 and log["chars_after"] > 0
    assert log["rewrites"] == [] and log["unrewritten"] == []
    kept = ckpt.values(ckpt.restore(result.checkpoint))
    assert kept["extra"] == [] and kept["rag_route"] == st.ROUTE_METHOD


def test_CRAG判斷不夠_往下撈名額外的候選再判斷一次(tmp_path):
    _, provider, events, _ = _run(
        tmp_path, [CRAG_NOT_ENOUGH, crag_ok(doc="D2"),
                   LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[DECOY], extra=[EXTRA_DOC])
    second = provider.seen[1]["history"][0]["content"]
    assert "[D2]" in second and "子集分析" in second                 # 名額外的候選
    analyst = provider.seen[2]["system"]
    assert "條件反過來篩一份當對照" in analyst
    log = _crag_event(events)
    assert len(log["rounds"]) == 2
    assert [a["via"] for a in log["added"]] == ["extra"]
    assert log["route"] == st.ROUTE_METHOD


def test_補撈之後還是不夠_分流none_最多補撈一次(tmp_path):
    _, provider, events, _ = _run(
        tmp_path, [CRAG_NOT_ENOUGH, CRAG_NOT_ENOUGH, LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[DECOY], extra=[EXTRA_DOC])
    crag_calls = [s for s in provider.seen if s["tools"] == [roles.REPORT_TOOL]
                  and "撈到的文件" in s["history"][0]["content"]]
    assert len(crag_calls) == 2
    analyst = provider.seen[2]["system"]
    assert roles.ROUTE_RULES[st.ROUTE_NONE].splitlines()[0] in analyst
    assert "(沒有找到相關的過去案例)" in analyst
    assert "(沒有找到相關的過去案例)" in provider.seen[4]["history"][0]["content"]   # review
    assert _crag_event(events)["route"] == st.ROUTE_NONE


def test_方法和背景知識給analyst全文(tmp_path):
    _, provider, events, _ = _run(
        tmp_path, [{**crag_ok(), "relevant": ["D1", "D2"]}, LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[METHOD_DOC, BG_DOC, DECOY])
    analyst = provider.seen[1]["system"]
    assert METHOD_DOC["text"] in analyst and BG_DOC["text"] in analyst
    assert "無塵室" not in analyst
    assert _crag_event(events)["rewrites"] == []


def test_範例用CRAG的改寫_review照舊讀範例全文(tmp_path):
    payload = crag_ok(examples=[{"docs": ["D2"], "text": REWRITE}])
    _, provider, events, _ = _run(
        tmp_path, [{**payload, "relevant": ["D1", "D2"]}, LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[METHOD_DOC, EXAMPLE_A])
    analyst = provider.seen[1]["system"]
    assert REWRITE in analyst and "(CRAG 改寫)" in analyst
    assert "L005 對 L009" not in analyst                              # 範例原文不給 analyst
    assert METHOD_DOC["text"] in analyst
    review = provider.seen[3]["history"][0]["content"]
    assert "L005 對 L009" in review                                   # review 讀範例全文
    log = _crag_event(events)
    assert log["rewrites"][0]["sources"] == [EXAMPLE_A["source"]]
    assert log["rewrites"][0]["after"] == len(REWRITE) and log["rewrites"][0]["text"] == REWRITE
    assert log["rewrites"][0]["before"] == len(EXAMPLE_A["text"])


def test_範例沒有改寫時退回全文(tmp_path):
    # 沒給改寫、或改寫指到的不是範例(D1 是方法),那份範例都給全文
    payload = crag_ok(examples=[{"docs": ["D1"], "text": "指錯文件的改寫"}])
    _, provider, events, _ = _run(
        tmp_path, [{**payload, "relevant": ["D1", "D2"]}, LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[METHOD_DOC, EXAMPLE_A])
    analyst = provider.seen[1]["system"]
    assert EXAMPLE_A["text"] in analyst and "指錯文件的改寫" not in analyst
    log = _crag_event(events)
    assert log["rewrites"] == [] and log["unrewritten"] == [EXAMPLE_A["source"]]


def test_合併的改寫對應到多份範例(tmp_path):
    payload = crag_ok(examples=[{"docs": ["D1", "D2"], "text": REWRITE}])
    _, provider, events, _ = _run(
        tmp_path, [{**payload, "relevant": ["D1", "D2"]}, LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[EXAMPLE_A, EXAMPLE_B])
    analyst = provider.seen[1]["system"]
    assert analyst.count(REWRITE) == 1 and "合併 2 份" in analyst
    assert EXAMPLE_A["source"] in analyst and EXAMPLE_B["source"] in analyst
    assert "L005 對 L009" not in analyst and "L002 對 L019" not in analyst
    log = _crag_event(events)
    assert log["rewrites"][0]["sources"] == [EXAMPLE_A["source"], EXAMPLE_B["source"]]
    assert log["rewrites"][0]["before"] == len(EXAMPLE_A["text"]) + len(EXAMPLE_B["text"])
    assert log["unrewritten"] == []


def test_只有背景知識_analyst收到做不到要講明的指令(tmp_path):
    _, provider, events, _ = _run(
        tmp_path, [crag_ok(),
                   LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[BG_DOC], question="能不能用分群找出異常批次?")
    analyst = provider.seen[1]["system"]
    assert roles.ROUTE_RULES[st.ROUTE_BACKGROUND].splitlines()[0] in analyst
    assert "不得假裝做過" in analyst
    assert _crag_event(events)["route"] == st.ROUTE_BACKGROUND


def test_reviewer退回是回analyst_CRAG只跑一次(tmp_path):
    _, _, events, _ = _run(
        tmp_path, [crag_ok(), LOAD_ALL(), FINISH(), REVIEW_BAD,
                   FINISH("補好了"), REVIEW_SHORT, "好。"], cases=[METHOD_DOC])
    nodes = _nodes(events)
    assert nodes.count("crag") == 1 and nodes.count("retriever") == 1
    after_review = nodes[nodes.index("reviewer") + 1]
    assert after_review == "analyst"


def test_HITL回覆後從awaiting接著做_不重新檢索也不重跑CRAG(tmp_path):
    first, _, _, _ = _run(tmp_path, [crag_ok(), LOAD(), COMPARE(),
                                     SUBMIT(), REVIEW_PASS],
                          question="找出收緊哪個參數能攔下 L008", cases=[METHOD_DOC])
    result, provider, events, _ = _run(
        tmp_path, [EVALUATE(), FINISH("sensor_X3 門檻 1.0"), REVIEW_REPORT, "# 報告"],
        question="可以", checkpoint=first.checkpoint, cases=[DECOY])
    nodes = _nodes(events)
    assert "retriever" not in nodes and "crag" not in nodes
    assert "time_profile 看首末變化百分比" in provider.seen[0]["system"]   # 摘錄跟著 checkpoint 回來
    assert result.delivery == "# 報告"


def test_CRAG出錯_退回沒有CRAG的做法_整題照常做完(tmp_path):
    result, provider, events, _ = _run(
        tmp_path, ["我不用回報工具", "還是不用", LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[METHOD_DOC, DECOY])
    assert result.delivery == "好。"
    analyst = provider.seen[2]["system"]
    assert "baseline 有沒有用 self_early" in analyst and "無塵室" in analyst   # 撈到的全文都給
    log = _crag_event(events)
    assert log["fallback"] and log["route"] == st.ROUTE_METHOD


def test_CRAG關閉_照樣經過crag但不呼叫LLM_analyst拿到撈到的全文(tmp_path):
    result, provider, events, _ = _run(
        tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        runtime=Runtime(records_dir=tmp_path, crag=False),
        cases=[METHOD_DOC, DECOY], extra=[EXTRA_DOC], methods=CATALOG)
    assert result.delivery == "好。"
    assert _nodes(events)[:4] == ["entry", "retriever", "crag", "analyst"]
    assert not any("撈到的文件" in s["history"][0]["content"] for s in provider.seen)   # 沒有呼叫 CRAG
    analyst = provider.seen[0]["system"]                               # 第一個呼叫就是 analyst
    assert "baseline 有沒有用 self_early" in analyst and "無塵室" in analyst   # 撈到的全文都給
    log = _crag_event(events)
    assert log["fallback"] == "CRAG 已關閉" and log["route"] == st.ROUTE_METHOD
    assert log["rounds"] == [] and log["added"] == []


def test_CRAG開關不給設定時預設開啟():
    assert Runtime().crag is True


def test_沒撈到也沒得補_不呼叫LLM_直接分流none(tmp_path):
    result, provider, events, _ = _run(tmp_path, [LOAD_ALL(), FINISH(), REVIEW_SHORT, "20 條。"])
    assert result.delivery == "20 條。"
    assert provider.seen[0]["tools"] != [roles.REPORT_TOOL]          # 第一個呼叫就是 analyst
    log = _crag_event(events)
    assert log["rounds"] == [] and log["route"] == st.ROUTE_NONE


def test_CRAG的判斷不進解題軌跡(tmp_path):
    result, _, _, _ = _run(tmp_path, [crag_ok(), LOAD_ALL(),
                                      FINISH(), REVIEW_SHORT, "20 條。"], cases=[METHOD_DOC])
    out = rec.trajectory(pathlib.Path(result.record_path).read_text(encoding="utf-8"),
                         "這批資料裡有幾條產線?")
    assert "grading" not in out and "【呼叫 load_dataset】" in out


# ── CRAG:方法清單 ────────────────────────────────────────────────

# 方法清單:知識庫裡所有分析方法,只列標題、適用、不適用;全文由程式在選到時補進來
CATALOG = [
    {"entry_id": "m1", "source": "分析方法:時間趨勢", "kind": "method",
     "applies": "適用:看參數有沒有隨生產變化", "not_applies": "不適用:只問中位數",
     "text": METHOD_DOC["text"]},
    {"entry_id": "m3", "source": "分析方法:找出該收緊的參數", "kind": "method",
     "applies": "適用:使用者想知道問題出在哪", "not_applies": "不適用:只問單一事實",
     "text": "步驟:\n1. 問題產線分別跟每條對照產線跑 compare_groups。\n2. 排除兩次比較方向不一致的。"},
]


def picks(*codes, enough=True) -> dict:
    """第一次判斷:撈到的都沒用,從方法清單選 codes。"""
    return {"relevant": [], "enough": enough, "missing": "" if enough else "缺步驟",
            "examples": [], "methods": list(codes)}


def test_方法清單選到沒撈到的方法_程式補上全文再判斷一次(tmp_path):
    _, provider, events, _ = _run(
        tmp_path, [picks("M2"),
                   crag_ok(doc="D2"),
                   LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        question="L008 退貨率偏高,產線上哪裡出了問題?",
        cases=[DECOY], extra=[EXTRA_DOC], methods=CATALOG)
    first = provider.seen[0]["history"][0]["content"]
    assert "[M1] 分析方法:時間趨勢" in first and "[M2] 分析方法:找出該收緊的參數" in first
    assert "適用:使用者想知道問題出在哪" in first
    assert "排除兩次比較方向不一致的" not in first                    # 清單只有三行,不給全文
    second = provider.seen[1]["history"][0]["content"]
    assert "[D2]" in second and "排除兩次比較方向不一致的" in second  # 補上全文
    assert "子集分析" not in second                                    # 判斷夠,不補名額外的候選
    assert "方法清單" not in second                                    # 第二次不再附清單
    analyst = provider.seen[2]["system"]
    assert "問題產線分別跟每條對照產線跑 compare_groups" in analyst
    log = _crag_event(events)
    assert log["methods"] == ["分析方法:找出該收緊的參數"]
    assert log["added"] == [{"source": "分析方法:找出該收緊的參數", "via": "method"}]
    assert len(log["rounds"]) == 2 and log["route"] == st.ROUTE_METHOD


def test_方法清單選到已經撈到的方法_不重複補_也不再判斷(tmp_path):
    payload = {**crag_ok(), "methods": ["M1"]}
    _, provider, events, _ = _run(
        tmp_path, [payload, LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        cases=[METHOD_DOC], extra=[EXTRA_DOC], methods=CATALOG)
    crag_calls = [x for x in provider.seen if "撈到的文件" in x["history"][0]["content"]]
    assert len(crag_calls) == 1
    log = _crag_event(events)
    assert log["methods"] == ["分析方法:時間趨勢"]
    assert log["added"] == [] and len(log["rounds"]) == 1


def test_不夠時方法與名額外的候選一起補_最多補撈一次(tmp_path):
    _, provider, events, _ = _run(
        tmp_path, [picks("M2", enough=False), CRAG_NOT_ENOUGH, LOAD_ALL(), FINISH(),
                   REVIEW_SHORT, "好。"],
        cases=[DECOY], extra=[EXTRA_DOC], methods=CATALOG)
    second = provider.seen[1]["history"][0]["content"]
    assert "[D2]" in second and "找出該收緊的參數" in second           # 清單選到的方法
    assert "[D3]" in second and "子集分析" in second                   # 名額外的候選
    crag_calls = [x for x in provider.seen if "撈到的文件" in x["history"][0]["content"]]
    assert len(crag_calls) == 2                                        # 第二次還是不夠,也不再補
    log = _crag_event(events)
    assert [a["via"] for a in log["added"]] == ["method", "extra"]
    assert log["route"] == st.ROUTE_NONE


def test_沒撈到文件也會看方法清單(tmp_path):
    _, provider, events, _ = _run(
        tmp_path, [picks("M2"),
                   crag_ok(doc="D1"),
                   LOAD_ALL(), FINISH(), REVIEW_SHORT, "好。"],
        methods=CATALOG)
    first = provider.seen[0]["history"][0]["content"]
    assert "(沒有撈到文件)" in first and "[M2]" in first
    assert "排除兩次比較方向不一致的" in provider.seen[2]["system"]
    assert _crag_event(events)["route"] == st.ROUTE_METHOD

