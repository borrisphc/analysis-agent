"""L1 — 上線用的種子白名單。

「產生新的模擬資料」只從這裡挑。所以執行期不需要守門、不需要重試 ——
每一組都在 scripts/verify_seeds.py 裡通過過 12 條驗收:

    答案正確 / 站名次 2–10 / 三案並列 / 代價倍數 > 10 / 對照零誤判 /
    安全邊界不是零 / 趨勢分得開 / 上升段數 6–8 /
    出廠良率無鑑別力 / 退貨率對比顯著 / 同站相關 > 0.9 / 產線與退貨率

每組資料有自己的問題產線、兩條對照產線、退貨率(2%~8%)。種子 1 是固定的標準題
(L008、L004/L006、4%,答案 sensor_B5),其餘 19 組是改成「每組抽產線與退貨率」之後
重掃 2–300 挑出來的:通過率 52%,擋下來的主要是「同站相關」(廠內不良的突波打到
某一項,那一站的相關係數就掉下來)、「出廠良率無鑑別力」與「上升段數」。
20 組裡問題產線有 13 種、退貨率有 11 種。

**20 組的答案各不相同**。換一組看到同一個答案的話,
按鈕就白按了。

要重挑或擴充:
    python scripts/verify_seeds.py --scan 1 300
要驗現在這份:
    python scripts/verify_seeds.py
"""

SEEDS = [1, 2, 4, 5, 6, 7, 8, 9, 10, 14, 15, 17, 18, 19, 20, 21, 24, 26, 28, 34]

DEFAULT_SEED = SEEDS[0]

# 固定不抽的資料組:(問題產線, 對照產線 1, 對照產線 2, 問題產線退貨率)。
# 種子 1 是 demo 的第一組、也是「標準題」—— 打開網頁看到的就是它,
# 答案 sensor_B5、門檻 48.2。其他種子的產線與退貨率由種子另外抽(見 synth.py)。
FIXED_LINES = {1: ("L008", "L004", "L006", 0.04)}


def is_allowed(seed: int | None) -> bool:
    return seed in SEEDS


def coerce(seed) -> int:
    """使用者送上來的種子不能照單全收 —— 不認得就給預設的那一組。"""
    try:
        value = int(seed)
    except (TypeError, ValueError):
        return DEFAULT_SEED
    return value if value in SEEDS else DEFAULT_SEED


def next_seed(current: int | None, rng=None) -> int:
    """挑下一組,排除目前這組 —— 按了按鈕卻沒換,跟壞掉沒兩樣。"""
    import random

    pool = [s for s in SEEDS if s != current] or list(SEEDS)
    return (rng or random).choice(pool)
