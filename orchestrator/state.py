"""L4 — 工作記憶。

一次執行的狀態。跨請求時整包序列化成 JSON 交給瀏覽器保管 —— 伺服器不留
進行中的對話,所以「用完就收」的環境照樣跑得動,關掉瀏覽器等於作廢。

分析是同一段完整對話(history):模型直接呼叫工具,每一次工具回傳都完整留在
對話裡。如果拆成好幾個各自重新組 prompt 的節點,每個節點只看得到
截斷過的摘要,模型每一輪都要重推「我現在走到哪」,會忘了給行動、
漏掉被截掉的真訊號。
"""
from __future__ import annotations

from typing import Any, TypedDict

# 交付形式
PLAN_CONFIRM = "plan_confirm"   # 候選清單,請使用者確認
SHORT = "short"                 # 一兩句話就講得完
REPORT = "report"               # 完整證據鏈

# 審核的兩個出口
REVIEW_CANDIDATES = "candidates"
REVIEW_CONCLUSION = "conclusion"

# CRAG 的分流:決定 analyst 拿到哪一種「過去案例怎麼用」的指令(roles.ROUTE_RULES)
ROUTE_METHOD = "method"                   # 有可執行的方法(分析方法或解題範例)
ROUTE_BACKGROUND = "background_only"      # 只有背景知識(現有工具做不到)
ROUTE_NONE = "none"                       # 補撈後還是沒有
ROUTE_LABELS = {ROUTE_METHOD: "有可執行的方法", ROUTE_BACKGROUND: "只有背景知識",
                ROUTE_NONE: "補撈後還是沒有"}


class State(TypedDict, total=False):
    # ── 入口帶進來的 ──
    question: str
    human_reply: str          # 使用者對候選清單的回覆。新問題時為空
    prior: list[dict]         # 對話記憶:前幾題問了什麼、結論是什麼
    oplog: list[dict]         # 產生識別碼的操作序列,照著重跑就能重建 handle
    cases: list[dict]         # 過去案例的全文。CRAG 之後只留判為有用的,給 review、write
    extra: list[dict]         # 名額外的候選。CRAG 判斷不夠時往下撈,用完就清空
    cases_brief: list[dict]   # 給 analyst 的過去案例:方法、背景知識全文;範例是 CRAG 改寫的精簡版
    rag_route: str            # CRAG 的分流(ROUTE_*)
    crag: dict                # CRAG 這一次的判斷紀錄(畫面與逐字紀錄用)

    # ── 分析迴圈 ──
    history: list[dict]       # analyze 的完整對話(中性格式,見 providers.py)
    compared: bool            # 這一題呼叫過 compare_groups
    submitted: bool           # 候選清單已經交給使用者
    confirmed: bool           # 使用者回覆過候選清單
    candidates: list[str]
    conclusion: str           # analyze 呼叫 finish 時交出的結論
    nudges: int
    limit_hit: bool           # 工具輪數到上限

    # ── 審核與交付 ──
    review_stage: str         # 這次審的是候選還是結論
    review: str               # 最近一次審核意見
    reviews: int
    delivery_kind: str
    delivery: str

    # ── 圖自己用的 ──
    route: str
    tool_turns: int
    outcome: str
    reason: str


def new_state(question: str, *, prior: list[dict] | None = None,
              oplog: list[dict] | None = None) -> State:
    """新的一題。只帶對話記憶與操作紀錄,其餘全部從頭開始。"""
    return {
        "question": question,
        "human_reply": "",
        "prior": list(prior or []),
        "oplog": list(oplog or []),
        "cases": [],
        "extra": [],
        "cases_brief": [],
        "rag_route": "",
        "crag": {},
        "history": [],
        "compared": False,
        "submitted": False,
        "confirmed": False,
        "candidates": [],
        "conclusion": "",
        "nudges": 0,
        "limit_hit": False,
        "review_stage": "",
        "review": "",
        "reviews": 0,
        "delivery_kind": "",
        "delivery": "",
        "tool_turns": 0,
    }


