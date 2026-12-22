"""分析對話 —— 用 SSE 把圖跑的過程邊跑邊送出去。

除了對話與工具的事件,各節點也會送自己的事件
(plan / reasoning / review / resume / cases),前端不認得的一律忽略。

為什麼是 SSE 不是 websocket:SSE 是單向的,一次請求的生命週期內結束,
所以整條路可以跑在「來一個請求、做完就消失」的環境裡。

圖用標準的 MemorySaver,但存放位置在瀏覽器:每次請求結束把最新的 checkpoint 匯出成字串
交給瀏覽器,下一次請求開新的 MemorySaver 放回去(orchestrator/checkpoint.py)。
題目還沒做完(停在 User Comment 等確認)時,接著跑就是從那個 checkpoint resume;
瀏覽器關掉分頁就作廢,伺服器這邊沒有東西要清。

模式(mode)決定 RAG 的做法,跟評估的三組一樣:naive 不做 Rerank、rerank 不開 CRAG、crag 全開。
記憶體不足 6 GB 的環境(knowledge/capacity.py)沒有 Rerank 模型,要 Rerank 的兩種模式直接回錯誤,
不偷偷退回向量檢索 —— 那樣跑出來的就不是畫面上選的模式。
"""
from __future__ import annotations

import json
import queue
import threading
from dataclasses import replace
from datetime import datetime

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from domain.seeds import DEFAULT_SEED
from knowledge.capacity import RERANK_MIN_BYTES, rerank_enabled
from knowledge.index import retrieve_cases
from orchestrator import checkpoint as ckpt
from orchestrator import record as rec
from orchestrator.graph import build_runner
from orchestrator.nodes._ask import Callbacks
from shells.api.deps import ProviderDep, analysis_for, runtime_config
from shells.api.session import MAX_RECORD_CHARS, clean_oplog, clean_seed

router = APIRouter()

_SENTINEL = object()

# 代號: (正式名稱, 做 Rerank, 開 CRAG)。對應評估的 A/B/C(scripts/eval_agent.py 的 GROUPS)
MODES = {
    "naive": ("Naive RAG", False, False),
    "rerank": ("Rerank RAG", True, False),
    "crag": ("Corrective RAG(CRAG)", True, True),
}
DEFAULT_MODE = "crag"


def clean_mode(raw) -> str:
    """模式是瀏覽器送上來的,不認得就用預設(CRAG 全開)。"""
    return raw if raw in MODES else DEFAULT_MODE


def mode_parts(provider, mode: str):
    """這個模式的 build_runner 設定與檢索函式。CRAG 關掉時照樣經過 crag 節點,走「CRAG 已關閉」那條退回。"""
    _, rerank, crag = MODES[clean_mode(mode)]
    cfg = runtime_config(provider)
    cfg = replace(cfg, runtime=replace(cfg.runtime, crag=crag))
    return cfg, (lambda question: retrieve_cases(question, rerank=rerank))


class Ask(BaseModel):
    question: str
    # 瀏覽器保管的狀態。全部有預設值 —— 第一題什麼都不用帶
    seed: int = DEFAULT_SEED
    oplog: list[dict] = Field(default_factory=list)
    checkpoint: str = ""        # 圖的 checkpoint(orchestrator/checkpoint.py 匯出的字串)
    record: str = ""
    record_name: str = ""
    record_started: str = ""
    questions: int = 0
    usage: dict = Field(default_factory=dict)
    mode: str = DEFAULT_MODE    # naive | rerank | crag。同一段分析對話內不換(換了就是開新對話)


