"""環境守門。

這支測試不驗程式,驗的是「跑這份程式的環境跟驗過的是不是同一套」。

會有這支測試,是因為實際踩到過:requirements.txt 只寫 `pandas>=2`,
本機裝到 2.3.3、容器裝到 3.0.5,於是同一份程式在容器裡才炸 ——
pandas 3 的 to_numpy() 回唯讀陣列,domain/rules.py 的
`breach &= ~missing` 拋 ValueError,而且被工具層的 _guard 吃掉,
畫面上只看到一句看不出原因的錯誤訊息。

放寬上限之前,先讓整份測試在新版底下全綠。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def _major(version: str) -> int:
    return int(version.split(".")[0])


def test_pandas_major_is_pinned():
    assert _major(pd.__version__) == 2, (
        f"這份程式是在 pandas 2 底下驗過的,目前是 {pd.__version__}。\n"
        "pandas 3 的 to_numpy() 回唯讀陣列,domain/rules.py 的原地位元運算會炸。\n"
        "要升版就先在新版底下把整份測試跑綠,再放寬 requirements.txt 的上限。"
    )


def test_numpy_major_is_pinned():
    assert _major(np.__version__) == 2, (
        f"這份程式是在 numpy 2 底下驗過的,目前是 {np.__version__}。"
    )


@pytest.mark.parametrize("column", ["sensor_K3", "sensor_A1"])
def test_rules_run_on_the_real_frame(column: str):
    """真的跑一次規則。上面兩支釘版本,這支確認在這個版本下真的跑得動。"""
    from domain.rules import apply_rules, compute_limits
    from domain.schema import LINE_COL
    from domain.synth import BAD, GOOD_A, GOOD_B, Config, generate

    data, _ = generate(Config(n_lines=12, n_parts=20))
    reference = data[~data[LINE_COL].isin([BAD, GOOD_A, GOOD_B])]
    result = apply_rules(data, compute_limits(reference))

    assert column in data.columns
    assert result["n_pass"] + result["n_fail"] + result["n_undetermined"] == len(data)
