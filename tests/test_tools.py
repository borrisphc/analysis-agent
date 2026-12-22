"""L3 驗收 — 對模型的契約。

§4 L3: 參數與回傳塞得進一則聊天訊息、回傳不含資料本體、錯誤不拋例外。
外加貫穿原則: 回傳不含判定。
"""
import json
import pytest

from domain.synth import BAD, GOOD_A, GOOD_B, Config, TRUE_COLUMN
from tools.interface import Analysis

MAX_MESSAGE_BYTES = 20_000
VERDICT_WORDS = {"verdict", "excluded", "exclude", "best", "recommended", "anomaly",
                 "violation", "rule_fired", "is_anomalous", "conclusion", "判定",
                 "已排除", "建議採用", "異常判定"}


@pytest.fixture(scope="module")
def api():
    return Analysis(Config(n_lines=40, n_parts=200))


def _blob(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _all_calls(api):
    root = api.load_dataset()
    good = api.load_dataset(lines=[GOOD_A])
    bad = api.load_dataset(lines=[BAD])
    return {
        "load_dataset": root,
        "load_dataset(lines)": bad,
        "filter_dataset": api.filter_dataset(root["handle"], TRUE_COLUMN, ">", 0.0),
        "describe_columns": api.describe_columns(root["handle"]),
        # 用預設值,否則「塞得進一則訊息」那條守衛測到的不是實際會發生的大小
        "compare_groups": api.compare_groups(good["handle"], bad["handle"]),
        "evaluate_threshold": api.evaluate_threshold(
            root["handle"], TRUE_COLUMN, "upper", [10.0, 20.0, 30.0]),
        "time_profile": api.time_profile(
            root["handle"], TRUE_COLUMN, n_segments=10, lines=[BAD, GOOD_A, GOOD_B]),
    }


def test_每個工具的回傳都塞得進一則訊息(api):
    for name, out in _all_calls(api).items():
        assert len(_blob(out)) < MAX_MESSAGE_BYTES, f"{name} 回傳過大"


def test_回傳不含資料本體(api):
    """母資料有數千列。任何長度接近列數的陣列都代表資料漏出去了。"""
    def walk(node, path=""):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            assert len(node) <= 130, f"{path} 長度 {len(node)},疑似資料本體"
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
    for name, out in _all_calls(api).items():
        walk(out, name)


def test_回傳不含判定(api):
    for name, out in _all_calls(api).items():
        blob = _blob(out).lower()
        for word in VERDICT_WORDS:
            assert word.lower() not in blob, f"{name} 回傳含判定字眼 {word}"


def test_錯誤一律回可讀文字不拋例外(api):
    root = api.load_dataset()["handle"]
    bad_calls = [
        api.load_dataset(lines=["不存在的產線"]),
        api.filter_dataset(root, "sensor_ZZZ", ">", 1.0),
        api.filter_dataset(root, TRUE_COLUMN, "~~", 1.0),
        api.filter_dataset("ds999", TRUE_COLUMN, ">", 1.0),
        api.describe_columns(root, columns=["nope"]),
        api.compare_groups("ds999", "ds998"),
        api.evaluate_threshold(root, "sensor_ZZZ", "upper", [1.0]),
        api.evaluate_threshold(root, TRUE_COLUMN, "sideways", [1.0]),
        api.time_profile(root, TRUE_COLUMN),   # 未指定產線且超過 5 條
    ]
    for out in bad_calls:
        assert "error" in out and "hint" in out
        assert isinstance(out["error"], str) and out["error"]
        assert isinstance(out["hint"], str) and out["hint"]


def test_衍生識別碼不複製母資料(api):
    root = api.load_dataset()["handle"]
    child = api.filter_dataset(root, TRUE_COLUMN, ">", 0.0)["handle"]
    assert api.store.nbytes(child) < api.store.nbytes(root) / 100


def test_坑2_無法判定是獨立的第三種狀態(api):
    out = api.load_dataset()
    assert set(out["檢驗結果"]) == {"pass", "fail", "undetermined"}
    assert sum(out["檢驗結果"].values()) == out["n_rows"]
    for rule_id, status in out["rule_status"].items():
        assert "in_effect" in status, f"{rule_id} 沒有標記規則是否生效"


def test_退貨率只有產線層級(api):
    """給了逐件標籤,整題退化成監督式特徵選擇,多步驟紀律全部不需要。"""
    out = api.load_dataset()
    rates = out["客戶退貨率"]
    from domain.synth import roles_for
    assert rates[BAD] == pytest.approx(roles_for(Config()).return_rate)
    others = [v for k, v in rates.items() if k != BAD]
    assert others and max(others) < rates[BAD] / 5, "目標線要明顯高於背景"
    # 資料本身就沒有退貨欄位,不是靠工具過濾掉的
    frame = api.store.get(out["handle"])
    assert not [c for c in frame.columns
                if not c.startswith("sensor_") and c not in ("line", "part_idx")]


# --- code review 補的回歸測試: 兩個「不報錯但靜默算錯」的洞 ---

def test_time_profile_baseline打錯字要報錯而不是回nan中心線(api):
    """舊寫法會把打錯的字當成產線代號、篩出空集合、中心線變 nan,
    然後所有跟中心線的比較都是 False —— 看起來成功,實際全錯。"""
    root = api.load_dataset()["handle"]
    for bad_baseline in ("self-early", "PLANT", "全廠", ""):
        out = api.time_profile(root, TRUE_COLUMN, baseline=bad_baseline, lines=[BAD])
        assert "error" in out, f"{bad_baseline!r} 應該報錯,實際 {out}"


def test_time_profile_合法的產線當基準線仍可用(api):
    root = api.load_dataset()["handle"]
    out = api.time_profile(root, TRUE_COLUMN, baseline=f"{GOOD_A},{GOOD_B}", lines=[BAD])
    prof = out["per_line"][BAD]
    assert "error" not in prof
    assert prof["center"] == prof["center"]          # 不是 nan
    assert GOOD_A in prof["baseline_source"]


def test_time_profile_段數超過列數要報錯而不是回nan(api):
    root = api.load_dataset(lines=[BAD])["handle"]
    n_rows = len(api.store.get(root))
    out = api.time_profile(root, TRUE_COLUMN, n_segments=n_rows + 10, lines=[BAD])
    assert "error" in out["per_line"][BAD]
    assert "error" in api.time_profile(root, TRUE_COLUMN, n_segments=1, lines=[BAD])


def test_產線數不足時明確報錯(api):
    from domain.synth import Config
    with pytest.raises(ValueError):
        Analysis(Config(n_lines=5, n_parts=50))


def test_compare_groups的預設要涵蓋到真訊號的排名(api):
    """上一次實跑失敗的根因:預設 top_n=30,真訊號排在 32/36,答案根本沒被回傳過。"""
    from domain.synth import TRUE_COLUMN, GOOD_A, GOOD_B
    full = Analysis()          # 用完整資料量,排名才跟實際一致
    bad = full.load_dataset(lines=[BAD])["handle"]
    for good in (GOOD_A, GOOD_B):
        g = full.load_dataset(lines=[good])["handle"]
        out = full.compare_groups(g, bad)               # 預設值
        cols = [r["column"] for r in out["rows"]]
        assert TRUE_COLUMN in cols, f"{good} 組的預設回傳沒涵蓋到真訊號"
        assert len(_blob(out)) < MAX_MESSAGE_BYTES, "涵蓋到了但塞不進一則訊息"


def test_evaluate_threshold要攔的產線不在這份資料裡就報錯(api):
    """上一次實跑失敗的根因:用只含問題產線的識別碼去算對照組誤攔率。

    對照組不在那份資料裡,分母是零,舊版回 0.0。模型把它讀成「沒誤攔」,
    整份報告的核心論據就建立在一條不存在的產線上。
    """
    only_bad = api.load_dataset(lines=[BAD])["handle"]
    out = api.evaluate_threshold(only_bad, TRUE_COLUMN, "upper", [10.0],
                                 lines=[GOOD_A, GOOD_B, BAD])
    assert "error" in out, "沒有這條產線的資料,不能回攔截率"
    assert GOOD_A in out["error"] and GOOD_B in out["error"]
    assert BAD not in out["error"], "有資料的那條不該被列成缺少"


def test_evaluate_threshold有資料但沒攔到還是要回零(api):
    """跟上一條成對:0 本身沒有錯,錯的是分母為零時也回 0。"""
    root = api.load_dataset()["handle"]
    high = float(api.store.get(root)[TRUE_COLUMN].max()) + 1.0
    out = api.evaluate_threshold(root, TRUE_COLUMN, "upper", [high], lines=[GOOD_A])
    assert "error" not in out
    assert out["results"][0]["focus_lines"][GOOD_A] == 0.0


def test_evaluate_threshold省略lines時只列這份資料真的有的產線(api):
    only_bad = api.load_dataset(lines=[BAD])["handle"]
    out = api.evaluate_threshold(only_bad, TRUE_COLUMN, "upper", [10.0])
    assert "error" not in out
    assert set(out["results"][0]["focus_lines"]) == {BAD}


def test_compare_groups附上u_percent的參照值而且放在rows前面(api):
    root = api.load_dataset()["handle"]
    out = api.compare_groups(api.load_dataset(lines=[GOOD_A])["handle"],
                             api.load_dataset(lines=[BAD])["handle"])
    keys = list(out)
    assert keys.index("u_percent_reference") < keys.index("rows"), \
        "證據摘要會截斷,參照值要在 rows 前面才看得到"
    assert out["u_percent_reference"]["median_u_good"] > 0
    row = out["rows"][0]
    assert "u_good_x_median" in row and "u_bad_x_median" in row


def test_compare_groups的倍數分得出上次被判成正常的那一站():
    """上一次實跑:H 站 u_percent 是多數參數的 10 倍,模型判成「正常範圍」。
    倍數算好之後,不穩的站跟真訊號在數字上一眼分得開。"""
    full = Analysis()
    out = full.compare_groups(full.load_dataset(lines=[GOOD_A])["handle"],
                              full.load_dataset(lines=[BAD])["handle"])
    x = {r["column"]: r["u_good_x_median"] for r in out["rows"] if r.get("available")}
    assert min(v for c, v in x.items() if c.startswith("sensor_H")) > 5
    assert x[TRUE_COLUMN] < 2


def test_兩次比較的真訊號都在模型看得到的回傳裡():
    """真訊號在其中一次比較排第 19。證據若只留前 4000 字,它剛好被切掉,
    模型無從確認它兩次同向。所以工具回傳完整接回對話 —— 這裡守的是回傳本身涵蓋得到它。"""
    from orchestrator import record as rec
    full = Analysis()
    bad = full.load_dataset(lines=[BAD])["handle"]
    for good_line in (GOOD_A, GOOD_B):
        out = full.compare_groups(full.load_dataset(lines=[good_line])["handle"], bad)
        seen = rec._as_json(out)          # tools 節點接回對話的就是這一份,不截斷
        assert TRUE_COLUMN in seen, f"{good_line} 那次比較的回傳沒涵蓋到真訊號"
        assert "u_percent_reference" in seen


# ── 照骨架的步驟,只看工具回傳,20 組資料都要指到正確答案 ──────────────────

def test_依目標比例找門檻_跟標準解一字不差_而且照骨架挑得到答案():
    """骨架只寫方法、不寫任何一組資料的數字。這裡驗證:只要照骨架的步驟、
    只看工具回傳(target_line + target_rate 的門檻與代價、首末變化百分比),
    每一組資料都會指到正確答案。剩下的風險只在模型有沒有照步驟做。"""
    import pytest
    from analysis.reference import solve
    from domain.seeds import SEEDS
    from domain.synth import Config as SynthConfig, roles_for

    for seed in SEEDS:
        cfg = SynthConfig(seed=seed)
        ref = solve(cfg, with_charts=False)
        api = Analysis(cfg)
        bad = ref.roles.bad
        root = api.load_dataset()["handle"]
        only_bad = api.load_dataset(lines=[bad])["handle"]

        seen = {}
        for cand in ref.candidates:
            scored = api.evaluate_threshold(root, cand.column, "upper",
                                            target_line=bad,
                                            target_rate=roles_for(cfg).return_rate)
            assert scored["target"]["threshold"] == cand.threshold, f"種子 {seed} {cand.column}"
            prof = api.time_profile(only_bad, cand.column, n_segments=10,
                                    baseline="self_early", lines=[bad])["per_line"][bad]
            seen[cand.column] = prof["delta_pct_first_to_last"]
            assert seen[cand.column] == pytest.approx(cand.delta_pct)

        picked = max(seen, key=seen.get)          # 骨架的最後一步:首末變化最大的那個
        truth = roles_for(cfg).true_column
        assert picked == truth, f"種子 {seed} 照骨架挑到 {picked},答案是 {truth}"


def test_evaluate_threshold的目標參數要一起給而且目標產線要在資料裡(api):
    root = api.load_dataset()["handle"]
    only_bad = api.load_dataset(lines=[BAD])["handle"]
    assert "error" in api.evaluate_threshold(root, TRUE_COLUMN, "upper", target_line=BAD)
    assert "error" in api.evaluate_threshold(root, TRUE_COLUMN, "upper",
                                             target_line=BAD, target_rate=4)
    assert "error" in api.evaluate_threshold(only_bad, TRUE_COLUMN, "upper",
                                             target_line=GOOD_A, target_rate=0.04)
    assert "error" in api.evaluate_threshold(root, TRUE_COLUMN, "upper")   # 兩種給法都沒給


def test_evaluate_threshold不帶目標參數時跟原本一樣(api):
    root = api.load_dataset()["handle"]
    out = api.evaluate_threshold(root, TRUE_COLUMN, "upper", [10.0, 20.0])
    assert "target" not in out
    assert [r["threshold"] for r in out["results"]] == [10.0, 20.0]
