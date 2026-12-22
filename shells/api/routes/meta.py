"""健康檢查、前端要用的常數、使用說明的內容。

使用說明頁的工具介紹與分析紀律一律向 L1 取,不寫死在前端 ——
換領域套件時說明頁自動跟著換,理由跟 mcp_server.py 開頭那句一樣。
"""
from __future__ import annotations

from fastapi import APIRouter

from domain.schema import COLUMNS, FAMILIES, LINE_COL, ORDER_COL, family_columns
from domain.seeds import DEFAULT_SEED
from domain.synth import BAD, GOOD_A, GOOD_B
from knowledge import capacity
from shells.api.deps import STYLES_FOR_UI, dataset
from tools.interface import MAX_ROWS_LISTED, OPS

router = APIRouter()


@router.get("/health")
def health() -> dict:
    """容器的就緒檢查。刻意不碰資料 —— 這裡只回答「服務起來了沒」。

    順便回這個執行環境開不開 Rerank(knowledge/capacity.py),前端照它決定哪些模式能即時分析。
    """
    return {"status": "ok", **capacity.describe()}


@router.get("/schema")
def schema(seed: int = DEFAULT_SEED) -> dict:
    """前端建下拉選單用。欄位名不寫死在前端,L1 改了這裡就跟著改。

    這裡的內容換了資料組要一字不變(模型讀得到,變了就可能洩題,tests 守著)。
    所以 focus_lines 是預設那組(種子 1)的;每組自己的問題產線、對照產線、退貨率
    在報告資料裡(/api/report/{seed} 的 charts.target / controls / return_rates),畫面從那裡拿。
    """
    data = dataset(seed).data
    lines = sorted(str(m) for m in data[LINE_COL].unique())
    return {
        "columns": list(COLUMNS),
        "families": list(FAMILIES),
        "family_columns": {f: family_columns(f) for f in FAMILIES},
        "lines": lines,
        "focus_lines": [BAD, GOOD_A, GOOD_B],
        "line_col": LINE_COL,
        "order_col": ORDER_COL,
        "operators": list(OPS),
        "styles": STYLES_FOR_UI,
        "limits": {
            "time_profile_max_lines": 5,
            "compare_groups_max_top_n": 120,
            "max_rows_listed": MAX_ROWS_LISTED,
        },
    }


@router.get("/doc")
def doc() -> dict:
    """使用說明頁的動態內容:實際餵給模型的系統指令,與六個工具的說明書。"""
    from domain.prompts import SYSTEM_INSTRUCTION, TOOL_SPECS
    return {
        "system_instruction": SYSTEM_INSTRUCTION,
        "tools": [{"name": t["name"], "description": t["description"],
                   "input_schema": t["inputSchema"]} for t in TOOL_SPECS],
    }
