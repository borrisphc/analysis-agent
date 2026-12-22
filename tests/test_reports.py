"""預算好的每組答案數字 —— image 裡就是這一份,所以這一份必須跟現場跑出來的一樣。

這支紅了代表 analysis/prebuilt/ 過期了,跑:
    python scripts/build_reports.py
"""
import json
from pathlib import Path

import pytest

from analysis.report import build_for_seed
from domain.seeds import SEEDS

PREBUILT = Path(__file__).resolve().parent.parent / "analysis" / "prebuilt"

def _dump(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


@pytest.fixture(scope="module")
def prebuilt():
    return {s: json.loads((PREBUILT / f"report_{s:03d}.json").read_text(encoding="utf-8"))
            for s in SEEDS}


def test_每一組種子都有預算好的報告(prebuilt):
    assert set(prebuilt) == set(SEEDS)
    index = json.loads((PREBUILT / "index.json").read_text(encoding="utf-8"))
    assert index["seeds"] == list(SEEDS)
    assert "answer" not in _dump(index), "索引裡不該帶答案"


def test_預算資料夾裡沒有多餘的檔案():
    """恰好白名單那幾份加 index,多一個少一個都算過期。

    換過白名單之後留下來的舊報告會進版控、進 image,而且讓人以為那些種子
    還是活的。跑 scripts/build_reports.py 會清掉。
    """
    want = {f"report_{s:03d}.json" for s in SEEDS} | {"index.json"}
    have = {p.name for p in PREBUILT.glob("*.json")}
    assert have == want, f"多出來 {sorted(have - want)}；缺了 {sorted(want - have)}"


@pytest.mark.parametrize("seed", SEEDS)
def test_預算的內容與現場跑出來的逐字相同(prebuilt, seed):
    """畫面讀預算,分析工具頁現場跑。兩邊飄開的話畫面會自相矛盾。"""
    assert _dump(prebuilt[seed]) == _dump(build_for_seed(seed).to_dict())


def test_每一組的數字都不一樣(prebuilt):
    """換一組資料,答案要跟著動。「數字真的會動」由 test_seeds 那支逐欄看。"""
    answers = {r["answer_column"] for r in prebuilt.values()}
    assert len(answers) == len(prebuilt), "有兩組的答案一樣,按了按鈕等於沒換"


def test_圖資料齊全而且是那六個工具產出的形狀(prebuilt):
    for seed, report in prebuilt.items():
        ch = report["charts"]
        assert len(ch["ranking"]) == 10, "段一畫前 10 站"
        assert len({r["station"] for r in ch["ranking"]}) == 10, "同站出現兩次"
        assert sum(1 for r in ch["ranking"] if r["is_answer"]) == 1
        assert len(ch["cdf"]) == 20 and all(len(v) > 20 for v in ch["cdf"].values())
        assert ch["target"] in ch["cdf"] and all(c in ch["cdf"] for c in ch["controls"])
        assert len(ch["candidates"]) == 3
        assert sum(1 for c in ch["candidates"] if c["is_answer"]) == 1
        assert all(len(c["segments"]) == 10 for c in ch["candidates"])
        assert len(ch["station_profiles"]) == 6
        assert set(ch["station_profiles"]) == set(ch["station_columns"])


def test_兩道篩的良率疊得起來(prebuilt):
    """良率不等於 1 減退貨率,也不是兩道篩相乘 —— 是聯集。

    這支擋的是「相乘」「相加」「重疊沒扣掉」這幾種寫法:
    多套一道篩只會讓良率更低,不會更高,而且不可能低到負的。
    """
    for seed, report in prebuilt.items():
        ch = report["charts"]
        before, after = ch["line_yields"], ch["line_yields_after"]
        assert set(before) == set(after) and len(before) == 20
        for m in before:
            assert 0.0 < after[m] <= before[m] + 1e-9,                 f"seed {seed} {m}: 套了新增卡控標準之後良率變高了"
            assert before[m] < 1.0, f"seed {seed} {m}: 現行檢驗一件都沒攔到"
        # 目標線的額外損失要明顯大於其他產線 —— 不然這張圖沒有訊息
        target = ch["target"]
        extra = {m: before[m] - after[m] for m in before}
        assert extra[target] == max(extra.values())
        others = sorted(v for m, v in extra.items() if m != target)
        assert extra[target] > others[-1], f"seed {seed}: 目標線的額外損失沒有突出"


def test_卡控標準在目標線是尾端在其他產線更尾端(prebuilt):
    """段二圖說宣稱的那件事,資料要撐得住。"""
    for seed, report in prebuilt.items():
        ch = report["charts"]
        target = ch["pct_at_limit"][ch["target"]]
        others = [v for m, v in ch["pct_at_limit"].items() if m != ch["target"]]
        assert min(others) > target, f"seed {seed}: 卡控標準在其他產線比目標線更前面"
        for ctrl in ch["controls"]:
            assert ch["pct_at_limit"][ctrl] >= 99.995, f"seed {seed}: 對照線被誤判"
