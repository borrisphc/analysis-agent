"""工具充分性 — 只用那六個工具,照紀律機械式走一遍,能不能到答案。

這不是在測 LLM,是在測工具。
若這支過了但真人跑 MCP 失敗,問題在模型沒照紀律走,不在工具少了東西。
若這支就過不了,那是工具設計有洞,再怎麼調 prompt 都沒用。

走法只有一份實作(analysis/reference.py),報告頁用的也是它。
分兩份的話畫面上宣稱的答案跟這裡跑的會飄開,而且沒有人會發現。
"""
import pytest

from analysis.reference import (EXCLUDE_BETWEEN_LINES, EXCLUDE_SELF, KEEP,
                                U_LIMIT, solve)
from domain.schema import family_of
from domain.synth import Config

# 用兩組種子,答案落在不同站點 —— 證明走法不是為某一個答案調出來的。
SEEDS = [1, 2]


@pytest.fixture(scope="module", params=SEEDS)
def run(request):
    return solve(Config(seed=request.param))


def test_紀律1_兩條對照線各自比較都拿得到方向(run):
    """合併成一組的話組內差異會蓋掉訊號,所以要各自比。"""
    assert all(r.direction_a != 0 for r in run.ranking[:10])
    assert all(r.direction_b != 0 for r in run.ranking[:10])


def test_紀律2_離散度把排行榜前段的雜訊項排掉(run):
    """排第一的通常不是答案 —— 正常值小的項目,相對變化率天生就大。"""
    excluded = [r for r in run.ranking if r.verdict == EXCLUDE_SELF]
    assert excluded, "沒有任何一項因自身變異被排除,離散度那一關等於沒作用"
    assert all(abs(r.u_percent) > U_LIMIT for r in excluded)
    # 前段要真的有雜訊項被這一關排掉,「照直覺挑排名最前的」才會挑錯。
    # 第 1 名可以是陷阱(陷阱本來就是候選),但不能是答案 —— 答案在 2–10 名。
    assert any(r.verdict == EXCLUDE_SELF for r in run.ranking[:10]), "前 10 名沒有雜訊項被排掉"
    assert run.ranking[0].column != run.answer.column, "排行榜第一名就是答案,陷阱沒成立"


def test_紀律3_方向不一致的項目被排掉(run):
    """對一條對照線偏高、對另一條偏低 —— 那是產線間的自然變異。"""
    excluded = [r for r in run.ranking if r.verdict == EXCLUDE_BETWEEN_LINES]
    assert excluded, "沒有任何一項因方向不一致被排除"
    assert all(not r.consistent for r in excluded)
    assert run.roles.trap_station in {r.station for r in excluded}


def test_紀律4_同站收斂成一個代表(run):
    stations = [r.station for r in run.ranking]
    assert len(stations) == len(set(stations)), "同一站出現多個代表"
    assert all(family_of(r.column) == r.station for r in run.ranking)


def test_真訊號進得了前十而且不是第一(run):
    """在前十,人才看得到;不是第一,「照直覺挑最大的會挑錯」才成立。"""
    rank = next(r.rank for r in run.ranking if r.station == run.roles.true_station)
    assert 2 <= rank <= 10, f"真訊號站排第 {rank}"


def test_紀律5_卡控標準讓目標線的攔截量與退貨率相當且對照線零誤判(run):
    target = run.roles.return_rate
    for c in run.candidates:
        assert c.cut_bad == pytest.approx(target, abs=0.005), c.column
        assert c.cut_ctrl_a == 0.0 and c.cut_ctrl_b == 0.0, f"{c.column} 誤判對照線"


def test_紀律6_三案套全廠的代價差距顯著(run):
    """三案在這三條產線上表現一樣,全廠代價才分得出高下。"""
    assert len(run.candidates) == 3
    assert set(c.column for c in run.candidates) == set(run.roles.candidates)
    assert run.cost_ratio > 10, f"代價倍數只有 {run.cost_ratio:.1f}"


def test_紀律7_時序形狀分出真訊號與固定偏移(run):
    """全廠代價分不出真訊號跟窄的那個假候選,分得出來的是時序形狀。"""
    answer = run.answer
    others = [c for c in run.candidates if c.column != answer.column]
    assert answer.delta_pct > 20, f"真訊號首末只有 {answer.delta_pct:.1f}%"
    assert all(abs(c.delta_pct) < 5 for c in others), \
        f"假候選也有趨勢: {[(c.column, c.delta_pct) for c in others]}"


def test_走完之後拿到的就是埋進去的那一項(run):
    assert run.answer.column == run.roles.true_column


def test_新增卡控標準有安全邊界但不誤判對照線(run):
    """剛好零連帶影響表示卡控標準訂得太乾淨,段二就沒有代價可以評估。"""
    assert run.answer.n_others > 0, "其他產線一件都沒超出"
    assert run.answer.n_others < run.answer.n_bad, "連帶影響不該超過目標線本身"


def test_現行出廠規則對此異常不具鑑別力(run):
    """故事的前提:兩道篩是兩件獨立的事。

    第一道在廠內 —— 現行 8 條規則攔得到偶發不良,各產線攔到的量都差不多,
    所以看不出 L008 有問題。第二道在客戶端 —— 那裡才看得出來,
    但那時貨已經出去了。良率不等於 1 減退貨率。
    """
    assert run.rule_summary["n_rules"] == 8
    assert run.rule_summary["result"]["fail"] > 0, "規則一件都沒攔到,那不是「卡得鬆」是「沒接上」"

    yields = run.line_yields
    bad = run.roles.bad
    others = sorted(v for m, v in yields.items() if m != bad)
    mid = others[len(others) // 2]
    assert abs(yields[bad] - mid) < 0.002,         f"目標線的出廠良率 {yields[bad]:.4f} 跟其他產線 {mid:.4f} 差太多,一眼就看得出來"

    rates = run.return_rates
    bg = sorted(v for m, v in rates.items() if m != bad)
    assert rates[bad] > bg[len(bg) // 2] * 20, "客戶退貨率沒有突出到看得出來"


def test_種子1的答案仍是sensor_B5門檻48點2():
    """換成每組抽產線與退貨率之後,種子 1 的資料逐位元不變 —— 標準題的答案不能動。"""
    from analysis.reference import solve
    ref = solve(Config(seed=1), with_charts=False)
    assert ref.answer.column == "sensor_B5"
    assert round(ref.answer.threshold, 1) == 48.2
