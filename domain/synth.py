"""L1 — 合成資料產生器。造機制,不造答案。

一列是一件產品:它在哪條產線、是那條線第幾件、以及它經過 20 個站點時,
每站記下的 6 項 Sensor 量測參數。

種子決定一切,連答案落在哪一站哪一項都是種子抽的 —— 換種子等於換答案。
這是「Agent 不是背答案」唯一的硬證據。

必守的約束(來自 prototype 實測,不遵守的話陷阱會變成假的):
  1. 逐件退貨標籤不外露,只給產線層級的比率。
     給了逐件標籤,整題退化成監督式特徵選擇,多步驟紀律全部不需要。
  2. 同站六項相關係數 > 0.9。太低會讓同站收斂失效。
  3. 必須埋假候選。不埋的話它們在「零誤判」那關就露餡,三案並列不會發生。
  4. 三個釘住(見 generate 內的註解)。少一個,真訊號的名次與全廠影響就開始亂跳。
"""
from dataclasses import dataclass, field
import numpy as np
import pandas as pd

from domain.schema import (FAMILIES, MEMBERS_PER_FAMILY, LINE_COL, ORDER_COL,
                           family_columns, family_of as family_of_column)
from domain.seeds import DEFAULT_SEED, FIXED_LINES

# 問題產線的退貨率從這些級距裡抽:2%~8%,每 0.5% 一級。讀起來像真的數字(3.5%),
# 而且下限 2% 在每線 3000 件時仍有 60 件,門檻才訂得出來。
RETURN_RATE_STEPS = tuple(round(0.02 + 0.005 * i, 3) for i in range(13))

# 站內六項的相對尺度。同一個潛在變數乘上不同係數,所以彼此高度相關。
SHAPES = [1.00, 1.10, 0.90, 1.02, 0.98, 1.05]

# 預設種子向白名單取。不然 Analysis() 造出來的是一個沒驗過的世界 ——
# MCP 外殼會跟 HTTP 外殼看到不同的答案,而且沒有人會發現。


@dataclass
class Config:
    n_lines: int = 20          # 產線數
    n_parts: int = 3000           # 每條產線的產品數
    seed: int = DEFAULT_SEED

    target_corr: float = 0.92     # 同站六項的相關係數

    # 真訊號: 設備劣化,隨生產順序漸進上升
    wear_gain: float = 9.0        # 作用強度(件間雜訊的倍數)
    wear_spill: float = 0.30      # 同站其他五項分到的比例
    wear_jitter: float = 0.10     # 逐件雜訊
    wear_wobble: float = 0.12     # 低頻起伏 —— 劣化不是等速的,分段中位數才不會全升
    wear_knots: int = 12

    # 兩個假候選
    dn_shift: float = 5.0         # 分布窄的那個: 固定偏移,套全廠幾乎不誤傷
    dw_spread: float = 0.20       # 分布廣的那個: 線間水準的展開幅度
    dw_bad_pos: float = 0.45      # 目標線在該展開裡的位置

    # 正常值小 + 固定量測誤差 -> 相對變化率天生就大,佔住排行榜前段
    n_noise_st: int = 3
    noise_base: tuple = (0.15, 0.40)
    noise_line: float = 0.09
    noise_meas: float = 0.10

    # 最高那條線落在卡控標準的哪個位置。決定新增卡控標準在其他產線上的連帶影響量。
    true_top_frac: float = 0.80

    # 兩道篩,不是同一件事的兩面。廠內篩是主、客戶端是次:
    #   出廠檢驗攔下 0.1%-0.5%(偶發突波,現行 8 條規則抓得到)
    #   漏到客戶手上才退貨的是 0.03%-0.09% —— 比廠內小一個量級
    # 所以良率不等於 1 減退貨率。問題產線的 2%~8% 是背景的 20 到 260 倍,那才是警訊。
    defect_rate: tuple = (0.001, 0.005)   # 廠內不良,被出廠檢驗攔下
    defect_sigma: tuple = (7.5, 9.0)      # 突波幅度(件間雜訊的倍數)

    target_return_rate: float | None = None   # 問題產線的退貨率。None = 依種子抽(種子 1 固定 4%)
    ctrl_return_rate: float = 0.0003      # 兩條對照線,背景最低端
    bg_return_rate: tuple = (0.0003, 0.0009)
    bg_noise: float = 0.55        # 背景退貨率的抖動。不打散的話「拿各項水準
                                  # 對退貨率做相關」一步就破解,整套紀律都不用走。

    focus: tuple = field(default=())


