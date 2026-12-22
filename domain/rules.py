"""L1 — 現行 8 條出廠檢驗規則。用 120 項裡的 5 項,6 sigma,卡得鬆。

三種狀態: PASS / FAIL / UNDETERMINED。
坑 2: UNDETERMINED 必須獨立,不能折進 PASS 或 FAIL;
      任何規則未生效都要在回傳中明確標記。
"""
import numpy as np
import pandas as pd

SIGMA_K = 6.0

RULE_COLUMNS = ["sensor_A1", "sensor_C1", "sensor_F1", "sensor_M1", "sensor_R1"]

# 8 條規則: 前三欄雙邊,後兩欄單邊
RULES = [
    ("R1", "sensor_A1", "upper"), ("R2", "sensor_A1", "lower"),
    ("R3", "sensor_C1", "upper"), ("R4", "sensor_C1", "lower"),
    ("R5", "sensor_F1", "upper"), ("R6", "sensor_F1", "lower"),
    ("R7", "sensor_M1", "upper"),
    ("R8", "sensor_R1", "upper"),
]

PASS, FAIL, UNDETERMINED = "pass", "fail", "undetermined"


def compute_limits(reference: pd.DataFrame) -> dict[str, tuple[float, float]]:
    """從基準期資料算 ±6 sigma 現行卡控標準。"""
    limits = {}
    for col in RULE_COLUMNS:
        if col not in reference.columns:
            continue
        mu, sd = float(reference[col].mean()), float(reference[col].std())
        # 資料是 float32,不鑄成 Python float 的話現行卡控標準會是 np.float32,
        # 一路帶到工具回傳,JSON 序列化就當場失敗 —— 而且只有外殼會踩到。
        limits[col] = (mu - SIGMA_K * sd, mu + SIGMA_K * sd)
    return limits


def apply_rules(df: pd.DataFrame, limits: dict[str, tuple[float, float]]) -> dict:
    """回傳每列狀態,以及每條規則有沒有真的生效。"""
    state = np.full(len(df), PASS, dtype=object)
    undetermined = np.zeros(len(df), dtype=bool)
    rule_status = {}

    for rule_id, col, side in RULES:
        if col not in df.columns or col not in limits:
            rule_status[rule_id] = {"column": col, "side": side,
                                    "in_effect": False, "reason": "欄位或現行卡控標準缺席"}
            undetermined[:] = True
            continue
        lo, hi = limits[col]
        values = df[col]
        missing = values.isna().to_numpy()
        breach = (values > hi).to_numpy() if side == "upper" else (values < lo).to_numpy()
        breach &= ~missing
        state[breach] = FAIL
        undetermined |= missing
        rule_status[rule_id] = {"column": col, "side": side, "in_effect": True,
                                "limit": hi if side == "upper" else lo,
                                "n_missing": int(missing.sum()), "n_fail": int(breach.sum())}

    # 缺值 -> UNDETERMINED,且不得被 PASS 蓋掉(FAIL 已經確定的保留)
    state[undetermined & (state == PASS)] = UNDETERMINED

    return {"state": pd.Series(state, index=df.index), "rule_status": rule_status,
            "n_pass": int((state == PASS).sum()), "n_fail": int((state == FAIL).sum()),
            "n_undetermined": int((state == UNDETERMINED).sum())}
