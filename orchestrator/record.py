"""L4 — 逐字紀錄。同時是除錯工具與主要產出,所以格式要吃兩邊:

  * 人:直接用編輯器打開就是一份可讀的分析報告
  * 機器:重播模式要切得出一則一則,游標靠序號往前推

做法是每一則有個機器認得出的標題行,內容用 md 本來就有的標題與程式碼區塊承載,
不發明新語法。

機械產生、不截斷。被拒絕與執行失敗的工具呼叫也要記 —— 重播的目的是
「看到 AI 一路上看到了什麼資訊」,截了就沒意義。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

USER = "user"
ASSISTANT = "assistant"
THINKING = "thinking"
TOOL_CALL = "tool_call"
TOOL_RESULT = "tool_result"
# 畫面重播要用的三種。重播把紀錄一則一則轉回事件、送進跟實際跑時同一個處理函式,
# 所以畫面上會動的東西(流程圖亮燈、State、候選清單、User Comment)都要記下來。
NODE = "node"            # 進入哪個節點,附 State 摘要
CASES = "cases"          # 從 RAG 知識庫撈到哪幾份
CRAG = "crag"            # CRAG 的判斷:夠不夠、方法清單選了哪些、補撈了哪些、分流、壓縮前後字數
DELIVERY = "delivery"    # 這一次執行怎麼結束:候選等確認、簡答、報告、未完成

_LABEL = {USER: "提問", ASSISTANT: "AI", THINKING: "思考",
          TOOL_CALL: "呼叫", TOOL_RESULT: "回傳",
          NODE: "節點", CASES: "檢索", CRAG: "CRAG", DELIVERY: "交付"}
_KIND = {v: k for k, v in _LABEL.items()}
_WITH_NAME = ("呼叫", "回傳", "節點")                 # 標題後面帶名字的那幾種
_STRUCTURED = (TOOL_CALL, TOOL_RESULT, NODE, CASES, CRAG, DELIVERY)   # 內容是 JSON
META_KEYS = ("供應商", "模型", "資料組", "組別", "開始", "問題數", "耗時", "token", "結束方式")

_HEADING = re.compile(r"^## \[(\d+)\] (提問|AI|思考|檢索|CRAG|交付|呼叫 (.+)|回傳 (.+)|節點 (.+))\s*$")
_FENCE = re.compile(r"^(`{3,})", re.MULTILINE)
_HEADING_IN_BODY = re.compile(r"^## \[\d+\] ", re.MULTILINE)
_ESCAPED_HEADING = re.compile(r"^\\(## \[\d+\] )", re.MULTILINE)

FINISHED = "完成"
INCOMPLETE = "未完成"


@dataclass
class Entry:
    index: int
    kind: str
    text: str = ""
    tool: str | None = None

    def render(self) -> str:
        label = _LABEL[self.kind]
        if self.tool:
            label = f"{label} {self.tool}"
        head = f"## [{self.index}] {label}"
        body = _escape_headings(self.text)
        if self.kind in _STRUCTURED:
            return f"{head}\n\n{_fence(body, 'json')}\n"
        return f"{head}\n\n{body.strip()}\n"


@dataclass
class Record:
    meta: dict = field(default_factory=dict)
    entries: list[Entry] = field(default_factory=list)
    system: str = ""


def _fence(body: str, lang: str = "") -> str:
    """圍欄要比內容裡最長的一串反引號還長,否則內容含反引號時會把區塊切斷。"""
    longest = max((len(m.group(1)) for m in _FENCE.finditer(body)), default=0)
    ticks = "`" * max(3, longest + 1)
    return f"{ticks}{lang}\n{body}\n{ticks}"


def _escape_headings(body: str) -> str:
    """內容裡如果有一行長得像則別標題,解析時會被當成新的一則。

    跟圍欄長度是同一類災難:寫得進去、讀回來多一則、不報錯。
    寫入時在前面加一個反斜線(md 會渲染成字面的 ##),讀回時還原。
    """
    return _HEADING_IN_BODY.sub(r"\\\g<0>", body)


def _unescape_headings(body: str) -> str:
    return _ESCAPED_HEADING.sub(r"\g<1>", body)


def _as_json(value) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def render_header(meta: dict) -> str:
    lines = ["# 分析紀錄", ""]
    for key in META_KEYS:
        if key in meta:
            lines.append(f"- {key}: {meta[key]}")
    lines += ["", "> token 是供應商回報的數字,只能當參考。金額請看供應商後台。", "", "---", ""]
    return "\n".join(lines)


def render(record: Record) -> str:
    parts = [render_header(record.meta)]
    parts += [e.render() for e in record.entries]
    if record.system:
        parts.append("---\n\n<details><summary>系統指令</summary>\n\n"
                     + _fence(record.system) + "\n\n</details>\n")
    return "\n".join(parts)


def parse(text: str) -> Record:
    """把 md 切回一則一則。與 render 成對,往返必須一致。"""
    record = Record()
    for line in text.splitlines():
        if line.startswith("- ") and ": " in line:
            key, _, value = line[2:].partition(": ")
            if key in META_KEYS:
                record.meta[key] = value.strip()
        if _HEADING.match(line):
            break

    body, _, tail = text.partition("\n---\n\n<details><summary>系統指令</summary>")
    if tail:
        record.system = _strip_fence(tail)

    chunks = _split_headings(body)
    for index, label, payload in chunks:
        tool = None
        kind_label = label
        if label.split(" ", 1)[0] in _WITH_NAME and " " in label:
            kind_label, _, tool = label.partition(" ")
        kind = _KIND.get(kind_label)
        if kind is None:
            continue
        raw = _strip_fence(payload) if kind in _STRUCTURED else payload.strip()
        content = _unescape_headings(raw)
        record.entries.append(Entry(index=index, kind=kind, text=content, tool=tool))
    return record


def _split_headings(text: str) -> list[tuple[int, str, str]]:
    lines = text.splitlines()
    marks = [(i, _HEADING.match(line)) for i, line in enumerate(lines)]
    marks = [(i, m) for i, m in marks if m]
    out = []
    for pos, (i, m) in enumerate(marks):
        end = marks[pos + 1][0] if pos + 1 < len(marks) else len(lines)
        out.append((int(m.group(1)), m.group(2).strip(), "\n".join(lines[i + 1:end])))
    return out


def _strip_fence(payload: str) -> str:
    lines = payload.strip().splitlines()
    start = next((i for i, l in enumerate(lines) if l.startswith("```")), None)
    if start is None:
        return payload.strip()
    ticks = re.match(r"^(`{3,})", lines[start]).group(1)
    end = next((j for j in range(len(lines) - 1, start, -1)
                if lines[j].strip() == ticks), len(lines))
    return "\n".join(lines[start + 1:end])


class RecordWriter:
    """邊跑邊寫。跑掉了也看得到走到哪。"""

    def __init__(self, path: Path, provider: str, model: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.started = datetime.now()
        self.record = Record(meta={
            "供應商": provider, "模型": model,
            "開始": self.started.strftime("%Y-%m-%d %H:%M:%S"),
            "問題數": "0", "耗時": "進行中", "token": "進行中", "結束方式": "進行中",
        })
        self._n = 0
        self._questions = 0
        self._usage: dict[str, int] = {}
        self._flush()

    def add(self, kind: str, text, tool: str | None = None) -> Entry:
        self._n += 1
        body = _as_json(text) if kind in _STRUCTURED else str(text)
        entry = Entry(index=self._n, kind=kind, text=body, tool=tool)
        self.record.entries.append(entry)
        self._flush()
        return entry

    def finalize(self, outcome: str, usage: dict, system: str = "") -> Path:
        """一個對話一個檔。同一個對話裡追問時會重複呼叫,所以要累加不是覆寫。"""
        self._questions += 1
        for key, value in (usage or {}).items():
            if isinstance(value, int):
                self._usage[key] = self._usage.get(key, 0) + value
        seconds = (datetime.now() - self.started).total_seconds()   # 從對話開始算
        self.record.meta["問題數"] = str(self._questions)
        self.record.meta["耗時"] = f"{int(seconds // 60)} 分 {int(seconds % 60)} 秒"
        self.record.meta["token"] = _format_usage(self._usage)
        self.record.meta["結束方式"] = outcome
        self.record.system = system
        self._flush()
        return self.path

    def _flush(self) -> None:
        self.path.write_text(render(self.record), encoding="utf-8")


class MemoryRecordWriter(RecordWriter):
    """不落地的紀錄器 —— 給沒有持久磁碟的環境用(容器、無狀態函式)。

    介面與 RecordWriter 完全相同,差別只有一件事:_flush 什麼都不做。
    內容留在記憶體,要交給人時用 text() 取出。
    需要落地時(例如評估腳本)用檔案版 RecordWriter。

    path 只當識別用的名字,不會被開啟 —— 父類別的 mkdir 落在 ".",
    那個目錄一定存在,exist_ok=True 不會真的動到檔案系統。
    """

    def __init__(self, provider: str, model: str, name: str = "") -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        super().__init__(Path(name or f"analysis_{stamp}.md"), provider, model)

    def _flush(self) -> None:
        """不寫檔。"""

    def text(self) -> str:
        """目前為止的完整紀錄。跑到一半也叫得動。"""
        return render(self.record)

    @property
    def name(self) -> str:
        return self.path.name


def _format_usage(usage: dict) -> str:
    if not usage:
        return "無資料"
    keys = [("輸入", ("input_tokens", "prompt_tokens")),
            ("輸出", ("output_tokens", "completion_tokens"))]
    parts = []
    for label, names in keys:
        value = next((usage[n] for n in names if usage.get(n) is not None), None)
        if value is not None:
            parts.append(f"{label} {int(value):,}")
    return " / ".join(parts) if parts else "無資料"


# ── 解題軌跡 ──────────────────────────────────────────────────────────
# 入庫用。逐字紀錄太大(一次 compare_groups 的回傳就近 2 萬字),照原樣放進知識庫
# 全是雜訊;只放報告又看不到方法怎麼一步一步走、在哪裡被糾正。所以從紀錄裡抽出
# 「做了什麼、看到哪個關鍵數字、誰說了什麼」,工具回傳本體不放。
# 程式抽,不經 LLM:照抄不會漏掉被糾正的地方,也不會編,而且不花錢。

_STAGES = {"reviewing", "grading", "finish", "submit_candidates"}
_UNICODE = re.compile(r"\\u([0-9a-fA-F]{4})")
_MAX_SAY = 500


def trajectory(text: str, question: str = "") -> str:
    """逐字紀錄 → 解題軌跡。只取 question 那一題:從它開始,到交出結論為止。"""
    entries = parse(text).entries
    start = _question_start(entries, question)
    handles: dict[str, str] = {}
    lines: list[str] = []
    pending: tuple[str, dict] | None = None
    seen_finish = False

    for entry in entries[start:]:
        if entry.kind == USER:
            if seen_finish:                # 交出結論之後的使用者訊息 = 下一題了
                break
            lines.append(f"【使用者】{entry.text.strip()}")
        elif entry.kind == ASSISTANT and not seen_finish:
            said = _plain(entry.text.strip())
            lines.append(f"【模型】{said[:_MAX_SAY]}{'…' if len(said) > _MAX_SAY else ''}")
        elif entry.kind == TOOL_CALL:
            args = _load(entry.text)
            if entry.tool == "reviewing":
                ok = isinstance(args, dict) and args.get("pass")
                lines.append("【審核】通過" if ok else
                             f"【審核】退回:{_plain(str((args or {}).get('comment', '')))}")
            elif entry.tool == "submit_candidates":
                cands = (args or {}).get("candidates") or []
                note = _plain(str((args or {}).get("note") or ""))
                lines.append("【提交候選】" + "".join(f"\n- {_plain(str(c))}" for c in cands)
                             + (f"\n(說明:{note})" if note else ""))
            elif entry.tool == "finish":
                lines.append("【交出結論】")
                seen_finish = True
            elif entry.tool not in _STAGES:
                pending = (entry.tool or "", args if isinstance(args, dict) else {})
        elif entry.kind == TOOL_RESULT and pending:
            name, args = pending
            result = _load(entry.text)
            _remember(handles, name, args, result)
            lines.append(f"【呼叫 {name}】{_args(args, handles)}\n  → {_fact(name, result)}")
            pending = None
    return "\n".join(lines)


def _question_start(entries: list[Entry], question: str) -> int:
    wanted = (question or "").strip()
    users = [i for i, e in enumerate(entries) if e.kind == USER]
    if wanted:
        for i in reversed(users):
            if entries[i].text.strip() == wanted:
                return i
    return users[0] if users else 0


def _load(text: str):
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return text


def _plain(text: str) -> str:
    r"""模型有時把中文寫成 \u6392 這種跳脫字元,還原成看得懂的字。"""
    return _UNICODE.sub(lambda m: chr(int(m.group(1), 16)), text)


def _remember(handles: dict, name: str, args: dict, result) -> None:
    """識別碼換成人看得懂的名字:ds019 → L004。"""
    if not isinstance(result, dict) or not result.get("handle"):
        return
    if name == "load_dataset":
        picked = args.get("lines")
        handles[result["handle"]] = "+".join(picked) if picked else "全廠"
    elif name == "filter_dataset":
        parent = handles.get(args.get("handle", ""), args.get("handle", ""))
        handles[result["handle"]] = f"{parent} 中 {result.get('condition', '')}".strip()


def _args(args: dict, handles: dict) -> str:
    shown = []
    for key, value in args.items():
        if key in ("handle", "handle_good", "handle_bad") and isinstance(value, str):
            value = handles.get(value, value)
        shown.append(f"{key}={json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value}")
    return "、".join(shown) or "(不帶參數)"


def _fact(name: str, result) -> str:
    """每一步只留一個看得出「所以這樣判斷」的關鍵數字,不放整段回傳。"""
    if not isinstance(result, dict):
        return "(回傳格式看不懂)"
    if "error" in result:
        return f"錯誤:{_plain(str(result['error']))}"
    if name == "load_dataset":
        return f"{result.get('n_lines', '?')} 條產線、{result.get('n_rows', '?')} 件"
    if name == "filter_dataset":
        return f"{result.get('n_rows', '?')} 件"
    if name == "compare_groups":
        top = []
        for row in (result.get("rows") or [])[:5]:
            if not row.get("available", True):
                continue
            u = row.get("u_good_x_median")
            top.append(f"{row['column']}(比值 {row['ratio']:.2f}"
                       + (f"、u 倍數 {u}" if u is not None else "") + ")")
        return "排名前 5:" + "、".join(top)
    if name == "describe_columns":
        cols = (result.get("columns") or [])[:5]
        return "、".join(f"{c['column']} 中位數 {c['median']:.4g}、u_percent {c['u_percent']:.2f}"
                        for c in cols) or "(沒有欄位)"
    if name == "evaluate_threshold":
        head = ""
        if result.get("target"):
            t = result["target"]
            head = f"依 {t.get('line')} 攔 {float(t.get('rate', 0)):.0%} 算出門檻;"
        parts = []
        for r in (result.get("results") or [])[:4]:
            focus = "、".join(f"{k} {v:.2%}" for k, v in (r.get("focus_lines") or {}).items())
            parts.append(f"門檻 {r['threshold']:.4g}:{focus};全廠 {r['overall_cut_rate']:.2%}、"
                         f"{r['n_lines_with_any_cut']} 條產線")
        return head + " / ".join(parts)
    if name == "time_profile":
        out = []
        for line, prof in (result.get("per_line") or {}).items():
            if "error" in prof:
                out.append(f"{line} 錯誤")
            elif prof.get("delta_pct_first_to_last") is not None:
                out.append(f"{line} 首末變化 {prof['delta_pct_first_to_last']:+.1f}%")
            else:
                out.append(f"{line} 首末變化量 {prof.get('delta_first_to_last', 0):+.4g}")
        return "、".join(out)
    return "完成"
