"""L5 HTTP 外殼 —— 跨路由共用的東西。

三件事:
  1. 每個種子的資料只造一次。造好的 Dataset 是唯讀的,同種子的請求共用。
     種子加固定規則決定一切,所以它可重算,不是狀態 —— 隨請求往返的
     只有那個整數。
  2. 每次請求照 oplog 重建一個 Analysis。伺服器不記得上一次發生什麼。
  3. 金鑰從 header 收,組成一次性的設定,**不進任何存放區、不進紀錄、不進日誌**。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends, Header, HTTPException

from orchestrator.config import (ANTHROPIC, OPENAI_COMPATIBLE, Config, ConfigError,
                                 ProviderConfig, Runtime, config_from_values)
from domain.seeds import DEFAULT_SEED, coerce
# 兩個 Config:orchestrator 的是供應商設定,domain 的是資料形狀。
# 不改名的話後面這個會把前面那個蓋掉,而且只有跑到對話那一步才會炸。
from domain.synth import Config as SynthConfig
from tools.interface import Analysis, Dataset, prepare_data

RUNTIME_PROVIDER = "runtime"

# 進 image 的範例紀錄。唯讀,與 records/(本機執行的產出)分開放。
DEMO_RECORDS_DIR = Path(__file__).resolve().parents[2] / "demo_records"


@lru_cache(maxsize=2)
def dataset(seed: int = DEFAULT_SEED) -> Dataset:
    """共用的那一份。第一次呼叫時造,之後同一個行程都拿到同一個物件。

    種子決定是哪一個世界。快取兩份 —— 換一組資料之後,前一組還可能
    有請求在路上。一份 32.7 MB,兩份對 1024 MB 來說綽綽有餘。
    """
    return prepare_data(SynthConfig(seed=coerce(seed)))


@lru_cache(maxsize=1)
def runtime() -> Runtime:
    """執行參數。records_dir 指向不存在的地方也無妨 —— HTTP 外殼不落地。"""
    return Runtime()


def analysis_for(oplog: list[dict], seed: int = DEFAULT_SEED) -> Analysis:
    """照操作紀錄重建一個 Analysis。

    root 是共用的那份物件(不複製);識別碼靠重跑那幾個操作重建 ——
    資料由固定 seed 產生,同樣的呼叫、同樣的順序,編號就一樣。

    重跑時忽略錯誤:oplog 是使用者送上來的,裡面有壞掉的一步不該讓
    整個請求掛掉。壞掉那一步產不出識別碼,後面用到它的操作自然會回
    「找不到識別碼」,那是工具層本來就會給的可讀訊息。
    """
    api = Analysis(dataset=dataset(coerce(seed)))
    for step in oplog or []:
        tool = getattr(api, str(step.get("tool", "")), None)
        if tool is None:
            continue
        args = {k: v for k, v in step.items() if k != "tool"}
        try:
            tool(**args)
        except TypeError:
            continue          # 參數對不上就跳過,不要讓整個請求死掉
    return api


def provider_from_headers(
    x_provider_style: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
    x_model: Annotated[str | None, Header()] = None,
    x_base_url: Annotated[str | None, Header()] = None,
) -> ProviderConfig:
    """自帶金鑰。只活在這次請求裡。"""
    if not x_api_key:
        raise HTTPException(status_code=401,
                            detail="沒有提供 API 金鑰。在設定面板填好之後再送出。")
    try:
        return config_from_values(style=x_provider_style or "", api_key=x_api_key,
                                  model=x_model or "", base_url=x_base_url,
                                  name=RUNTIME_PROVIDER)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


ProviderDep = Annotated[ProviderConfig, Depends(provider_from_headers)]


def runtime_config(provider: ProviderConfig) -> Config:
    """把一次性的供應商設定包成 build_runner 認得的 Config。不讀檔。"""
    return Config(default=RUNTIME_PROVIDER, providers={RUNTIME_PROVIDER: provider},
                  runtime=runtime(), source=Path("(執行期設定,未落地)"))


STYLES_FOR_UI = [
    {"value": ANTHROPIC, "label": "Anthropic 原生", "needs_base_url": False},
    {"value": OPENAI_COMPATIBLE, "label": "OpenAI 相容端點", "needs_base_url": True},
]
