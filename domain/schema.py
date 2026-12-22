"""L1 — 欄位命名。站點由命名直接編碼,LLM 看字串前綴就判得出同站。

一條產線 20 個站點,每個站點量 6 項 Sensor 量測參數,共 120 項。
六項同質 —— 沒有特殊通道。有特殊通道的話讀者一定會問「為什麼有一個不一樣」,
而答案跟這個領域的故事無關。
"""

FAMILIES = list("ABCDEFGHIJKLMNOPQRST")   # 20 個站點
MEMBERS_PER_FAMILY = 6                     # 每站 6 項參數

LINE_COL = "line"
ORDER_COL = "part_idx"


def family_columns(family: str) -> list[str]:
    """一個站點的六項參數: sensor_A1 … sensor_A6"""
    return [f"sensor_{family}{i}" for i in range(1, MEMBERS_PER_FAMILY + 1)]


COLUMNS = [c for f in FAMILIES for c in family_columns(f)]   # 120 欄


def family_of(column: str) -> str | None:
    """從欄位名取站點。sensor_K3 -> 'K'。非量測欄位回 None。"""
    if not column.startswith("sensor_"):
        return None
    return column[len("sensor_"):][:1]
