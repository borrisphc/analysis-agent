"""知識庫 — 向量。

用本機的 ONNX MiniLM(fastembed):不用金鑰、不連外、CPU 就跑得動,
整包跟著 image 走。專案的賣點是可攜,檢索不該變成「還要再架一個服務」。

模型檔在容器建置時抓進固定目錄,執行期只讀本地檔。沒有那份檔案就明講,
不要在使用者按下搜尋的時候才默默去下載。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

import numpy as np

MODEL_NAME = os.getenv("KNOWLEDGE_MODEL",
                       "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
CACHE_DIR = Path(os.getenv("KNOWLEDGE_MODEL_DIR",
                           str(Path(__file__).resolve().parent / "models")))


class Embedder(Protocol):
    """換模型、或測試時換成假的,只要有這個方法。"""

    def encode(self, texts: list[str]) -> np.ndarray: ...


class FastEmbed:
    def __init__(self, model_name: str = MODEL_NAME,
                 cache_dir: Path = CACHE_DIR, offline: bool = True) -> None:
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:      # noqa: BLE001 —— 讀者是使用者
            raise RuntimeError(
                "知識庫需要 fastembed。裝法:python -m pip install -r requirements.txt"
            ) from exc
        try:
            self._model = TextEmbedding(model_name=model_name,
                                        cache_dir=str(cache_dir),
                                        local_files_only=offline)
        except Exception as exc:        # noqa: BLE001
            raise RuntimeError(
                f"載不到向量模型 {model_name}(找的是 {cache_dir})。"
                "容器是在建置時抓好的;本機第一次用就先跑 "
                "python -m scripts.fetch_model 下載") from exc

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype="float32")
        vectors = np.array(list(self._model.embed(texts)), dtype="float32")
        return normalize(vectors)


def normalize(vectors: np.ndarray) -> np.ndarray:
    """先正規化,之後相似度就是內積 —— 查詢時少算一次除法。"""
    if vectors.size == 0:
        return vectors
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


_DEFAULT: Embedder | None = None


def default_embedder() -> Embedder:
    """整個行程共用一份。載模型要秒級,不能每次搜尋都載一次。"""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = FastEmbed()
    return _DEFAULT
