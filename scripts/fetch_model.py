"""把知識庫用的兩個模型抓到 knowledge/models/。

    向量模型(Bi-Encoder):paraphrase-multilingual-MiniLM-L12-v2,約 240 MB
    Rerank 模型(Cross-Encoder):jina-reranker-v2-base-multilingual 的 int8 量化版,約 270 MB

容器建置時跑一次,之後執行期只讀本地檔(local_files_only),
所以上線後不連外也能檢索。本機第一次要用知識庫時也跑這一支。已經有的就跳過。
"""
from __future__ import annotations

import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from knowledge.embed import CACHE_DIR, MODEL_NAME          # noqa: E402
from knowledge.rerank import MODEL_DIR, MODEL_NAME as RERANK_NAME   # noqa: E402

# Rerank 模型直接照檔名抓。量化版在 repo 裡叫 model_quantized.onnx,存成 fastembed 認得的 model.onnx
RERANK_FILES = {
    "onnx/model_quantized.onnx": "onnx/model.onnx",
    "tokenizer.json": "tokenizer.json",
    "config.json": "config.json",
    "special_tokens_map.json": "special_tokens_map.json",
    "tokenizer_config.json": "tokenizer_config.json",
}


def fetch_embedder() -> None:
    from fastembed import TextEmbedding

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"下載 {MODEL_NAME} → {CACHE_DIR}")
    model = TextEmbedding(model_name=MODEL_NAME, cache_dir=str(CACHE_DIR))
    dims = len(next(iter(model.embed(["測試一句話"]))))
    print(f"好了。向量維度 {dims}")


def fetch_reranker() -> None:
    base = f"https://huggingface.co/{RERANK_NAME}/resolve/main/"
    for remote, local in RERANK_FILES.items():
        target = MODEL_DIR / local
        if target.is_file() and target.stat().st_size > 0:
            print(f"已經有了,跳過:{local}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(target.suffix + ".part")
        print(f"下載 {RERANK_NAME}/{remote} → {target}")
        with urllib.request.urlopen(base + remote, timeout=60) as response, open(partial, "wb") as out:
            shutil.copyfileobj(response, out, length=1 << 20)
        partial.replace(target)     # 下載完整才換上,中斷不留半截的檔
    print("Rerank 模型好了。")


def main() -> int:
    fetch_embedder()
    fetch_reranker()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
