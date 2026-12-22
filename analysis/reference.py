"""標準解 —— 只用那六個工具,機械式照紀律走一遍。

站在 L3 之上:它知道答案(向 L1 的 roles_for 取),也驅動工具。
所以它不能住在 domain/ —— 依賴方向永遠向內,L1 不准知道 L3 的存在。

**這一份是測試與報告頁共用的唯一實作。** 分兩份的話,畫面上宣稱的答案跟
CI 每次跑的那條路會飄開,而且沒有人會發現。

紀律:
  1. 兩條對照線各自獨立比較,不合併(合併的話組內差異會蓋掉訊號)
  2. 排掉檢測值本身的自然變異 —— 離散度過大
  3. 排掉產線間的自然變異 —— 對兩條對照線方向不一致
  4. 同站收斂 —— 同站六項講的是同一件事,各站取最強一項代表
  5. 卡控標準訂在目標線的 (1 - 退貨率) 分位,使攔截量與退貨率相當
  6. 三案套全廠比代價
  7. 時序形狀分出真訊號與固定偏移的假候選
"""
from __future__ import annotations

from dataclasses import dataclass, field

from domain.rules import FAIL, apply_rules
from domain.schema import FAMILIES, LINE_COL, family_columns, family_of
from domain.synth import Config, Roles, roles_for
from tools.interface import Analysis, prepare_data

# 離散度上限。超過的參數,差異落在它自身的變異範圍內,不具鑑別力。
#
# 實測三群:正常項 0.15-0.25;被廠內不良突波打到的規則參數 0.17-0.40;
# 正常值小的那幾站 0.76 以上。門檻要落在 0.40 與 0.76 之間 —— 太低的話
# 答案剛好是規則參數時會被突波誤傷,太高的話真的在跳的那幾站漏進候選。
U_LIMIT = 0.55

# 累積分布圖用的網格。只畫尾端 —— 資訊全部在那裡。
CDF_POINTS = 60
CDF_LOW_QUANTILE = 0.85

EXCLUDE_SELF = "檢測值本身的自然變異"
EXCLUDE_BETWEEN_LINES = "產線間的自然變異"
KEEP = "候選"


@dataclass
class StationRow:
    """排行榜的一列。每站只取最強的一項當代表 —— 那就是紀律 4 做的事。"""
    rank: int
    station: str
    column: str
    median_bad: float       # 目標線的中位數
    median_a: float         # 第一條對照線
    median_b: float         # 第二條對照線
    ratio_a: float          # 對第一條對照線的變化幅度。決定排序,不上表
    ratio_b: float
    direction_a: int
    direction_b: int
    u_percent: float
    verdict: str

    @property
    def consistent(self) -> bool:
        return self.direction_a * self.direction_b > 0


@dataclass
class Candidate:
    column: str
    station: str
    threshold: float
    cut_bad: float          # 目標線攔截率
    cut_ctrl_a: float
    cut_ctrl_b: float
    cut_overall: float      # 全廠攔截率(良率損失)
    n_bad: int
    n_others: int           # 其他產線合計超出件數 —— 安全邊界
    n_all: int
    longest_rising_run: int  # 最長連續上升段數(工具直接回的)
    delta_pct: float         # 首末變化量。段三真正的判準
    segments: list = field(default_factory=list)

    @property
    def rising_segments(self) -> int:
        """10 段裡有幾段比前一段高。跟 longest_rising_run 不是同一件事 ——
        加了低頻起伏之後最長連續會斷開,總數才是「看得出趨勢」的量。"""
        return sum(1 for a, b in zip(self.segments, self.segments[1:]) if b > a)


@dataclass
class ReferenceSolution:
    seed: int
    roles: Roles
    n_lines: int
    n_parts: int
    n_columns: int
    lines: list
    return_rates: dict
    rule_summary: dict
    line_yields: dict       # 各產線的出廠檢驗良率。第一道篩,跟退貨率是兩件事
    line_yields_after: dict # 再套上建議卡控標準之後的良率。兩道篩取聯集,不是相乘
    ranking: list           # StationRow,全 20 站
    candidates: list        # Candidate,三個
    answer: Candidate
    cdf: dict               # {line: [(value, cumulative), ...]}
    station_profiles: dict  # 答案所在站點六項的分段中位數
    pct_at_limit: dict      # {line: 卡控標準落在該產線分布的第幾百分位}

    @property
    def top10(self) -> list:
        return self.ranking[:10]

    @property
    def worst_candidate(self) -> Candidate:
        return max(self.candidates, key=lambda c: c.cut_overall)

    @property
    def cost_ratio(self) -> float:
        lo = min(c.cut_overall for c in self.candidates)
        return self.worst_candidate.cut_overall / max(lo, 1e-12)