def line_ids(cfg: "Config") -> list[str]:
    if cfg.n_lines < 10:
        raise ValueError(
            f"n_lines 至少 10(要放得下目標線與兩條對照線),目前 {cfg.n_lines}")
    return [f"L{i + 1:03d}" for i in range(cfg.n_lines)]


@dataclass(frozen=True)
class Roles:
    """這一份資料的答案。**只給人與標準解看,絕不進工具的回傳。**"""
    true_station: str
    true_member: int
    dn_station: str
    dn_member: int
    dw_station: str
    dw_member: int
    trap_station: str
    noise_stations: tuple
    bad: str
    good_a: str
    good_b: str
    return_rate: float        # 問題產線的客戶退貨率

    @property
    def true_column(self) -> str:
        return f"sensor_{self.true_station}{self.true_member}"

    @property
    def dn_column(self) -> str:
        return f"sensor_{self.dn_station}{self.dn_member}"

    @property
    def dw_column(self) -> str:
        return f"sensor_{self.dw_station}{self.dw_member}"

    @property
    def candidates(self) -> tuple:
        return (self.true_column, self.dn_column, self.dw_column)


def _assign_lines(cfg: Config) -> tuple[str, str, str, float]:
    """問題產線、兩條對照產線、退貨率。

    用另一條由種子衍生的隨機數流抽,不碰造資料的那條 —— 那條一個數都沒多用,
    所以答案站點、陷阱站點、各站基準值都跟加這段之前一樣,換的只有產線位置與退貨率。
    固定表裡的種子(種子 1)不抽,資料與加這段之前逐位元相同。
    """
    if cfg.seed in FIXED_LINES:
        bad, ga, gb, rate = FIXED_LINES[cfg.seed]
    else:
        side = np.random.default_rng([cfg.seed, 1])
        ids = line_ids(cfg)
        b, a, g = side.choice(len(ids), size=3, replace=False)
        bad, ga, gb = ids[int(b)], ids[int(a)], ids[int(g)]
        rate = RETURN_RATE_STEPS[int(side.integers(len(RETURN_RATE_STEPS)))]
    if cfg.target_return_rate is not None:
        rate = cfg.target_return_rate
    return bad, ga, gb, float(rate)


def _assign_roles(rng: np.random.Generator, cfg: Config) -> Roles:
    """從 20 個站點抽角色。這幾個抽樣一定要在最前面,
    roles_for() 才能不造資料就回答「答案是誰」。"""
    order = list(rng.permutation(FAMILIES))
    members = [int(rng.integers(1, MEMBERS_PER_FAMILY + 1)) for _ in range(3)]
    bad, ga, gb, rate = _assign_lines(cfg)
    return Roles(
        true_station=str(order[0]), true_member=members[0],
        dn_station=str(order[1]), dn_member=members[1],
        dw_station=str(order[2]), dw_member=members[2],
        trap_station=str(order[3]),
        noise_stations=tuple(str(x) for x in order[4:4 + cfg.n_noise_st]),
        bad=bad, good_a=ga, good_b=gb, return_rate=rate,
    )


def roles_for(config: Config | None = None) -> Roles:
    """不造資料,只回答這個種子的答案是誰。"""
    cfg = config or Config()
    return _assign_roles(np.random.default_rng(cfg.seed), cfg)


