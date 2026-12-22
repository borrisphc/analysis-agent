"""知識庫 —— 列出、讀取、檢索測試。唯讀。

不提供入庫與移除:線上版的語料封裝在 Image 裡,執行中新增或刪除只會落在當下那台
執行個體、下一次請求就不見。
語料由 scripts/seed_knowledge.py 建立。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from knowledge.index import MIN_SCORE, RERANK_MIN, TOP_K, Index
from knowledge.rerank import default_reranker
from knowledge.store import Store

router = APIRouter(prefix="/knowledge")


class Query(BaseModel):
    query: str
    k: int = Field(default=TOP_K, ge=1, le=10)


@router.get("")
def list_entries() -> dict:
    store = Store()
    return {"entries": [e.__dict__ for e in store.entries()]}


@router.get("/{entry_id}")
def read_entry(entry_id: str) -> dict:
    try:
        return {"id": entry_id, "text": Store().text(entry_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.post("/search")
def search(body: Query) -> dict:
    """檢索測試:輸入一句話,看 retriever 會撈到什麼。

    記憶體不足 6 GB 的環境沒有 Rerank 模型,只排向量相似度;rerank 欄位告訴畫面是哪一種。
    """
    try:
        reranker = default_reranker()
        index = Index(store=Store(), reranker=reranker)
        result = index.search_detail(body.query, body.k)
        result.pop("extra", None)
        # 門檻跟著結果一起回,畫面照它寫「> 門檻」,不在前端寫死
        return {**result, "rerank": reranker is not None,
                "thresholds": {"score": MIN_SCORE, "rerank": RERANK_MIN}}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
