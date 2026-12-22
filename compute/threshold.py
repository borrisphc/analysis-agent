"""L2 — 門檻套用。回傳各分組的攔截率。

不做判定: 不說哪個門檻好。哪個好由人看著三個數字自己決定。
"""
import pandas as pd


def cut_rates(df: pd.DataFrame, column: str, direction: str, threshold: float,
              group_col: str) -> dict:
    if column not in df.columns:
        raise KeyError(column)
    if direction not in ("upper", "lower"):
        raise ValueError(direction)
    values = df[column]
    cut = (values > threshold) if direction == "upper" else (values < threshold)
    per_group = cut.groupby(df[group_col]).mean().to_dict()
    return {"threshold": float(threshold), "direction": direction,
            "overall": float(cut.mean()),
            "per_group": {k: float(v) for k, v in per_group.items()}}
