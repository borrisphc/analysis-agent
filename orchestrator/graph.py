"""L4 — 編排層。分析是一段連續對話,graph 只管外圈。

    入口(程式)── 新問題:retriever(檢索過去案例)→ crag(判斷夠不夠、補撈、改寫範例)→ analyst
                 帶回覆:從 awaiting 接著跑 → analyst(不重新檢索、不重跑 CRAG)
    analyst ⇄ tools          模型直接呼叫工具,完整回傳留在同一段對話裡
    analyst → reviewer(候選)→ awaiting   停下來等使用者確認
    analyst → reviewer(結論)→ writer → END   最終答案
    analyst 只講話           → 提醒後回 analyst
    出錯 / 截斷              → END(未完成)
    收尾(程式)── 圖跑完之後:寫交付文字、通知畫面、標記怎麼結束

收尾不是節點:它沒有判斷要做,要不要結束在前一步路由時就決定了。
流程圖上跟入口(User Question)對稱的那一站,由這裡寫一筆「節點」紀錄點亮:
簡答或報告是 deliver(Final Answer),候選清單是 awaiting(User Comment)。

分析不拆成多個節點輪流跑:每個節點都是全新呼叫,只看得到截斷過的摘要,
實跑比一段連續對話差。graph 的價值在迴圈外面:確認點、審核、撰寫、檢索過去案例。

人的介入用 interrupt / resume:awaiting 節點呼叫 interrupt(),這一次執行就停在那裡結束。
checkpoint 用標準的 MemorySaver,但請求結束時匯出成字串交給瀏覽器保管(orchestrator/checkpoint.py);
使用者回覆後是新的一次執行:放回 checkpoint,以 Command(resume=回覆) 接下去。
伺服器不留進行中的對話 —— 用完就收的環境照樣跑得動,關掉瀏覽器等於作廢。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from domain.prompts import DOMAIN_BRIEF
from orchestrator import checkpoint as ckpt
from orchestrator import record as rec
from orchestrator import state as st
from orchestrator.config import Config, Runtime, load_config
from orchestrator.nodes import analyst, crag, reviewer, tools, writer
from orchestrator.nodes._ask import Callbacks, Context, NodeError
from orchestrator.providers import build_provider

# 畫面上的流程圖要跟這份一致(tests 會比對 shells/web/src/loop.ts 的 STATIONS)
# LLM 節點用角色名詞(analyst / reviewer / writer),程式節點不動。
# 路由的值(state["route"])是「下一步做什麼」,沿用 analyze / review / write,由下面的對照表接到節點
NODES = ("retriever", "crag", "analyst", "tools", "reviewer", "writer", "awaiting")
# 收尾時點亮的站。deliver 跟入口的 entry 一樣是程式的站,不是圖的節點;
# awaiting 是圖上停下來等 User 的節點,燈一樣由收尾點亮(停住的那一刻節點還沒做完)
DELIVER = "deliver"
AWAITING = "awaiting"

@dataclass
class RunResult:
    outcome: str
    reason: str
    delivery: str
    delivery_kind: str
    record_path: Path | None
    checkpoint: str = ""        # 交給瀏覽器保管的 checkpoint 字串
    usage: dict = field(default_factory=dict)
    seconds: float = 0.0
    tool_turns: int = 0

    @property
    def finished(self) -> bool:
        return self.outcome == rec.FINISHED

    @property
    def awaiting_human(self) -> bool:
        """交付的是候選清單、在等使用者確認 —— 這題還沒做完。"""
        return self.delivery_kind == st.PLAN_CONFIRM


class Runner:
    """把供應商、工具、紀錄綁在一起,跑一次(或一段)分析。"""

    def __init__(self, provider, execute: Callable[[str, dict], Any],
                 runtime: Runtime, writer_: rec.RecordWriter,
                 retrieve: Callable[[str], dict] | None = None,
                 methods: Callable[[], list] | None = None,
                 callbacks: Callbacks | None = None,
                 saver: MemorySaver | None = None) -> None:
        self.ctx = Context(provider=provider, runtime=runtime, writer=writer_,
                           execute=execute, cb=callbacks or Callbacks())
        if retrieve is not None:
            self.ctx.retrieve = retrieve
        if methods is not None:
            self.ctx.methods = methods
        self.saver = saver or ckpt.new_saver()
        self.graph = self._build()

    # ── 接線 ────────────────────────────────────────────────────────
    def _build(self):
        ctx = self.ctx
        g = StateGraph(st.State)
        g.add_node("retriever", crag.make_retrieve(ctx))
        g.add_node("crag", crag.make(ctx))
        g.add_node("analyst", analyst.make(ctx))
        g.add_node("tools", tools.make(ctx))
        g.add_node("reviewer", reviewer.make(ctx))
        g.add_node("writer", writer.make(ctx))
        g.add_node("awaiting", _awaiting)

        g.add_edge(START, "retriever")
        g.add_edge("retriever", "crag")
        g.add_edge("crag", "analyst")
        g.add_conditional_edges("analyst", _route,
                                {"tools": "tools", "review": "reviewer",
                                 "analyze": "analyst", "incomplete": END})
        g.add_edge("tools", "analyst")
        g.add_conditional_edges("reviewer", _route,
                                {"analyze": "analyst", "write": "writer",
                                 "deliver": "awaiting"})
        g.add_edge("awaiting", "analyst")
        g.add_edge("writer", END)
        return g.compile(checkpointer=self.saver)

    # ── 對外 ────────────────────────────────────────────────────────
    def run(self, text: str, oplog: list[dict] | None = None) -> RunResult:
        """跑一次。停在候選清單等 User 時,這句話就是回覆;否則是新的一題。

        oplog:外殼洗過的操作紀錄。新的一題用它,不給就沿用上一份 checkpoint 裡的。
        """
        started = datetime.now()
        text = (text or "").strip()
        self.ctx.writer.add(rec.USER, text)
        self.ctx.cb.event("user", text=text)

        state, payload = self._entry(text, oplog)
        limit = 3 * self.ctx.runtime.max_tool_turns + 30
        try:
            out = dict(self.graph.invoke(payload, {**ckpt.CONFIG, "recursion_limit": limit}))
            out.pop("__interrupt__", None)   # 停在 awaiting:交付的候選清單已在 State 裡
            final: dict = self._deliver(out)
        except NodeError as exc:
            final = {**state, "outcome": rec.INCOMPLETE, "reason": str(exc)}
            self.ctx.cb.event("incomplete", reason=str(exc))
        except Exception as exc:  # noqa: BLE001 —— 讀者是使用者,不能讓連線無聲斷掉
            reason = f"{type(exc).__name__}: {exc}"
            final = {**state, "outcome": rec.INCOMPLETE, "reason": reason}
            self.ctx.cb.event("error", message=reason)

        outcome = final.get("outcome", rec.INCOMPLETE)
        seconds = (datetime.now() - started).total_seconds()
        # 這一次怎麼結束。重播靠它決定:停在候選等 User 確認、還是交出答案
        self.ctx.writer.add(rec.DELIVERY, {
            "outcome": outcome, "reason": final.get("reason", ""),
            "delivery_kind": final.get("delivery_kind", ""),
            "awaiting_human": final.get("delivery_kind") == st.PLAN_CONFIRM,
            "seconds": round(seconds, 1), "tool_turns": int(final.get("tool_turns", 0))})
        path = self.ctx.writer.finalize(outcome, self.ctx.usage, DOMAIN_BRIEF)
        self.ctx.cb.event("finished", outcome=outcome,
                          reason=final.get("reason", ""), seconds=seconds)

        return RunResult(
            outcome=outcome, reason=final.get("reason", ""),
            delivery=final.get("delivery", ""),
            delivery_kind=final.get("delivery_kind", ""),
            record_path=path, checkpoint=ckpt.export(self.saver),
            usage=dict(self.ctx.usage), seconds=seconds,
            tool_turns=int(final.get("tool_turns", 0)))

    def _entry(self, text: str, oplog: list[dict] | None) -> tuple[st.State, Any]:
        """入口。程式,不是節點 —— 只是把這次執行的起點擺好。回 (入口的 State, 送進圖的東西)。

        停在 awaiting:送 resume,圖從 awaiting 接著跑;過去案例沿用上次撈的。
        新問題:上一題收進對話記憶,其餘從頭開始;檢索由圖上的 retrieve 節點做。
        """
        snap = self.graph.get_state(ckpt.CONFIG)
        prev = dict(snap.values or {})
        resuming = "awaiting" in (snap.next or ())
        if resuming:
            state: st.State = {**prev, **st.resume_update(prev, text)}
            payload: Any = Command(resume=text)
        else:
            carried = _carry(prev)
            state = st.new_state(text, prior=carried["prior"],
                                 oplog=carried["oplog"] if oplog is None else oplog)
            payload = state
        self.ctx.enter("entry", state, resuming=resuming)
        return state, payload


    def _deliver(self, final: dict) -> dict:
        """收尾。圖跑到 END 之後,把交付的東西交出去、標記這次怎麼結束。"""
        if final.get("outcome") == rec.INCOMPLETE or not final.get("delivery"):
            reason = final.get("reason") or "沒有產出可交付的內容"
            self.ctx.cb.event("incomplete", reason=reason)
            return {**final, "outcome": rec.INCOMPLETE, "reason": reason}
        kind = final.get("delivery_kind", "")
        self.ctx.enter(AWAITING if kind == st.PLAN_CONFIRM else DELIVER, final)
        text = final["delivery"]
        self.ctx.writer.add(rec.ASSISTANT, text)
        self.ctx.cb.event("final", text=text, delivery_kind=kind)
        return {**final, "outcome": rec.FINISHED, "reason": _reason(kind)}


def _reason(kind: str) -> str:
    return {st.PLAN_CONFIRM: "候選清單已交付,等待使用者確認",
            st.SHORT: "審核通過,以簡答交付",
            st.REPORT: "審核通過,以完整報告交付"}.get(kind, "交付完成")


def _route(state: st.State) -> str:
    return state.get("route", "")


def _awaiting(state: st.State) -> dict:
    """User Comment。候選清單交出去後停在這裡,User 回覆後從這裡接回分析。"""
    reply = interrupt({"candidates": list(state.get("candidates") or [])})
    return {**st.resume_update(state, str(reply)), "route": "analyze"}


def _carry(prev: st.State) -> dict:
    """新的一題要從上一題帶走什麼。

    上一題做完了(簡答或報告)就把它收進對話記憶,分析對話不帶 ——
    下一題不該看到上一題的工具回傳,那是雜訊不是記憶。
    """
    prior = list(prev.get("prior") or [])
    if (prev.get("question") and prev.get("delivery")
            and prev.get("delivery_kind") != st.PLAN_CONFIRM):
        prior.append({"question": prev["question"],
                      "conclusion": prev["delivery"][:600]})
    return {"prior": prior[-8:], "oplog": list(prev.get("oplog") or [])}


def new_record_writer(cfg: Config, provider_name: str | None = None,
                      records_dir: Path | None = None) -> rec.RecordWriter:
    """開一份新的對話紀錄。一個對話一個檔。"""
    provider_cfg = cfg.pick(provider_name)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = (records_dir or cfg.runtime.records_dir) / f"analysis_{stamp}.md"
    return rec.RecordWriter(path, provider_cfg.name, provider_cfg.model)


def build_runner(question_provider: str | None = None, *, config: Config | None = None,
                 analysis=None, callbacks: Callbacks | None = None,
                 records_dir: Path | None = None,
                 writer_: rec.RecordWriter | None = None,
                 retrieve: Callable[[str], dict] | None = None,
                 methods: Callable[[], list] | None = None,
                 saver: MemorySaver | None = None) -> Runner:
    """組好一個可跑的 Runner。領域相關的東西全部向 L1/L3 取。

    saver:裝著上一份 checkpoint 的 MemorySaver(由 checkpoint.restore 還原)。不給就是新對話。
    """
    from knowledge.index import method_catalog, retrieve_cases
    from tools.interface import Analysis

    cfg = config or load_config()
    provider_cfg = cfg.pick(question_provider)
    api = analysis if analysis is not None else Analysis()
    writer_ = writer_ or new_record_writer(cfg, question_provider, records_dir)
    return Runner(provider=build_provider(provider_cfg, cfg.runtime),
                  execute=lambda name, args: getattr(api, name)(**args),
                  runtime=cfg.runtime, writer_=writer_,
                  retrieve=retrieve or retrieve_cases, methods=methods or method_catalog,
                  callbacks=callbacks, saver=saver)
