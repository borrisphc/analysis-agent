"""L4 — 供應商抽象。一個介面,兩種呼叫風格。

新增一家 = secrets.toml 多一個區塊,這裡不改。

這層寫死不給選的兩件事:
  * 串流一定開。非串流時逾時等於「總生成時間上限」,長分析必掛(坑 4);
    串流時它是「連續多久收不到資料」,是連線健康檢查。
  * SDK 自動重試一定關(坑 3)。重試只對網路層錯誤有意義,對「生成太久」毫無幫助,
    而且一次提問在供應商端變成多筆請求,重試燒掉的用量記不到帳。

歷史是中性格式,由各家自己翻成自己的線路格式 —— 換供應商不需修改編排邏輯。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from orchestrator.config import ANTHROPIC, OPENAI_COMPATIBLE, ProviderConfig, Runtime

# 停止原因(正規化後,兩家長得一樣)
STOP_TOOL_CALLS = "tool_calls"
STOP_END = "end"
STOP_LENGTH = "length"      # 被截斷 —— 不是完成(坑 5)
STOP_REFUSAL = "refusal"    # 安全分類器拒絕 —— 也不是完成
STOP_ERROR = "error"

OnText = Callable[[str], None]
OnThinking = Callable[[str], None]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict | None      # None = 參數 JSON 不合法(通常是被截斷)
    raw_arguments: str = ""

    @property
    def broken(self) -> bool:
        return self.arguments is None


@dataclass
class Turn:
    """一個模型回合,正規化後的樣子。"""
    text: str = ""
    thinking: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = STOP_END
    usage: dict = field(default_factory=dict)
    ok: bool = True             # False = 累到一半失敗,不得進入歷史
    error: str | None = None

    @property
    def has_broken_tool_call(self) -> bool:
        return any(c.broken for c in self.tool_calls)


# ── 中性歷史 ────────────────────────────────────────────────────────
# {"role": "user",      "content": str}
# {"role": "assistant", "text": str, "tool_calls": [ToolCall]}
# {"role": "tool",      "results": [{"id": str, "content": str}]}


def _parse_arguments(raw: str) -> dict | None:
    """一律用 json 解析,不做字串比對 —— 不同模型的跳脫方式不一樣。"""
    if raw is None:
        return None
    if isinstance(raw, dict):
        return raw
    text = raw.strip()
    if text == "":
        return {}
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


class Provider:
    """兩家共用的介面。"""

    def __init__(self, cfg: ProviderConfig, runtime: Runtime) -> None:
        self.cfg = cfg
        self.runtime = runtime

    def stream_turn(self, system: str, history: list[dict], tools: list[dict],
                    on_text: OnText | None = None,
                    on_thinking: OnThinking | None = None,
                    force_tool: str | None = None) -> Turn:
        """force_tool:這一輪一定要呼叫這個工具。

        結構化輸出的節點都用它 —— 不強制的話,小模型會用一段文字回答,
        拿不到可解析的結果,整個節點就白跑一輪。
        """
        raise NotImplementedError


# ── Anthropic 原生 ──────────────────────────────────────────────────

class AnthropicProvider(Provider):
    def __init__(self, cfg: ProviderConfig, runtime: Runtime) -> None:
        super().__init__(cfg, runtime)
        import anthropic
        self._sdk = anthropic
        self._client = anthropic.Anthropic(
            api_key=cfg.api_key,
            max_retries=runtime.max_retries,     # 0 —— 坑 3
            timeout=float(runtime.timeout_sec),  # 秒
        )

    @staticmethod
    def _wire_messages(history: list[dict]) -> list[dict]:
        out: list[dict] = []
        for item in history:
            role = item["role"]
            if role == "user":
                out.append({"role": "user", "content": item["content"]})
            elif role == "assistant":
                blocks: list[dict] = []
                if item.get("text"):
                    blocks.append({"type": "text", "text": item["text"]})
                for call in item.get("tool_calls", []):
                    blocks.append({"type": "tool_use", "id": call.id, "name": call.name,
                                   "input": call.arguments or {}})
                out.append({"role": "assistant", "content": blocks or [{"type": "text",
                                                                        "text": "(空)"}]})
            elif role == "tool":
                out.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": r["id"], "content": r["content"]}
                    for r in item["results"]]})
        return out

    @staticmethod
    def _wire_tools(tools: list[dict]) -> list[dict]:
        return [{"name": t["name"], "description": t["description"],
                 "input_schema": t["inputSchema"]} for t in tools]

    def stream_turn(self, system, history, tools, on_text=None, on_thinking=None,
                    force_tool=None) -> Turn:
        kwargs: dict[str, Any] = {
            "model": self.cfg.model,
            "max_tokens": self.runtime.max_tokens,
            "system": system,
            "messages": self._wire_messages(history),
            "tools": self._wire_tools(tools),
        }
        if force_tool:
            kwargs["tool_choice"] = {"type": "tool", "name": force_tool}
        if self.runtime.thinking == "adaptive":
            # 預設 display 是 omitted,畫面會出現一長段完全沒動靜的空白,看起來像當機。
            kwargs["thinking"] = {"type": "adaptive", "display": "summarized"}

        text_parts: list[str] = []
        think_parts: list[str] = []
        try:
            with self._client.messages.stream(**kwargs) as stream:
                for event in stream:
                    if event.type != "content_block_delta":
                        continue
                    delta = event.delta
                    if delta.type == "text_delta":
                        text_parts.append(delta.text)
                        if on_text:
                            on_text(delta.text)
                    elif delta.type == "thinking_delta":
                        think_parts.append(delta.thinking)
                        if on_thinking:
                            on_thinking(delta.thinking)
                final = stream.get_final_message()
        except Exception as exc:  # noqa: BLE001
            # 累到一半的訊息不得進入歷史 —— 半殘的工具呼叫會污染下一輪的上下文(坑 6)
            return Turn(ok=False, stop_reason=STOP_ERROR,
                        error=f"{type(exc).__name__}: {exc}")

        calls = [ToolCall(id=b.id, name=b.name, arguments=_parse_arguments(b.input),
                          raw_arguments=json.dumps(b.input, ensure_ascii=False))
                 for b in final.content if b.type == "tool_use"]
        stop = {"tool_use": STOP_TOOL_CALLS, "end_turn": STOP_END,
                "max_tokens": STOP_LENGTH, "refusal": STOP_REFUSAL,
                }.get(final.stop_reason, STOP_END)
        usage = final.usage.model_dump() if hasattr(final.usage, "model_dump") else {}
        return Turn(text="".join(text_parts), thinking="".join(think_parts),
                    tool_calls=calls, stop_reason=stop, usage=usage)


# ── OpenAI 相容端點(GPT / Grok / DeepSeek / 本地模型) ───────────────

class OpenAICompatibleProvider(Provider):
    def __init__(self, cfg: ProviderConfig, runtime: Runtime) -> None:
        super().__init__(cfg, runtime)
        import openai
        self._sdk = openai
        self._client = openai.OpenAI(
            api_key=cfg.api_key,
            base_url=cfg.base_url,
            max_retries=runtime.max_retries,     # 0 —— 坑 3
            timeout=float(runtime.timeout_sec),
        )

    @staticmethod
    def _wire_messages(system: str, history: list[dict]) -> list[dict]:
        out: list[dict] = [{"role": "system", "content": system}]
        for item in history:
            role = item["role"]
            if role == "user":
                out.append({"role": "user", "content": item["content"]})
            elif role == "assistant":
                # 空字串不是 None —— Ollama 的相容端點收到 null 會回
                # 「invalid message content type: <nil>」400
                msg: dict[str, Any] = {"role": "assistant",
                                       "content": item.get("text") or ""}
                if item.get("tool_calls"):
                    msg["tool_calls"] = [
                        {"id": c.id, "type": "function",
                         "function": {"name": c.name,
                                      "arguments": json.dumps(c.arguments or {},
                                                              ensure_ascii=False)}}
                        for c in item["tool_calls"]]
                out.append(msg)
            elif role == "tool":
                out.extend({"role": "tool", "tool_call_id": r["id"], "content": r["content"]}
                           for r in item["results"])
        return out

    @staticmethod
    def _wire_tools(tools: list[dict]) -> list[dict]:
        return [{"type": "function",
                 "function": {"name": t["name"], "description": t["description"],
                              "parameters": t["inputSchema"]}} for t in tools]

    def stream_turn(self, system, history, tools, on_text=None, on_thinking=None,
                    force_tool=None) -> Turn:
        text_parts: list[str] = []
        # 碎片必須累加不能覆蓋(坑 6)。tool_calls 的 index 是累加的鍵。
        acc: dict[int, dict[str, str]] = {}
        finish = None
        usage: dict = {}
        try:
            kwargs: dict[str, Any] = {
                "model": self.cfg.model,
                "messages": self._wire_messages(system, history),
                "tools": self._wire_tools(tools),
                "stream": True,
                "stream_options": {"include_usage": True},
            }
            if force_tool:
                kwargs["tool_choice"] = {"type": "function",
                                         "function": {"name": force_tool}}
            stream = self._client.chat.completions.create(**kwargs)
            for chunk in stream:
                if getattr(chunk, "usage", None):
                    usage = (chunk.usage.model_dump()
                             if hasattr(chunk.usage, "model_dump") else dict(chunk.usage))
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.finish_reason:
                    finish = choice.finish_reason
                delta = choice.delta
                if getattr(delta, "content", None):
                    text_parts.append(delta.content)
                    if on_text:
                        on_text(delta.content)
                for piece in (getattr(delta, "tool_calls", None) or []):
                    slot = acc.setdefault(piece.index, {"id": "", "name": "", "arguments": ""})
                    if piece.id:
                        slot["id"] = piece.id
                    fn = getattr(piece, "function", None)
                    if fn is not None:
                        if fn.name:
                            slot["name"] = fn.name
                        if fn.arguments:
                            slot["arguments"] += fn.arguments   # 累加,不是覆蓋
        except Exception as exc:  # noqa: BLE001
            return Turn(ok=False, stop_reason=STOP_ERROR,
                        error=f"{type(exc).__name__}: {exc}")

        calls = [ToolCall(id=slot["id"] or f"call_{i}", name=slot["name"],
                          arguments=_parse_arguments(slot["arguments"]),
                          raw_arguments=slot["arguments"])
                 for i, slot in sorted(acc.items())]
        stop = {"tool_calls": STOP_TOOL_CALLS, "stop": STOP_END,
                "length": STOP_LENGTH, "content_filter": STOP_REFUSAL,
                }.get(finish or "stop", STOP_END)
        return Turn(text="".join(text_parts), tool_calls=calls,
                    stop_reason=stop, usage=usage)


def build_provider(cfg: ProviderConfig, runtime: Runtime) -> Provider:
    if cfg.style == ANTHROPIC:
        return AnthropicProvider(cfg, runtime)
    if cfg.style == OPENAI_COMPATIBLE:
        return OpenAICompatibleProvider(cfg, runtime)
    raise ValueError(f"不認得的 style: {cfg.style}")


def list_models(style: str, api_key: str, base_url: str | None = None,
                timeout_sec: int = 20) -> tuple[list[str], str]:
    """向供應商問有哪些模型可用。回 (模型清單, 提示)。

    拿不到就回 ([], 一句人看得懂的話) —— 不拋例外,契約與工具層一致。
    各家 /v1/models 的實作不一致,前端必須留「自己打字」的退路。
    金鑰只用在這一次呼叫,不留下來。
    """
    style = (style or "").strip()
    try:
        if style == ANTHROPIC:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key, max_retries=0,
                                         timeout=float(timeout_sec))
        elif style == OPENAI_COMPATIBLE:
            import openai
            client = openai.OpenAI(api_key=api_key, base_url=base_url or None,
                                   max_retries=0, timeout=float(timeout_sec))
        else:
            return [], f"不認得的 style: {style!r}"
        names = sorted({str(m.id) for m in client.models.list()
                        if getattr(m, "id", None)})
    except Exception as exc:  # noqa: BLE001 —— 讀者是使用者,不能拋
        return [], models_hint(exc)
    if not names:
        return [], "這個端點沒有回傳模型清單。請直接輸入模型名稱。"
    return names, ""


# 兩家 SDK 的例外類別同名,看名字就分得出來,不必各自 import
_KEY_ERRORS = ("AuthenticationError", "PermissionDeniedError")
_NETWORK_ERRORS = ("APIConnectionError", "APITimeoutError")


def models_hint(exc: Exception) -> str:
    """查詢模型失敗時給 User 的提示。金鑰錯了不能叫人去輸入模型名稱 —— 那只會在提問時再錯一次。"""
    name = type(exc).__name__
    if name in _KEY_ERRORS:
        return "金鑰無效或沒有權限,請確認金鑰。"
    if name in _NETWORK_ERRORS:
        return "連不到供應商,請檢查網路與端點網址。"
    return f"列不出模型({name}: {exc})。請直接輸入模型名稱。"