def _grid(lo: float, hi: float, n: int) -> list:
    step = (hi - lo) / n
    return [lo + step * i for i in range(n + 1)]


def solve(config: Config | None = None,
          with_charts: bool = True) -> ReferenceSolution:
    """with_charts=False 只算驗收要用的數字,跳過累積分布與站點佐證 ——
    掃幾百個種子挑白名單時用得上,那兩塊是整支最貴的部分。"""
    cfg = config or Config()
    roles = roles_for(cfg)
    # 資料造一次,工具與聯集良率共用同一份 —— 不然要重造 60,000 列。
    prepared = prepare_data(cfg)
    api = Analysis(dataset=prepared)
    bad, ga, gb = roles.bad, roles.good_a, roles.good_b

    root = api.load_dataset()
    h_root = root["handle"]

    # 各產線的出廠檢驗良率。走 load_dataset —— 跟模型看到的是同一條路。
    # 這是第一道篩(廠內),跟客戶退貨率(第二道)是兩件獨立的事,不能相減。
    per_line = {m: api.load_dataset(lines=[m]) for m in
                sorted(str(x) for x in root["lines_sample"])}
    line_yields = {m: 1.0 - r["檢驗結果"]["fail"] / max(r["n_rows"], 1)
                   for m, r in per_line.items()}
    h_bad, h_ga, h_gb = (per_line[bad]["handle"], per_line[ga]["handle"],
                         per_line[gb]["handle"])

    # ── 紀律 1:兩條對照線各自獨立比較 ────────────────────────────────
    rows_a = api.compare_groups(h_ga, h_bad, top_n=120)["rows"]
    rows_b = api.compare_groups(h_gb, h_bad, top_n=120)["rows"]
    by_b = {r["column"]: r for r in rows_b}

    # ── 紀律 4:同站收斂,各站取最強一項 ──────────────────────────────
    seen, ranking = set(), []
    for r in rows_a:
        st = family_of(r["column"])
        if st in seen:
            continue
        seen.add(st)
        other = by_b.get(r["column"], {})
        row = StationRow(
            rank=len(ranking) + 1, station=st, column=r["column"],
            median_bad=r["median_bad"], median_a=r["median_good"],
            median_b=other.get("median_good", 0.0),
            ratio_a=r["ratio"], ratio_b=other.get("ratio", 0.0),
            direction_a=r["direction"], direction_b=other.get("direction", 0),
            u_percent=r["u_good"], verdict=KEEP,
        )
        # ── 紀律 2、3:兩種排除理由 ──────────────────────────────────
        if abs(row.u_percent) > U_LIMIT:
            row.verdict = EXCLUDE_SELF
        elif not row.consistent:
            row.verdict = EXCLUDE_BETWEEN_LINES
        ranking.append(row)

    kept = [r for r in ranking if r.verdict == KEEP][:3]

    # ── 紀律 5、6、7:卡控標準、全廠代價、時序形狀 ────────────────────────
    target = roles.return_rate        # 每組資料自己的退貨率
    n_all_rows = root["n_rows"]
    n_bad_rows = cfg.n_parts
    candidates = []
    for row in kept:
        # 卡控標準由工具從目標線自己的分布算(target_line + target_rate),代價在全廠算。
        # Agent 呼叫的是同一個參數,所以報告頁的數字與模型看到的是同一條路算出來的
        scored = api.evaluate_threshold(h_root, row.column, "upper", lines=[bad, ga, gb],
                                        target_line=bad, target_rate=target)
        thr, full = scored["target"]["threshold"], scored["results"][0]
        prof = api.time_profile(h_bad, row.column, n_segments=10,
                                baseline="self_early", lines=[bad])["per_line"][bad]
        med = [s["median"] for s in prof["segments"]]
        n_bad = round(full["focus_lines"][bad] * n_bad_rows)
        n_all = round(full["overall_cut_rate"] * n_all_rows)
        candidates.append(Candidate(
            column=row.column, station=row.station, threshold=thr,
            cut_bad=full["focus_lines"][bad],
            cut_ctrl_a=full["focus_lines"][ga], cut_ctrl_b=full["focus_lines"][gb],
            cut_overall=full["overall_cut_rate"],
            n_bad=n_bad, n_others=n_all - n_bad, n_all=n_all,
            longest_rising_run=prof["longest_rising_run"],
            delta_pct=prof["delta_pct_first_to_last"],
            segments=med,
        ))

    # 段三的判準是首末變化量,不是上升段數 —— 加了低頻起伏之後上升段數會重疊。
    answer = max(candidates, key=lambda c: c.delta_pct)

    lines = list(per_line)
    cdf: dict = {}
    station_profiles: dict = {}
    if not with_charts:
        return ReferenceSolution(
            seed=cfg.seed, roles=roles, n_lines=cfg.n_lines, n_parts=cfg.n_parts,
            n_columns=root["n_columns"], lines=lines,
            return_rates=root.get("客戶退貨率", {}),
            rule_summary={"result": root["檢驗結果"], "n_rules": len(root["rule_status"])},
            line_yields=line_yields, line_yields_after={},
            ranking=ranking, candidates=candidates, answer=answer,
            cdf=cdf, station_profiles=station_profiles, pct_at_limit={},
        )

    # ── 段二主圖:20 條產線的累積分布,只畫尾端 ──────────────────────
    desc_all = api.describe_columns(h_root, columns=[answer.column])["columns"][0]
    lo_desc = api.describe_columns(h_bad, columns=[answer.column])["columns"][0]
    lo = lo_desc["median"]
    cdf_grid = _grid(lo, max(desc_all["max"], answer.threshold * 1.02), CDF_POINTS)
    cdf_res = api.evaluate_threshold(h_root, answer.column, "upper", cdf_grid,
                                     lines=lines)["results"]
    cdf = {m: [(r["threshold"], 1.0 - r["focus_lines"][m]) for r in cdf_res]
           for m in lines}

    # 各產線同時套用現行規則與建議卡控標準之後的良率。
    #
    # **兩道篩取聯集,不是相乘。** 被現行檢驗攔下的產品跟超出新增卡控標準的可能
    # 是同一批,相乘會低估良率。聯集要逐件比對,而工具的契約是「回傳裡不出現
    # 資料本體」—— 沒有一個工具回得出這個數字,所以這一步走 L1 的規則引擎。
    # 報告上其他每一個數字仍然是工具算的。
    frame = prepared.data
    state = apply_rules(frame, prepared.limits)["state"]
    blocked = (state == FAIL).to_numpy() | (frame[answer.column] > answer.threshold).to_numpy()
    line_yields_after = {
        m: float(1.0 - blocked[(frame[LINE_COL] == m).to_numpy()].mean()) for m in lines}

    # 卡控標準恰好落在各產線分布的第幾百分位。段二的圖說就靠這個數字 ——
    # 「在目標線是 p96,在其他產線最低也是 p98.6」比任何形容詞都有力。
    at_limit = api.evaluate_threshold(h_root, answer.column, "upper",
                                      [answer.threshold], lines=lines)["results"][0]
    pct_at_limit = {m: (1.0 - v) * 100.0
                    for m, v in at_limit["focus_lines"].items()}

    # ── 段三佐證圖:答案所在站點的六項,同站一起漂才是站點層級的問題 ──
    for col in family_columns(answer.station):
        p = api.time_profile(h_bad, col, n_segments=10, baseline="self_early",
                             lines=[bad])["per_line"][bad]
        station_profiles[col] = [s["median"] for s in p["segments"]]

    return ReferenceSolution(
        seed=cfg.seed, roles=roles, n_lines=cfg.n_lines, n_parts=cfg.n_parts,
        n_columns=root["n_columns"], lines=lines,
        return_rates=root.get("客戶退貨率", {}),
        rule_summary={"result": root["檢驗結果"], "n_rules": len(root["rule_status"])},
        line_yields=line_yields, line_yields_after=line_yields_after,
        ranking=ranking, candidates=candidates, answer=answer,
        cdf=cdf, station_profiles=station_profiles, pct_at_limit=pct_at_limit,
    )
