"""L2 — 兩組比較。依 |(壞組中位數 - 好組中位數) / 好組中位數| 降冪。

不做判定: 不標記「已排除」,離散度只是隨附的欄位,要不要排由上層決定。
"""
import numpy as np
import pandas as pd

from compute.dispersion import u_percent


def compare_groups(good: pd.DataFrame, bad: pd.DataFrame, columns: list[str]) -> list[dict]:
    rows = []
    for col in columns:
        if col not in good.columns or col not in bad.columns:
            rows.append({"column": col, "available": False})
            continue
        g, b = good[col], bad[col]
        mg, mb = float(g.median()), float(b.median())
        ratio = float("inf") if mg == 0.0 else abs((mb - mg) / mg)
        rows.append({
            "column": col, "available": True,
            "median_good": mg, "median_bad": mb,
            "ratio": ratio,
            "direction": int(np.sign(mb - mg)),
            "u_good": u_percent(g), "u_bad": u_percent(b),
        })
    rows.sort(key=lambda r: (-r.get("ratio", -np.inf) if r.get("available") else np.inf))
    return rows
