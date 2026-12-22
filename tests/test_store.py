"""L3 驗收 — 衍生資料只存 mask;換掉落點不需改介面。"""
import numpy as np
import pandas as pd
import pytest

from tools.store import Store


@pytest.fixture
def store_with_data():
    rng = np.random.default_rng(0)
    # 用實際形狀:多欄寬表。兩欄的窄表量不出 mask 的優勢,也不是真實用法。
    df = pd.DataFrame({f"c{i}": rng.normal(size=10000) for i in range(50)})
    df.insert(0, "m", ["a"] * 5000 + ["b"] * 5000)
    s = Store()
    return s, s.put(df, "root")


def test_衍生資料的記憶體佔用相對母資料可忽略(store_with_data):
    s, root = store_with_data
    child = s.derive(root, (s.get(root)["m"] == "a").to_numpy(), "只留 a")
    assert s.nbytes(child) < s.nbytes(root) / 100


def test_衍生的衍生仍指回同一份母資料(store_with_data):
    s, root = store_with_data
    a = s.derive(root, (s.get(root)["m"] == "a").to_numpy(), "a")
    small = s.derive(a, (s.get(a)["c0"] > 0).to_numpy(), "a 且 x>0")
    got = s.get(small)
    assert (got["m"] == "a").all() and (got["c0"] > 0).all()
    assert len(got) == int(((s.get(root)["m"] == "a") & (s.get(root)["c0"] > 0)).sum())


def test_未知識別碼回KeyError(store_with_data):
    s, _ = store_with_data
    with pytest.raises(KeyError):
        s.get("nope")
