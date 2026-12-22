"""L2 驗收 — 純函式:相同輸入相同輸出、缺資料行為明確、不 import 上層套件。"""
import ast
import pathlib
import numpy as np
import pandas as pd
import pytest

from compute.compare import compare_groups
from compute.dispersion import u_percent
from compute.profile import segment_profile
from compute.threshold import cut_rates

FORBIDDEN = {"anthropic", "openai", "langchain", "langgraph", "langchain_core",
             "streamlit", "requests", "httpx", "mcp", "domain"}


def test_L2不得import上層或外部套件():
    """§4 L2 驗收: 機器檢查。也不得 import domain —— 領域常數一律由呼叫端傳入。"""
    for path in pathlib.Path("compute").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
            for n in names:
                assert n.split(".")[0] not in FORBIDDEN, f"{path.name} imports {n}"


def test_u_percent_中位數為零時回無限大():
    assert u_percent([-1.0, 0.0, 1.0]) == float("inf")
    assert u_percent([2.0, 4.0, 6.0]) == pytest.approx((6 - 2) / (2 * 4))
    assert np.isnan(u_percent([np.nan, np.nan]))


def test_u_percent_忽略缺值():
    assert u_percent([2.0, np.nan, 4.0, 6.0]) == pytest.approx(0.5)


def test_compare_groups_排序與方向():
    good = pd.DataFrame({"x": [10.0] * 5, "y": [5.0] * 5})
    bad = pd.DataFrame({"x": [11.0] * 5, "y": [2.5] * 5})
    rows = compare_groups(good, bad, ["x", "y"])
    assert [r["column"] for r in rows] == ["y", "x"]      # y 比值 0.5 > x 比值 0.1
    assert rows[0]["direction"] == -1 and rows[1]["direction"] == 1


def test_compare_groups_缺欄位標記為不可用而非炸掉():
    rows = compare_groups(pd.DataFrame({"x": [1.0]}), pd.DataFrame({"x": [2.0]}), ["x", "zzz"])
    assert rows[-1] == {"column": "zzz", "available": False}


def test_compare_groups_相同輸入相同輸出():
    g = pd.DataFrame({"x": [1.0, 2.0, 3.0]})
    b = pd.DataFrame({"x": [2.0, 3.0, 4.0]})
    assert compare_groups(g, b, ["x"]) == compare_groups(g, b, ["x"])


def test_cut_rates_分組攔截率():
    df = pd.DataFrame({"m": ["a", "a", "b", "b"], "x": [1.0, 9.0, 1.0, 1.0]})
    out = cut_rates(df, "x", "upper", 5.0, "m")
    assert out["per_group"] == {"a": 0.5, "b": 0.0}
    assert out["overall"] == 0.25


def test_cut_rates_方向錯誤與欄位缺席都明確報錯():
    df = pd.DataFrame({"m": ["a"], "x": [1.0]})
    with pytest.raises(ValueError):
        cut_rates(df, "x", "sideways", 1.0, "m")
    with pytest.raises(KeyError):
        cut_rates(df, "nope", "upper", 1.0, "m")


def test_segment_profile_回事實不回判定():
    values = list(range(20))
    out = segment_profile(values, order=list(range(20)), n_segments=5, center=9.5)
    assert out["longest_rising_run"] == 4              # 5 段中位數遞增 -> 4 次上升
    assert out["longest_run_above_center"] == 2   # 中位數 1.5/5.5/9.5/13.5/17.5,只有末兩段高於 9.5
    assert out["delta_first_to_last"] == pytest.approx(16.0)
    assert set(out) == {"center", "n_segments", "segments",
                        "longest_rising_run", "longest_run_above_center",
                        "delta_first_to_last"}   # 沒有 verdict / anomaly / rule 之類的欄位


def test_segment_profile_依order重排而非依輸入順序():
    a = segment_profile([3.0, 1.0, 2.0], order=[2, 0, 1], n_segments=3, center=0.0)
    b = segment_profile([1.0, 2.0, 3.0], order=[0, 1, 2], n_segments=3, center=0.0)
    assert [s["median"] for s in a["segments"]] == [s["median"] for s in b["segments"]]
