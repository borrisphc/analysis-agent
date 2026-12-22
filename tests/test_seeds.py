"""白名單驗收 —— 每一組上線用的種子都要通過那 12 條。

「產生新的模擬資料」只從這份清單挑,執行期不再守門。
所以這支紅了就等於使用者按下按鈕會拿到一份壞掉的題目。
"""
import pytest

from analysis.acceptance import CRITERIA, check
from domain.seeds import SEEDS, coerce, next_seed


@pytest.fixture(scope="module")
def results():
    return [check(s) for s in SEEDS]


def test_白名單有二十組且答案各不相同(results):
    assert len(SEEDS) == 20 == len(set(SEEDS))
    answers = [r["answer"] for r in results]
    assert len(set(answers)) == len(answers), "有兩組種子的答案一樣,按了按鈕等於沒換"


@pytest.mark.parametrize("criterion", list(CRITERIA))
def test_每一組都通過(results, criterion):
    bad = [(r["seed"], r["answer"]) for r in results if criterion in r["failed"]]
    assert not bad, f"「{criterion}」({CRITERIA[criterion]}) 不通過: {bad}"


def test_每一組的數字都不一樣(results):
    """換一組資料,報告上的數字要跟著動 —— 不然按鈕看起來像壞的。"""
    for key in ("threshold", "n_others", "loss_pct", "delta"):
        values = {r[key] for r in results}
        assert len(values) > len(results) * 0.7, f"{key} 只有 {len(values)} 種變化"


def test_使用者送上來的種子不照單全收():
    assert coerce(SEEDS[3]) == SEEDS[3]
    for junk in (None, "x", -1, 999999, 3.5, [1]):
        assert coerce(junk) in SEEDS


def test_換一組不會換到同一組():
    for s in SEEDS:
        assert next_seed(s) != s


def test_預設種子在白名單裡():
    """Analysis() 不帶參數造出來的世界必須是驗過的那一組。

    不然 MCP 外殼會跟 HTTP 外殼看到不同的答案,
    而且兩個外殼各自都跑得起來,沒有人會發現。
    """
    from domain.synth import Config
    assert Config().seed in SEEDS
    from domain.seeds import DEFAULT_SEED
    assert Config().seed == DEFAULT_SEED
