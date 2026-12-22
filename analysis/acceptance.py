"""種子驗收 —— 一組模擬資料要能上線,這 12 條每一條都要過。

腳本(scripts/verify_seeds.py)與測試(tests/test_seeds.py)共用這一份。
分兩份的話,挑種子時用的判準跟 CI 守的判準會飄開。
"""
from __future__ import annotations

import numpy as np

from analysis.reference import KEEP, solve
from domain.schema import FAMILIES, LINE_COL, MEMBERS_PER_FAMILY, family_columns
from domain.seeds import FIXED_LINES
from domain.synth import RETURN_RATE_STEPS, Config, generate

CRITERIA = {
    "答案正確": "標準解走到的就是埋進去的那一項",
    "站名次": "真訊號站排 2–10 —— 進得了前 10,但不是第 1",
    "三案並列": "前三候選 = 真訊號 + 兩個假候選",
    "代價倍數": "最差候選的全廠良率損失是最佳的 10 倍以上",
    "對照零誤判": "兩條對照線各 0 件",
    "安全邊界": "其他產線有連帶影響,但不是零",
    "趨勢分得開": "真訊號首末 > 20%,兩個假候選 < 5%",
    "上升段數": "10 段裡有 6–8 段上升 —— 看得出趨勢,又不是完美遞增",
    "出廠良率無鑑別力": "目標線的出廠檢驗良率與其他產線相當 —— 規則有在作用,但看不出這個問題",
    "退貨率對比顯著": "目標線的客戶退貨率是背景中位數的 20 倍以上",
    "同站相關": "> 0.9,否則同站收斂會失效",
    "產線與退貨率": "問題產線與兩條對照產線互不相同;退貨率在 2%~8% 的 0.5% 級距上(固定組照固定表)",
}

MIN_RANK, MAX_RANK = 2, 10
MIN_COST_RATIO = 10
MIN_TREND_PCT = 20
MAX_FLAT_PCT = 5
MIN_RISING, MAX_RISING = 6, 8
MIN_CORR = 0.9
MAX_YIELD_GAP = 0.002     # 出廠良率的差距上限(0.2 個百分點)
MIN_RETURN_RATIO = 20     # 退貨率要突出到這個倍數


def min_station_corr(cfg: Config, bad_line: str) -> float:
    """同站六項的最低相關係數。用正常產線量 —— 目標線在漂,不算數。"""
    df, _ = generate(cfg)
    normal = df[df[LINE_COL] != bad_line]
    worst = 1.0
    for st in FAMILIES:
        corr = normal[family_columns(st)].corr().abs().to_numpy()
        worst = min(worst, corr[np.triu_indices(MEMBERS_PER_FAMILY, 1)].min())
    return float(worst)


def check(seed: int) -> dict:
    cfg = Config(seed=seed)
    run = solve(cfg, with_charts=False)
    roles = run.roles
    rank = next((r.rank for r in run.ranking if r.station == roles.true_station), 99)
    kept = [r.column for r in run.ranking if r.verdict == KEEP][:3]
    answer = run.answer
    others = [c for c in run.candidates if c.column != answer.column]
    corr = min_station_corr(cfg, roles.bad)

    # 兩道篩是兩件獨立的事:廠內良率看不出差異,客戶退貨率一眼看得出來。
    yields = run.line_yields
    other_yields = sorted(v for m, v in yields.items() if m != roles.bad)
    mid_yield = other_yields[len(other_yields) // 2]
    rates = run.return_rates
    bg = sorted(v for m, v in rates.items() if m != roles.bad)
    mid_rate = bg[len(bg) // 2] if bg else 0.0

    checks = {
        "答案正確": answer.column == roles.true_column,
        "站名次": MIN_RANK <= rank <= MAX_RANK,
        "三案並列": set(kept) == set(roles.candidates),
        "代價倍數": run.cost_ratio > MIN_COST_RATIO,
        "對照零誤判": answer.cut_ctrl_a == 0.0 and answer.cut_ctrl_b == 0.0,
        "安全邊界": answer.n_others > 0,
        "趨勢分得開": (answer.delta_pct > MIN_TREND_PCT
                       and all(abs(c.delta_pct) < MAX_FLAT_PCT for c in others)),
        "上升段數": MIN_RISING <= answer.rising_segments <= MAX_RISING,
        "出廠良率無鑑別力": abs(yields[roles.bad] - mid_yield) < MAX_YIELD_GAP,
        "退貨率對比顯著": rates.get(roles.bad, 0) > mid_rate * MIN_RETURN_RATIO,
        "同站相關": corr > MIN_CORR,
        "產線與退貨率": (len({roles.bad, roles.good_a, roles.good_b}) == 3
                        and (roles.return_rate in RETURN_RATE_STEPS or seed in FIXED_LINES)),
    }
    return {
        "seed": seed, "answer": answer.column, "station": roles.true_station,
        "bad": roles.bad, "controls": f"{roles.good_a}/{roles.good_b}",
        "rate_pct": round(roles.return_rate * 100, 1),
        "rank": rank, "threshold": round(answer.threshold, 1),
        "n_bad": answer.n_bad, "n_others": answer.n_others,
        "loss_pct": round(answer.cut_overall * 100, 3),
        "cost_ratio": round(run.cost_ratio, 1),
        "rise": answer.rising_segments, "delta": round(answer.delta_pct, 1),
        "corr": round(corr, 4),
        "yield_bad": round(yields[roles.bad] * 100, 3),
        "yield_mid": round(mid_yield * 100, 3),
        "rate_ratio": round(rates.get(roles.bad, 0) / max(mid_rate, 1e-9)),
        "ok": all(checks.values()),
        "failed": [k for k, v in checks.items() if not v],
    }