def generate(cfg: Config | None = None) -> tuple[pd.DataFrame, dict[str, float]]:
    """回傳 (量測資料, 各產線退貨率)。量測資料裡沒有逐件退貨標籤。

    答案不在回傳裡 —— 要答案用 roles_for()。
    """
    cfg = cfg or Config()
    rng = np.random.default_rng(cfg.seed)
    roles = _assign_roles(rng, cfg)
    lines = line_ids(cfg)
    bad, ga, gb = roles.bad, roles.good_a, roles.good_b
    i_bad, i_ga, i_gb = lines.index(bad), lines.index(ga), lines.index(gb)
    rate = roles.return_rate
    n_lines, n = cfg.n_lines, cfg.n_parts
    noise_st = set(roles.noise_stations)

    # ── 各站的基準值與變異 ───────────────────────────────────────────
    base, lvar, pnoise = {}, {}, {}
    for st in FAMILIES:
        if st in noise_st:
            # 正常值小、量測誤差是固定的絕對值 -> 相對變化率天生就大。
            # 這就是「排名靠前卻是雜訊」的來源:排序看的是百分比。
            base[st] = rng.uniform(*cfg.noise_base)
            lvar[st] = cfg.noise_line
            pnoise[st] = cfg.noise_meas
        else:
            base[st] = rng.uniform(20.0, 120.0)
            lvar[st] = base[st] * 0.030
            pnoise[st] = base[st] * 0.05
    lvar[roles.dn_station] = base[roles.dn_station] * 0.008      # 刻意窄

    # ── 釘住 1:分布廣的那個假候選,線間水準用固定展開,不靠隨機抽樣 ──
    # 不釘的話全廠影響差距在 1.6 到 176 倍之間亂跳,「差 10 倍」那條驗收時好時壞。
    dw_levels = np.sort(np.linspace(-1.0, 1.0, n_lines)
                        * cfg.dw_spread * base[roles.dw_station])
    dw_pos = max(2, int(n_lines * cfg.dw_bad_pos))
    dw_map = {i_ga: dw_levels[0], i_gb: dw_levels[1], i_bad: dw_levels[dw_pos]}
    spare = [x for j, x in enumerate(dw_levels) if j not in (0, 1, dw_pos)]
    rng.shuffle(spare)
    rest_idx = [i for i in range(n_lines) if i not in (i_ga, i_gb, i_bad)]
    for k, i in enumerate(rest_idx):
        dw_map[i] = spare[k]

    # ── 磨損曲線要先算,才知道卡控標準會落在多高 ──────────────────────────
    knots = rng.normal(0, cfg.wear_wobble, cfg.wear_knots)
    wobble = np.interp(np.linspace(0, cfg.wear_knots - 1, n),
                       np.arange(cfg.wear_knots), knots)
    wear = np.clip(np.linspace(0.0, 1.0, n) + wobble
                   + rng.normal(0, cfg.wear_jitter, n), 0, None)

    # ── 釘住 2:真訊號站,目標線與兩條對照線同水準 ────────────────────
    # 差異就是純粹的漂移,不摻水準差。不釘的話目標線自己的隨機水準會抵消掉磨損,
    # 真訊號的名次會在第 2 到第 85 名之間跳。
    # 其餘產線相對它往上展開,最高那條落在卡控標準的 true_top_frac 位置 ——
    # 新增卡控標準才會在其他產線上有一點連帶影響(安全邊界),而且量隨種子不同。
    bump_q = (float(np.quantile(wear, 1.0 - rate))
              * cfg.wear_gain * pnoise[roles.true_station])
    top_off = cfg.true_top_frac * bump_q / SHAPES[roles.true_member - 1]
    ladder = list(np.linspace(0.0, 1.0, n_lines - 3) * top_off)
    rng.shuffle(ladder)
    t_map = {i_ga: 0.0, i_gb: 0.0, i_bad: 0.0}
    for k, i in enumerate(rest_idx):
        t_map[i] = ladder[k]

    indep = {st: pnoise[st] * np.sqrt(1.0 / cfg.target_corr - 1.0) for st in FAMILIES}

    frames = []
    for li, lid in enumerate(lines):
        block = {LINE_COL: np.repeat(lid, n),
                 ORDER_COL: np.arange(n, dtype=np.int32)}
        this_wear = wear if lid == bad else np.zeros(n)

        for st in FAMILIES:
            off = rng.normal(0.0, lvar[st])
            if st == roles.true_station:
                off = t_map[li]
            elif st == roles.dw_station:
                off = dw_map[li]
            elif st == roles.trap_station:
                # 釘住 3:兩條對照線一高一低,目標線固定在中間。
                # 目標線落在兩者之間,拿它去比方向才會相反 —— 那正是要讓模型
                # 認出「這是產線間的自然變異,不是目標線的問題」。
                off = 0.0 if lid == bad else \
                    {ga: +3.0 * lvar[st], gb: -3.0 * lvar[st]}.get(lid, off)

            latent = rng.normal(base[st] + off, pnoise[st], n)

            bump, hot = np.zeros(n), None
            if lid == bad:
                if st == roles.true_station:
                    bump, hot = this_wear * cfg.wear_gain * pnoise[st], roles.true_member
                elif st == roles.dn_station:
                    bump, hot = np.full(n, cfg.dn_shift * pnoise[st]), roles.dn_member
                elif st == roles.dw_station:
                    bump, hot = np.full(n, 0.6 * cfg.dw_spread * base[st]), roles.dw_member

            for k, col in enumerate(family_columns(st), start=1):
                v = latent * SHAPES[k - 1] + rng.normal(0, indep[st], n)
                if hot is not None:
                    v = v + bump * (1.0 if k == hot else cfg.wear_spill)
                block[col] = v.astype(np.float32)

        frames.append(pd.DataFrame(block))

    data = pd.concat(frames, ignore_index=True)

    # ── 廠內不良:偶發突波,落在現行規則用到的那幾項上 ────────────────
    # 這是第一道篩。現行 8 條規則抓得到它 —— 所以「規則有在作用」,
    # 只是各產線抓到的量都差不多,對問題產線那個問題不具鑑別力。
    # 突波隨機落在規則參數之一,與答案、與漂移都無關。
    from domain.rules import RULE_COLUMNS
    hit_cols = [c for c in RULE_COLUMNS if c in data.columns]
    if hit_cols:
        for lid in lines:
            idx = np.flatnonzero((data[LINE_COL] == lid).to_numpy())
            k = int(round(rng.uniform(*cfg.defect_rate) * len(idx)))
            if k <= 0:
                continue
            for row in rng.choice(idx, size=k, replace=False):
                col = hit_cols[int(rng.integers(len(hit_cols)))]
                st = family_of_column(col)
                # 突波的尺要跟現行卡控標準的尺一樣。6 sigma 是對整個母體算的,
                # 母體的標準差含件間雜訊「與」線間差異 —— 只用件間雜訊當尺的話,
                # 線間差異大的那幾站(正常值小的)突波會打不過現行卡控標準,那條產線就
                # 一件都沒攔到,出廠良率變成 100%。
                unit = float(np.hypot(pnoise[st], lvar[st]))
                bump = rng.uniform(*cfg.defect_sigma) * unit
                data.iat[int(row), data.columns.get_loc(col)] += np.float32(bump)

    # ── 退貨率。產線層級,逐件標籤不進 DataFrame ─────────────────────
    # 背景退貨由該線在真訊號參數上的水準驅動 —— 跑得高的線退貨多一點,因果順著走。
    # 對照線的零誤判因此是自然結果,不用另外設定。
    level = data.groupby(LINE_COL)[roles.true_column].median()
    others = [x for x in lines if x != bad]
    rank = (level[others].rank() - 1) / (len(others) - 1)
    rank = rank * (1 - cfg.bg_noise) + rng.random(len(rank)) * cfg.bg_noise
    lo, hi = cfg.bg_return_rate
    rates = {x: (rate if x == bad
                 else float(lo + (hi - lo) * rank[x])) for x in lines}
    rates[ga] = rates[gb] = cfg.ctrl_return_rate
    return data, rates


# 預設種子的答案。既有程式碼拿 TRUE_COLUMN 當「隨便一個有效欄位」用;
# 要別的種子的答案走 roles_for(Config(seed=...))。
_DEFAULT_ROLES = roles_for()
BAD, GOOD_A, GOOD_B = _DEFAULT_ROLES.bad, _DEFAULT_ROLES.good_a, _DEFAULT_ROLES.good_b
TRUE_COLUMN = _DEFAULT_ROLES.true_column
DECOY_COLUMNS = (_DEFAULT_ROLES.dn_column, _DEFAULT_ROLES.dw_column)
