"""L1 驗收 — 造資料的約束。不遵守的話,領域設計文檔裡的陷阱會變成假的。"""
import numpy as np
import pytest

from domain.schema import (FAMILIES, COLUMNS, LINE_COL, MEMBERS_PER_FAMILY,
                           ORDER_COL, family_columns, family_of)
from domain.synth import Config, generate, line_ids, roles_for


@pytest.fixture(scope="module")
def cfg():
    return Config()


@pytest.fixture(scope="module")
def dataset(cfg):
    return generate(cfg)


@pytest.fixture(scope="module")
def roles(cfg):
    return roles_for(cfg)


def test_站點命名與參數數(dataset):
    df, _ = dataset
    sensors = [c for c in df.columns if c.startswith("sensor_")]
    assert len(sensors) == 120 == len(COLUMNS)
    assert len(FAMILIES) == 20 and MEMBERS_PER_FAMILY == 6
    assert family_of("sensor_K3") == "K"
    assert family_columns("K") == [f"sensor_K{i}" for i in range(1, 7)]


def test_一列是一件產品(dataset, cfg):
    """20 條產線 × 3000 件。欄位只有產線、生產順序、120 項 Sensor 量測參數。"""
    df, _ = dataset
    assert set(df.columns) == {LINE_COL, ORDER_COL, *COLUMNS}
    assert len(df) == cfg.n_lines * cfg.n_parts
    assert sorted(df[LINE_COL].unique()) == line_ids(cfg)
    assert df[COLUMNS[0]].dtype == np.float32, "要用 float32,記憶體差一倍"


def test_約束1_逐件退貨標籤不外露(dataset, roles, cfg):
    """給了逐件標籤,整題退化成監督式特徵選擇。只能給產線層級的比率。"""
    df, rates = dataset
    assert not any(c for c in df.columns if "return" in c or "退貨" in c)
    assert rates[roles.bad] == pytest.approx(roles.return_rate)
    assert rates[roles.good_a] == rates[roles.good_b] == cfg.ctrl_return_rate
    lo, hi = cfg.bg_return_rate
    background = [v for k, v in rates.items()
                  if k not in (roles.bad, roles.good_a, roles.good_b)]
    assert all(lo <= v <= hi for v in background), "背景退貨率要落在設定範圍內"
    assert min(background) < max(background), "背景退貨率不該全部一樣"


def test_約束2_同站相關係數大於0點9(dataset, roles):
    """太低會讓同站收斂失效。用正常產線量,目標線是異常不算數。"""
    df, _ = dataset
    normal = df[df[LINE_COL] != roles.bad]
    worst = 1.0
    for st in FAMILIES:
        corr = normal[family_columns(st)].corr().abs().to_numpy()
        worst = min(worst, corr[np.triu_indices(MEMBERS_PER_FAMILY, 1)].min())
    assert worst > 0.9, f"同站最低相關係數 {worst:.3f}"


def _cut_rate(df, col, threshold):
    return float((df[col] > threshold).mean())


def test_約束3_三案並列且全廠影響差距顯著(dataset, roles, cfg):
    """不埋假候選的話它們在「零誤判」那關就露餡,三案並列不會發生。"""
    df, _ = dataset
    bad, ga, gb = (df[df[LINE_COL] == m] for m in (roles.bad, roles.good_a, roles.good_b))
    plant = []
    for col in roles.candidates:
        th = bad[col].quantile(1 - roles.return_rate)
        assert _cut_rate(bad, col, th) == pytest.approx(roles.return_rate, abs=0.005)
        assert _cut_rate(ga, col, th) == 0.0, f"{col} 誤判對照線 {roles.good_a}"
        assert _cut_rate(gb, col, th) == 0.0, f"{col} 誤判對照線 {roles.good_b}"
        plant.append(_cut_rate(df, col, th))
    assert max(plant) / max(min(plant), 1e-9) > 10, f"全廠攔截率 {plant}"


def test_約束4_安全邊界不是零(dataset, roles, cfg):
    """新增卡控標準在其他產線上要有一點連帶影響。剛好零表示卡控標準訂得太乾淨,
    段二就沒有代價可以評估,而且每一組資料的數字會一模一樣。"""
    df, _ = dataset
    bad = df[df[LINE_COL] == roles.bad]
    col = roles.true_column
    th = bad[col].quantile(1 - roles.return_rate)
    others = df[df[LINE_COL] != roles.bad]
    assert int((others[col] > th).sum()) > 0, "其他產線一件都沒超出"


def test_劣化不是完美遞增(dataset, roles):
    """完美遞增等於把答案送給模型。分段中位數也不該全部上升。"""
    df, _ = dataset
    v = df[df[LINE_COL] == roles.bad].sort_values(ORDER_COL)[roles.true_column].to_numpy()
    assert (np.diff(v) > 0).mean() < 0.95, "訊號幾乎完美遞增,太好猜"
    med = [np.median(x) for x in np.array_split(v, 10)]
    assert (np.diff(med) > 0).sum() < 9, "分段中位數全部上升,太完美"
    assert v[-300:].mean() > v[:300].mean(), "訊號應該隨生產順序往上"


def test_換種子就換答案():
    """按鈕要證明的就是這件事 —— 答案不是寫死的。"""
    answers = {roles_for(Config(seed=s)).true_column for s in range(1, 21)}
    assert len(answers) > 15, f"20 個種子只有 {len(answers)} 種答案,變化太少"


def test_roles_for不造資料也答得出答案(cfg, dataset, roles):
    """報告頁要答案,不該為此把 60,000 列重造一次。

    抬升在尾端不在中位數 —— 其餘產線的水準是從目標線往上排開的,
    目標線的中位數反而在底部。是漂移把它的上緣推到全廠最高。
    """
    df, _ = dataset
    q = 1 - roles.return_rate
    tail = df.groupby(LINE_COL)[roles.true_column].quantile(q)
    assert tail.idxmax() == roles.bad, \
        f"目標線在 roles_for 指的那一項上緣不是全廠最高,是 {tail.idxmax()}"


# ── 每組資料有自己的問題產線與退貨率 ────────────────────────────────────

def test_種子1固定是標準題_L008_對照L004L006_退貨率4():
    """demo 打開看到的第一組。它的答案(sensor_B5、門檻 48.2)在 test_solvable 守著。"""
    from domain.synth import roles_for
    r = roles_for(Config(seed=1))
    assert (r.bad, r.good_a, r.good_b, r.return_rate) == ("L008", "L004", "L006", 0.04)


def test_其他種子的問題產線與退貨率會變_而且合理():
    from domain.synth import RETURN_RATE_STEPS, roles_for
    rows = [roles_for(Config(seed=s)) for s in range(2, 42)]
    assert len({r.bad for r in rows}) >= 10, "問題產線幾乎都一樣,換資料看不出來"
    assert len({r.return_rate for r in rows}) >= 6, "退貨率幾乎都一樣"
    for r in rows:
        assert len({r.bad, r.good_a, r.good_b}) == 3
        assert r.return_rate in RETURN_RATE_STEPS
        assert 0.02 <= r.return_rate <= 0.08


def test_退貨率照抽到的值_對照線接近0():
    from domain.synth import generate, roles_for
    cfg = Config(seed=5, n_parts=200)
    r = roles_for(cfg)
    _, rates = generate(cfg)
    assert rates[r.bad] == pytest.approx(r.return_rate)
    assert rates[r.good_a] == rates[r.good_b] == cfg.ctrl_return_rate
