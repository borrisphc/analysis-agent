"""分析報告頁的資料 —— 給人看的那一條出口。

**這條路跟 /api/doc、/api/schema 完全分開,不共用任何一層。**
那兩個是模型讀的;這裡帶著答案。同一份 L1,兩個出口,中間不能有誰
順手把答案帶過去 —— 這條線畫不清楚,整個驗收就是假的。

內容是離線預算好的(scripts/build_reports.py),執行期不重造資料、
不跑標準解、不重試。所有把關都在 tests/test_reports.py 與
scripts/verify_seeds.py 做完了。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException

from domain.seeds import DEFAULT_SEED, SEEDS, is_allowed

router = APIRouter()

PREBUILT = Path(__file__).resolve().parents[3] / "analysis" / "prebuilt"


@lru_cache(maxsize=len(SEEDS))
def _load(seed: int) -> dict:
    path = PREBUILT / f"report_{seed:03d}.json"
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/seeds")
def seeds() -> dict:
    """白名單。只給編號 —— 答案在各自的報告裡,不在這裡。"""
    return {"seeds": list(SEEDS), "default": DEFAULT_SEED}


@router.get("/report/{seed}")
def report(seed: int) -> dict:
    if not is_allowed(seed):
        raise HTTPException(status_code=404,
                            detail=f"沒有這一組模擬資料: {seed}")
    return _load(seed)
