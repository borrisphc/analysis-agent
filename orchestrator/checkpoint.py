"""L4 — checkpoint 的匯出與匯入。圖用標準的 MemorySaver,只把存放位置移到瀏覽器。

無狀態環境(例如 Lambda)兩次請求可能落在不同行程,行程記憶體活不過一次請求。
所以每次請求結束把 MemorySaver 裡最新的那份 checkpoint 匯出成字串交給瀏覽器;
下一次請求開一個全新的 MemorySaver,把字串放回去,圖就從停下來的那個節點接著跑。

只用官方 API(get_tuple / put / put_writes),格式由 LangGraph 自己的序列化器決定。

字串是瀏覽器送上來的,當外部輸入看待:序列化器只認內建的安全型別加上 ToolCall,
其他型別一律擋下;壞掉、太長、還原失敗,都當成新對話,不丟例外。
"""
from __future__ import annotations

import base64
import json
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

# 一個 saver 只裝一段對話,thread_id 用固定值就好
CONFIG = {"configurable": {"thread_id": "conversation", "checkpoint_ns": ""}}
# 分析對話含完整工具回傳。sessionStorage 那邊上限 200 萬字元,這裡跟著
MAX_CHARS = 2_000_000
# 允許還原的自訂型別。history 裡 assistant 的 tool_calls 是 ToolCall 物件
ALLOWED = [("orchestrator.providers", "ToolCall")]


def new_saver() -> MemorySaver:
    return MemorySaver(serde=JsonPlusSerializer(allowed_msgpack_modules=ALLOWED))


def export(saver: MemorySaver) -> str:
    """最新的 checkpoint(含停在 interrupt 時的 pending writes)→ 字串。沒有就回空字串。"""
    tup = saver.get_tuple(CONFIG)
    if tup is None:
        return ""
    serde = saver.serde
    return json.dumps({
        "checkpoint": _enc(serde, tup.checkpoint),
        "metadata": _enc(serde, tup.metadata),
        "writes": [[task_id, channel, _enc(serde, value)]
                   for task_id, channel, value in tup.pending_writes or []],
    }, ensure_ascii=False)


def restore(blob: str | None) -> MemorySaver:
    """字串 → 裝好那份 checkpoint 的新 MemorySaver。任何問題都回空的(當成新對話)。"""
    saver = new_saver()
    if not blob or not isinstance(blob, str) or len(blob) > MAX_CHARS:
        return saver
    try:
        raw = json.loads(blob)
        serde = saver.serde
        checkpoint = _dec(serde, raw["checkpoint"])
        cfg = saver.put(CONFIG, checkpoint, _dec(serde, raw["metadata"]),
                        checkpoint["channel_versions"])
        by_task: dict[str, list] = {}
        for task_id, channel, value in raw.get("writes") or []:
            by_task.setdefault(str(task_id), []).append((str(channel), _dec(serde, value)))
        for task_id, writes in by_task.items():
            saver.put_writes(cfg, writes, task_id)
    except Exception:  # noqa: BLE001 —— 外部輸入,壞在哪裡都一樣處理
        return new_saver()
    return saver


def values(saver: MemorySaver) -> dict[str, Any]:
    """checkpoint 裡的 State 欄位。外殼要在建 Runner 之前先拿到 oplog。"""
    tup = saver.get_tuple(CONFIG)
    return dict(tup.checkpoint.get("channel_values") or {}) if tup else {}


def _enc(serde, obj) -> dict:
    kind, data = serde.dumps_typed(obj)
    return {"t": kind, "b": base64.b64encode(data).decode("ascii")}


def _dec(serde, item: dict):
    return serde.loads_typed((item["t"], base64.b64decode(item["b"])))
