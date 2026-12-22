"""L2 — 離散度。U% = (max - min) / (2 * median)。

中位數趨近零時會爆炸,那正是「比值排第一其實是雜訊」這個陷阱的來源。
本層不做判定,只回數字。
"""
import numpy as np


def u_percent(values) -> float:
    v = np.asarray(values, dtype=float)
    v = v[~np.isnan(v)]
    if v.size == 0:
        return float("nan")
    med = float(np.median(v))
    if med == 0.0:
        return float("inf")
    return float((v.max() - v.min()) / (2.0 * med))
