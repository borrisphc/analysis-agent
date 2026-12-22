"""每組資料的答案數字 —— 給分析 Agent 頁的題目建議與「換一組資料」時的答案對照用。

報告文字已廢棄(說明頁改放固定的分析報告範例),這裡只留標準解算出來的數字:
問題產線、對照產線、退貨率、根因、卡控標準、干擾項,以及範例頁那幾張圖要用的資料。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from analysis.reference import ReferenceSolution, solve
from domain.schema import family_columns
from domain.synth import Config


@dataclass
class Report:
    seed: int
    answer_column: str
    answer_station: str
    charts: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def build(run: ReferenceSolution, cfg: Config | None = None) -> Report:
    roles = run.roles
    bad, ga, gb = roles.bad, roles.good_a, roles.good_b
    answer = run.answer
    station = answer.station
    top10 = run.top10

    # ── 圖資料。六張圖全部走那六個工具 ──────────────────────────────
    charts = {
        # 段一只有表格,沒有圖。三欄中位數取代百分比 —— 方向相反的那一列,
        # 目標線的數字夾在兩條對照線中間,看數字就懂,不用另外解釋。
        "ranking": [{
            "rank": r.rank, "station": r.station, "column": r.column,
            "median_bad": round(r.median_bad, 4),
            "median_a": round(r.median_a, 4), "median_b": round(r.median_b, 4),
            "u_percent": round(r.u_percent, 4), "verdict": r.verdict,
            "is_answer": r.column == answer.column,
        } for r in top10],
        "controls": [ga, gb],
        "target": bad,
        "cdf": {m: [[round(x, 4), round(y, 6)] for x, y in pts]
                for m, pts in run.cdf.items()},
        "limit": round(answer.threshold, 4),
        "pct_at_limit": {m: round(v, 3) for m, v in run.pct_at_limit.items()},
        "candidates": [{
            "column": c.column, "station": c.station,
            "threshold": round(c.threshold, 4),
            "n_bad": c.n_bad, "n_others": c.n_others, "n_all": c.n_all,
            "loss_pct": round(c.cut_overall * 100, 3),
            "delta_pct": round(c.delta_pct, 2),
            "segments": [round(v, 4) for v in c.segments],
            "is_answer": c.column == answer.column,
        } for c in run.candidates],
        "station_profiles": {k: [round(v, 4) for v in vs]
                             for k, vs in run.station_profiles.items()},
        "station_columns": family_columns(station),
        "return_rates": {m: round(v, 6) for m, v in run.return_rates.items()},
        # 第一道篩:各產線的出廠檢驗良率。跟退貨率是兩件獨立的事,不能相減。
        "line_yields": {m: round(v, 6) for m, v in run.line_yields.items()},
        # 兩道篩取聯集之後的良率。畫堆疊長條時,下層是現行檢驗、
        # 上層是新增卡控標準額外攔下的 —— 兩者的差就是它的邊際代價。
        "line_yields_after": {m: round(v, 6) for m, v in run.line_yields_after.items()},
    }

    return Report(seed=run.seed, answer_column=answer.column,
                  answer_station=station, charts=charts)


def build_for_seed(seed: int) -> Report:
    cfg = Config(seed=seed)
    return build(solve(cfg), cfg)
