"""L4 — 節點共用的東西:怎麼問模型、怎麼記帳、怎麼往外送事件。

兩種問法:
  ask_json —— 要結構化答案。給模型唯一一個「回報」工具,它要發言就只能照
              schema 填。解不出來就再要一次,兩次都不行就讓這次執行收在未完成,
              不要拿半成品往下走。
  ask_text —— 要給人看的文字。邊生成邊往外送,畫面才不會空白。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from orchestrator import record as rec
from orchestrator import roles
from orchestrator.config import Runtime
from orchestrator.providers import Provider

MAX_FORMAT_RETRIES = 1


class NodeError(RuntimeError):
    """這一步沒辦法產出可用的結果。由圖轉成「未完成」,不往下傳半成品。"""


@dataclass
class Callbacks:
    on_text: Callable[[str], None] | None = None
    on_thinking: Callable[[str], None] | None = None
    on_event: Callable[[str, dict], None] | None = None

    def event(self, kind: str, **payload) -> None:
        if self.on_event:
            self.on_event(kind, payload)


@dataclass
class Context:
    """一次執行裡,所有節點共用的周邊。節點自己不碰供應商設定。"""
    provider: Provider
    runtime: Runtime
    writer: rec.RecordWriter
    execute: Callable[[str, dict], Any]          # 真正的工具:名稱 + 參數 -> 回傳
    # 檢索:問題 -> {"hits": 交出去的, "extra": 名額外的候選}
    retrieve: Callable[[str], dict] = lambda _q: {"hits": [], "extra": []}
    # 方法清單:知識庫裡所有分析方法 -> [{"entry_id", "source", "applies", "not_applies", "text"}]
    methods: Callable[[], list] = lambda: []
    cb: Callbacks = field(default_factory=Callbacks)
    usage: dict[str, int] = field(default_factory=dict)

    # ── 對模型 ──────────────────────────────────────────────────────
    def ask_json(self, stage: str, system: str, user: str, schema: dict,
                 purpose: str) -> dict:
        self.cb.event("status", stage=stage)
        tools = [roles.report_tool(schema, purpose)]
        history = [{"role": "user", "content": user}]

        for attempt in range(MAX_FORMAT_RETRIES + 1):
            forced = roles.REPORT_TOOL if self.runtime.force_tool_choice else None
            turn = self.provider.stream_turn(system, history, tools,
                                             on_thinking=self.cb.on_thinking,
                                             force_tool=forced)
            self._account(turn.usage)
            if not turn.ok:
                # 往外送一則 error —— 使用者要看得到是供應商掛了,不是分析做不出來
                self.cb.event("error", message=turn.error or "")
                raise NodeError(f"{stage}:供應商呼叫失敗 —— {turn.error}")
            if turn.thinking:
                self.writer.add(rec.THINKING, turn.thinking)

            payload = _pick_report(turn)
            if payload is not None:
                self.writer.add(rec.TOOL_CALL, payload, tool=stage)
                return payload

            if attempt >= MAX_FORMAT_RETRIES:
                break
            history = [*history,
                       {"role": "assistant", "text": turn.text,
                        "tool_calls": turn.tool_calls},
                       {"role": "user",
                        "content": f"請改用 {roles.REPORT_TOOL} 工具回答,"
                                   "所有必填欄位都要填,不要用文字回覆。"}]

        raise NodeError(f"{stage}:模型沒有照格式回報,試了兩次")

    def ask_text(self, stage: str, system: str, user: str) -> str:
        self.cb.event("status", stage=stage)
        turn = self.provider.stream_turn(system,
                                         [{"role": "user", "content": user}], [],
                                         on_text=self.cb.on_text,
                                         on_thinking=self.cb.on_thinking)
        self._account(turn.usage)
        if not turn.ok:
            self.cb.event("error", message=turn.error or "")
            raise NodeError(f"{stage}:供應商呼叫失敗 —— {turn.error}")
        text = (turn.text or "").strip()
        if not text:
            raise NodeError(f"{stage}:模型沒有產出任何文字")
        return text

    # ── 畫面 ────────────────────────────────────────────────────────
    def enter(self, name: str, state: dict, **extra) -> None:
        """每進入一個節點送一次:畫面上的流程圖靠它亮起目前的位置。"""
        from orchestrator import state as st   # 避免循環匯入
        summary = st.summary(state)
        self.cb.event("node", name=name, state=summary, **extra)
        # 同一份也寫進逐字紀錄:重播靠它讓流程圖亮燈、State 檢視更新
        self.writer.add(rec.NODE, {"name": name, **extra, "state": summary}, tool=name)

    # ── 記帳 ────────────────────────────────────────────────────────
    def _account(self, usage: dict) -> None:
        for key, value in (usage or {}).items():
            if isinstance(value, int):
                self.usage[key] = self.usage.get(key, 0) + value


def _pick_report(turn) -> dict | None:
    """模型可能同時講話又呼叫工具。只認回報工具,參數壞掉(通常是被截斷)當沒有。"""
    for call in turn.tool_calls:
        if call.name == roles.REPORT_TOOL and isinstance(call.arguments, dict):
            return call.arguments
    return None