class ConversationRecordWriter(rec.MemoryRecordWriter):
    """跨請求續寫同一份紀錄。一個對話一份。

    兩次提問可能落在不同行程,所以上一次的內容是瀏覽器送上來的,
    不是從伺服器某個地方撈的。格式只有 orchestrator/record.py 這一份實作,
    前端只負責原樣保管。
    """

    def __init__(self, provider: str, model: str, body: Ask) -> None:
        super().__init__(provider, model, name=body.record_name or "")
        # 哪一組資料。重播按鈕只在同一組資料出現,別組的答案對不上
        self.record.meta["資料組"] = str(clean_seed(body.seed))
        self.record.meta["模式"] = MODES[clean_mode(body.mode)][0]
        if body.record.strip():
            old = rec.parse(body.record)
            self.record.entries = list(old.entries)
            self._n = len(old.entries)
            if old.meta.get("開始"):
                self.record.meta["開始"] = old.meta["開始"]
        self._questions = max(0, int(body.questions or 0))
        self._usage = dict(body.usage or {})
        if body.record_started:
            try:
                self.started = datetime.fromisoformat(body.record_started)
            except ValueError:
                pass


def _sse(kind: str, payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False, default=str)
    return f"event: {kind}\ndata: {body}\n\n"


def _refuse(message: str, reason: str) -> StreamingResponse:
    return StreamingResponse(
        iter([_sse("error", {"message": message}),
              _sse("done", {"outcome": rec.INCOMPLETE, "reason": reason})]),
        media_type="text/event-stream")


@router.post("/chat")
def chat(body: Ask, provider: ProviderDep):
    text = (body.question or "").strip()
    if not text:
        return _refuse("問題是空的。", "空提問")
    name, rerank, _ = MODES[clean_mode(body.mode)]
    if rerank and not rerank_enabled():
        return _refuse(f"此執行環境可用記憶體不足 {RERANK_MIN_BYTES // 2**30} GB,"
                       f"{name} 的即時分析已停用。請改用 Naive RAG,或於本機執行完整版。", "模式停用")

    events: queue.Queue = queue.Queue()

    def emit(kind: str, payload: dict) -> None:
        events.put((kind, payload))

    callbacks = Callbacks(
        on_text=lambda delta: emit("text", {"delta": delta}),
        on_thinking=lambda delta: emit("thinking", {"delta": delta}),
        on_event=emit,
    )

    def work() -> None:
        try:
            seed = clean_seed(body.seed)
            # 壞掉、太長、型別不在白名單的 checkpoint,restore 一律當新對話
            saver = ckpt.restore(body.checkpoint)
            oplog = clean_oplog(ckpt.values(saver).get("oplog") or body.oplog)

            writer = ConversationRecordWriter(provider.name, provider.model, body)
            config, retrieve = mode_parts(provider, body.mode)
            runner = build_runner(config=config, retrieve=retrieve,
                                  analysis=analysis_for(oplog, seed),
                                  writer_=writer, callbacks=callbacks, saver=saver)
            # 停在「等你確認方向」時,這句就是回覆;Runner 從 checkpoint 自己判斷
            result = runner.run(text, oplog=oplog)

            emit("done", {
                "outcome": result.outcome, "reason": result.reason,
                "final_text": result.delivery,
                "delivery_kind": result.delivery_kind,
                "awaiting_human": result.awaiting_human,
                "seconds": result.seconds, "tool_turns": result.tool_turns,
                # 瀏覽器要存回去的新狀態
                "state": {
                    "seed": seed,
                    "oplog": list(ckpt.values(saver).get("oplog") or []),
                    "checkpoint": result.checkpoint,
                    "record": writer.text()[:MAX_RECORD_CHARS],
                    "record_name": writer.name,
                    "record_started": writer.started.isoformat(),
                    "questions": max(1, int(body.questions or 0) + 1),
                    "usage": dict(result.usage),
                },
            })
        except Exception as exc:  # noqa: BLE001 —— 讀者是使用者,不能讓連線無聲斷掉
            emit("error", {"message": f"{type(exc).__name__}: {exc}"})
            emit("done", {"outcome": rec.INCOMPLETE,
                          "reason": f"外殼層錯誤: {type(exc).__name__}"})
        finally:
            events.put(_SENTINEL)

    def stream():
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        while True:
            item = events.get()
            if item is _SENTINEL:
                break
            kind, payload = item
            yield _sse(kind, payload)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})
