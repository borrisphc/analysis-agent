"""知識庫 — Cross-Encoder Rerank。

Bi-Encoder(embed.py)把問題與文件各自轉成向量再比距離,兩者在模型裡不互相參照,
「用詞相近、任務不同」的文件分數會跟對的文件重疊。Cross-Encoder 把問題與文件
一起送進模型,逐字互相參照後直接輸出相關分數,拿來重排向量檢索出來的候選。

模型:jina-reranker-v2-base-multilingual 的 int8 量化版(支援中文、一次讀約 1K token,
更長的文件由 fastembed 切段比對)。跟向量模型一樣在建置時抓進 knowledge/models/,
執行期只讀本地檔;載不到就回 None,檢索退回只用 Bi-Encoder,不讓分析掛掉。
授權 CC-BY-NC 4.0(不可商用);商用改用 BAAI/bge-reranker-base(MIT)。
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Protocol

from knowledge.capacity import rerank_enabled
from knowledge.embed import CACHE_DIR

MODEL_NAME = "jinaai/jina-reranker-v2-base-multilingual"
MODEL_DIR = Path(os.getenv("KNOWLEDGE_RERANK_DIR",
                           str(CACHE_DIR / "jina-reranker-v2-base-multilingual")))


class Reranker(Protocol):
    """換模型、或測試時換成假的,只要有這個方法。"""

    def score(self, query: str, texts: list[str]) -> list[float]: ...


class JinaReranker:
    def __init__(self, model_dir: Path = MODEL_DIR) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        if not (model_dir / "onnx" / "model.onnx").is_file():
            raise RuntimeError(f"找不到 Rerank 模型({model_dir})。先跑 python -m scripts.fetch_model")
        self._model = TextCrossEncoder(MODEL_NAME, specific_model_path=str(model_dir))

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        return [float(s) for s in self._model.rerank(query, texts)]


_DEFAULT: Reranker | None = None
_TRIED = False
# 服務啟動時背景暖機正在載入,同時進來的檢索要等它載完,不能先拿到 None(會悄悄變成沒有 Rerank)
_LOCK = threading.Lock()


def default_reranker() -> Reranker | None:
    """整個行程共用一份。載不到模型回 None,只試一次 —— 不要每次搜尋都重試。

    記憶體不足 6 GB(capacity.py)也回 None,而且不載入模型 —— 載入本身就會 OOM。
    """
    global _DEFAULT, _TRIED
    with _LOCK:
        if not _TRIED:
            if rerank_enabled():
                try:
                    _DEFAULT = JinaReranker()
                except Exception:   # noqa: BLE001 —— 沒有 Rerank 模型也要能檢索
                    _DEFAULT = None
            _TRIED = True
        return _DEFAULT
