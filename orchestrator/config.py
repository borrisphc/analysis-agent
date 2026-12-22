"""L4 — 讀 secrets.toml。

缺什麼就說缺什麼,不丟 traceback。
新增一家供應商 = toml 多一個 [providers.X] 區塊,這裡與其他程式碼都不用改。
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "secrets.toml"

ANTHROPIC = "anthropic"
OPENAI_COMPATIBLE = "openai_compatible"
STYLES = (ANTHROPIC, OPENAI_COMPATIBLE)


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    style: str
    api_key: str
    model: str
    base_url: str | None = None

    @property
    def ready(self) -> bool:
        return bool(self.api_key.strip()) and bool(self.model.strip())

    def missing(self) -> list[str]:
        gaps = []
        if not self.api_key.strip():
            gaps.append("api_key")
        if not self.model.strip():
            gaps.append("model")
        if self.style == OPENAI_COMPATIBLE and not (self.base_url or "").strip():
            gaps.append("base_url")
        return gaps


@dataclass(frozen=True)
class Runtime:
    stream: bool = True
    max_retries: int = 0
    timeout_sec: int = 120
    max_tool_turns: int = 40
    max_nudges: int = 2
    max_tokens: int = 32000
    thinking: str = "adaptive"   # "adaptive" | "off"。adaptive 會摘要顯示思考,畫面才不會空白
    # 結構化輸出的節點要不要強制模型呼叫回報工具。
    # 預設開 —— 不強制的話,小模型會用一段文字回答,那一輪就白跑。
    # 有些自架端點(實測 Ollama 0.34)吃得下 tool_choice 但會漏填欄位,那就關掉靠重試。
    force_tool_choice: bool = True
    # crag 節點要不要呼叫 LLM。關掉時照樣經過 crag(流程圖的路徑不變),
    # 走「CRAG 出錯時」那條退回:撈到的全文都交給 analyst、分流 method。給評估比較有沒有 CRAG 用。
    crag: bool = True
    records_dir: Path = ROOT / "records"


@dataclass(frozen=True)
class Config:
    default: str
    providers: dict[str, ProviderConfig]
    runtime: Runtime
    source: Path

    def ready_providers(self) -> list[str]:
        """有填 key 也有填 model 的。沒填的不會出現在畫面上。"""
        return [n for n, p in self.providers.items() if p.ready]

    def pick(self, name: str | None = None) -> ProviderConfig:
        chosen = name or self.default
        if chosen not in self.providers:
            raise ConfigError(f"secrets.toml 裡沒有 [providers.{chosen}]",
                              f"現有的: {', '.join(self.providers) or '(一個都沒有)'}")
        provider = self.providers[chosen]
        if not provider.ready:
            raise ConfigError(f"[providers.{chosen}] 還缺 {', '.join(provider.missing())}",
                              f"去 {self.source} 補上")
        return provider

    def problems(self) -> list[str]:
        """人看得懂的「還缺什麼」清單。空的代表可以跑。"""
        if not self.providers:
            return [f"{self.source} 裡一個 [providers.X] 區塊都沒有"]
        if self.ready_providers():
            return []
        lines = [f"沒有任何一家可以用。去 {self.source} 補上以下任一家:"]
        lines += [f"  [providers.{n}] 缺 {', '.join(p.missing())}"
                  for n, p in self.providers.items()]
        return lines


class ConfigError(Exception):
    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message if not hint else f"{message}\n{hint}")
        self.message = message
        self.hint = hint


def load_config(path: Path | str | None = None) -> Config:
    path = Path(path) if path else DEFAULT_PATH
    if not path.exists():
        raise ConfigError(f"找不到 {path}",
                          "從 secrets.toml.example 複製一份,或看 README 的『跑』那一節")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} 格式壞了: {exc}",
                          "常見原因: 值忘了加引號,或區塊標題打錯") from None

    providers: dict[str, ProviderConfig] = {}
    for name, block in (raw.get("providers") or {}).items():
        style = str(block.get("style", "")).strip()
        if style not in STYLES:
            raise ConfigError(f"[providers.{name}] 的 style 是 {style!r}",
                              f"只能是 {' 或 '.join(STYLES)}")
        providers[name] = ProviderConfig(
            name=name, style=style,
            api_key=str(block.get("api_key", "")),
            model=str(block.get("model", "")),
            base_url=(str(block["base_url"]) if block.get("base_url") else None),
        )

    rt = raw.get("runtime") or {}
    defaults = Runtime()
    runtime = Runtime(
        stream=bool(rt.get("stream", defaults.stream)),
        max_retries=int(rt.get("max_retries", defaults.max_retries)),
        timeout_sec=int(rt.get("timeout_sec", defaults.timeout_sec)),
        max_tool_turns=int(rt.get("max_tool_turns", defaults.max_tool_turns)),
        max_nudges=int(rt.get("max_nudges", defaults.max_nudges)),
        max_tokens=int(rt.get("max_tokens", defaults.max_tokens)),
        thinking=str(rt.get("thinking", defaults.thinking)).strip(),
        records_dir=Path(rt["records_dir"]) if rt.get("records_dir") else defaults.records_dir,
    )
    return Config(default=str(raw.get("default", "")).strip(),
                  providers=providers, runtime=runtime, source=path)


def config_from_values(style: str, api_key: str, model: str,
                       base_url: str | None = None,
                       name: str = "runtime") -> ProviderConfig:
    """由執行期傳入的值組出 ProviderConfig —— 給 HTTP 外殼的自帶金鑰用。

    不讀檔、不落地。驗證規則與 ProviderConfig.missing() 一致,
    缺什麼就說缺什麼,跟 load_config 一樣不丟 traceback。
    """
    style = str(style or "").strip()
    if style not in STYLES:
        raise ConfigError(f"style 是 {style!r}",
                          f"只能是 {' 或 '.join(STYLES)}")
    url = str(base_url).strip() if base_url else ""
    cfg = ProviderConfig(name=name, style=style,
                         api_key=str(api_key or ""), model=str(model or ""),
                         base_url=url or None)
    gaps = cfg.missing()
    if gaps:
        raise ConfigError(f"還缺 {', '.join(gaps)}", "在設定面板補上再送出")
    return cfg
