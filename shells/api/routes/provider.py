"""向供應商問有哪些模型可用。金鑰只用這一次,用完就丟。

沒有工作階段端點 —— 伺服器不保管狀態,也就沒有工作階段可以建立或銷毀。
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from orchestrator.providers import list_models

router = APIRouter()


class ModelsRequest(BaseModel):
    style: str = Field(description="anthropic 或 openai_compatible")
    api_key: str
    base_url: str | None = None


@router.post("/models")
def models(body: ModelsRequest) -> dict:
    """列出這把金鑰能用的模型。

    各家 /v1/models 的實作不一致,列不出來時回空清單加一句提示,
    前端要改成讓使用者自己輸入模型名稱 —— 不是錯誤,是退路。
    """
    names, hint = list_models(style=body.style, api_key=body.api_key,
                              base_url=body.base_url)
    return {"models": names, "hint": hint}
