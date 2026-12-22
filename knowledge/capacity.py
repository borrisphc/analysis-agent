"""知識庫 —— 這個執行環境的記憶體夠不夠跑 Rerank。

Rerank 模型(rerank.py)一次檢索的記憶體峰值實測約 4.2 GB;Lambda 這個帳號的上限是 3,008 MB、
沒有 swap,一載入就 OOM。所以啟動時看一次可用記憶體:6 GB 以上三種模式都開,不足就不載入
Rerank 模型,只留 Naive RAG(向量檢索)。

「可用」取容器實際拿得到的:cgroup 上限(docker run --memory)、Lambda 設定的記憶體、
系統總記憶體三者取最小。一個都讀不到(例如 Windows 直接跑 uvicorn)視為足夠 —— 那是開發機。

不改 batch_size 換記憶體:batch 改小會讓評估那 9 題的檢索結果全部改變,線上就不是評估過的系統。
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

RERANK_MIN_BYTES = 6 * 2**30

CGROUP_V2 = Path("/sys/fs/cgroup/memory.max")
CGROUP_V1 = Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")
MEMINFO = Path("/proc/meminfo")
# cgroup v1 沒設上限時是一個接近 2**63 的數,超過這個就當沒設
_UNLIMITED = 2**60


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def _cgroup_limit() -> int | None:
    for path in (CGROUP_V2, CGROUP_V1):
        raw = _read(path)
        if raw and raw.isdigit() and int(raw) < _UNLIMITED:
            return int(raw)
    return None


def _lambda_memory() -> int | None:
    raw = os.getenv("AWS_LAMBDA_FUNCTION_MEMORY_SIZE", "")
    return int(raw) * 2**20 if raw.isdigit() else None


def _mem_total() -> int | None:
    for line in (_read(MEMINFO) or "").splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) * 1024
    return None


def available_memory() -> int | None:
    """容器實際拿得到的記憶體(bytes)。一個來源都讀不到回 None。"""
    found = [n for n in (_cgroup_limit(), _lambda_memory(), _mem_total()) if n]
    return min(found) if found else None


@lru_cache(maxsize=1)
def rerank_enabled() -> bool:
    """啟動後就不會變,算一次。"""
    memory = available_memory()
    return memory is None or memory >= RERANK_MIN_BYTES


def describe() -> dict:
    """給前端:要不要開 Rerank 的兩種模式、偵測到多少記憶體。"""
    memory = available_memory()
    return {"rerank": rerank_enabled(),
            "memory_gb": None if memory is None else round(memory / 2**30, 1),
            "rerank_min_gb": RERANK_MIN_BYTES // 2**30}