def resume_update(state: State, human_reply: str) -> dict[str, Any]:
    """User 回覆候選清單之後,接回分析之前要改的欄位。

    使用者只回一次:不論照原樣還是有調整,這題之後都不再停下來問。
    """
    history = [*(state.get("history") or []),
               {"role": "user", "content": f"使用者對候選清單的回覆:\n{human_reply}"}]
    return {
        "human_reply": human_reply,
        "history": history,
        "confirmed": True,
        "conclusion": "",
        "nudges": 0,
        "limit_hit": False,
        "review_stage": "",
        "review": "",
        "reviews": 0,
        "delivery_kind": "",
        "delivery": "",
    }


# ── 給模型看的文字 ────────────────────────────────────────────────────

def prior_text(state: State) -> str:
    items = state.get("prior") or []
    if not items:
        return "(這是這個對話的第一題)"
    return "\n".join(f"- 問:{it.get('question', '')}\n  結論:{it.get('conclusion', '')}"
                     for it in items)


# 知識庫的類別,給模型看的標籤。roles.py 的指令照這三個標籤講怎麼用
KIND_LABELS = {"method": "分析方法", "background": "背景知識", "example": "解題範例"}


def cases_text(state: State) -> str:
    items = state.get("cases") or []
    if not items:
        return "(沒有找到相關的過去案例)"
    return "\n\n".join(f"[{KIND_LABELS.get(it.get('kind', ''), '參考資料')}] {it.get('source', '')}\n"
                       f"{it.get('text', '')}" for it in items)


def brief_text(state: State) -> str:
    """給 analyst 的過去案例。方法、背景知識是全文;範例是 CRAG 改寫的精簡版(做法相同的合併成一份)。"""
    items = state.get("cases_brief") or []
    if not items:
        return "(沒有找到相關的過去案例)"
    blocks = []
    for it in items:
        sources = [s for s in it.get("sources") or [] if s]
        title = "、".join(sources)
        if it.get("form") == "改寫":
            title += f"(CRAG 改寫,合併 {len(sources)} 份)" if len(sources) > 1 else "(CRAG 改寫)"
        blocks.append(f"[{KIND_LABELS.get(it.get('kind', ''), '參考資料')}] {title}\n{it.get('text', '')}")
    return "\n\n".join(blocks)


def transcript_text(state: State) -> str:
    """整段分析過程,給審核與撰寫看。工具回傳不截斷 —— 它們要能拿結論對照原始數字。"""
    lines = []
    calls: dict[str, str] = {}
    for item in state.get("history") or []:
        role = item.get("role")
        if role == "user":
            lines.append(f"【訊息】\n{item.get('content', '')}")
        elif role == "assistant":
            if item.get("text"):
                lines.append(f"【分析者】\n{item['text']}")
            for c in item.get("tool_calls") or []:
                calls[c.id] = c.name
                lines.append(f"【呼叫 {c.name}】{c.arguments or {}}")
        elif role == "tool":
            for r in item.get("results") or []:
                lines.append(f"【{calls.get(r.get('id'), '工具')} 回傳】\n{r.get('content', '')}")
    return "\n\n".join(lines) or "(沒有分析過程)"


def summary(state: State) -> dict[str, Any]:
    """給畫面的 State 檢視。只放人需要看的,不放整段對話。"""
    return {
        "問題": state.get("question", ""),
        "工具輪數": int(state.get("tool_turns", 0)),
        "比較過": bool(state.get("compared")),
        "候選已提交": bool(state.get("submitted")),
        "使用者已確認": bool(state.get("confirmed")),
        "候選": list(state.get("candidates") or []),
        "審核意見": state.get("review", ""),
        "提醒次數": int(state.get("nudges", 0)),
        "過去案例": [c.get("source", "") for c in state.get("cases") or []],
        "CRAG 分流": ROUTE_LABELS.get(state.get("rag_route", ""), ""),
    }
