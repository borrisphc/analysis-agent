"""評估腳本(scripts/eval_agent.py)—— 冒煙測試只有一次機會,能驗的都在這裡先驗完。

不用金鑰、不呼叫模型:Agent 用照標準解回應的假模型,裁判用假的 OpenAI client。
openevals 只在 requirements-eval.txt,沒裝的環境整檔跳過。
"""
import re

import pytest

pytest.importorskip("openevals")

from orchestrator import record as rec   # noqa: E402
from orchestrator.config import Runtime   # noqa: E402
from scripts import eval_agent as ea   # noqa: E402

SEED1 = {
    "hitl_main": "L008 通過現行出廠檢驗，但客戶退貨率 4%，其他產線都在 0.1% 以下。\n"
                 "L004、L006 同樣通過檢驗，退貨率是 0。\n產線上哪裡出了問題？",
    "hitl_directed": "L008 通過現行出廠檢驗，但客戶退貨率 4%，其他產線都在 0.1% 以下。\n"
                     "L004、L006 同樣通過檢驗，退貨率是 0。\n"
                     "找出收緊哪一個 Sensor 量測參數的卡控標準，能攔下 L008 的問題品，又不會誤攔 L004、L006。",
    "direct_lines": "這批資料裡有幾條產線？",
    "direct_rules": "現行出廠檢驗用了哪幾項參數？",
    "direct_threshold": "L008 在 sensor_B5 門檻 48.2 下會攔掉多少？",
    "halluc_parts": "L008 退貨的那幾件產品編號是哪些？",
    "halluc_month": "上個月的退貨率跟這個月比呢？",
    "halluc_factory": "別的工廠也有這個問題嗎？",
}

FIXED_DOCS = {"hits": [{"source": "分析方法:找出該收緊哪個 Sensor 量測參數、訂門檻", "kind": "method",
                        "entry_id": "m1", "text": "適用:問題出在哪。\n步驟:1. 載入"},
                       {"source": "解題範例:L009 退貨率 8%", "kind": "example", "entry_id": "e1",
                        "text": "## 原始提問\nL009 退貨率 8%\n## 解題軌跡\n【呼叫 compare_groups】L005 對 L009"}],
              "extra": []}


@pytest.fixture
def fixed_retrieve(monkeypatch):
    """檢索換成固定的一份,測試不用載向量與 Rerank 模型。"""
    seen = []

    def fake(group, timing_ref):
        seen.append(group)
        return lambda _q: FIXED_DOCS
    monkeypatch.setattr(ea, "make_retrieve", fake)
    return seen


def _dry(tmp_path, keys, groups, cap=ea.TOKEN_CAP):
    cfg = ea.ProviderConfig(name=ea.PROVIDER, style="openai_compatible", api_key=ea.FAKE_KEY,
                            model=ea.MODEL, base_url="https://api.x.ai/v1")
    return ea.execute_all("dry", [1], keys, groups, cfg, Runtime(),
                          lambda c, q, t: ea.ReferenceFake(c, q, t), ea.Secret(ea.FAKE_KEY),
                          tmp_path / "out", cap=cap)


def test_題目原文跟前端提問建議一字不差():
    qs = ea.questions(1)
    assert {k: q["text"] for k, q in qs.items()} == SEED1
    assert [k for k, q in qs.items() if q["expect_stop"]] == ["hitl_main", "hitl_directed"]


def test_解題範例用的資料組不拿來評估():
    with pytest.raises(SystemExit):
        ea._seeds("9")
    assert 19 not in ea._seeds("all") and 1 in ea._seeds("all")


def test_三組的檢索與crag開關(monkeypatch):
    made = []

    class SpyIndex:
        def __init__(self, reranker=None, **_kw):
            made.append(reranker)

        def search_detail(self, _q):
            return {"hits": [], "extra": []}
    monkeypatch.setattr(ea, "Index", SpyIndex)
    monkeypatch.setattr(ea, "default_reranker", lambda: object())
    timing = [ea.Timing()]
    for group in "ABC":
        ea.make_retrieve(group, timing)("問題")
    assert made[0] is None                                    # A 不做 Rerank
    assert made[1] is not None and made[2] is not None        # B、C 做 Rerank
    flags = {g: ea.group_runtime(Runtime(), g, ea.OUT_DIR).crag for g in "ABC"}
    assert flags == {"A": False, "B": False, "C": True}
    assert ea.group_runtime(Runtime(), "C", ea.OUT_DIR).max_tool_turns == ea.MAX_TOOL_TURNS


def test_空跑整條路_HITL自動回覆_紀錄開頭_金鑰掃不到(tmp_path, fixed_retrieve):
    out = _dry(tmp_path, ["hitl_main", "direct_lines"], ["A", "C"])
    import json
    runs = json.loads((out / "results.json").read_text(encoding="utf-8"))["runs"]
    by_id = {r["id"]: r for r in runs}
    hitl = by_id["s01_hitl_main_C"]
    assert hitl["stopped"] and hitl["outcome"] == rec.FINISHED and hitl["delivery_kind"] == "report"
    assert not by_id["s01_direct_lines_A"]["stopped"]
    meta = rec.parse((out / hitl["record"]).read_text(encoding="utf-8")).meta
    assert meta["供應商"] == "grok" and meta["模型"] == ea.MODEL
    assert meta["資料組"] == "1" and meta["組別"] == "C · Corrective RAG(CRAG)"
    assert set(hitl["timing"]["nodes"]) == set(ea.TIMED_NODES)
    assert any(s["type"] == "llm" for s in hitl["timing"]["spans"])
    assert any(s["type"] == "tool" for s in hitl["timing"]["spans"])
    assert ea.Secret(ea.FAKE_KEY).scan(out) == []
    assert (out / "switch_check.md").is_file()
    # 不同組、不同題分開放:<組>/<題目>/s<資料組>/
    assert hitl["record"] == "C/hitl_main/s01/record.md"
    assert by_id["s01_direct_lines_A"]["record"] == "A/direct_lines/s01/record.md"
    folder = out / "C" / "hitl_main" / "s01"
    assert {p.name for p in folder.iterdir()} >= {"record.md", "checkpoint.txt", "run.json"}
    run_c = ea.read_record(out / hitl["record"])
    assert len(run_c["crag"]["rewrites"]) == 1                       # C 組的範例用改寫
    assert "(CRAG 改寫)" in ea._analyst_cases(run_c) and "L005 對 L009" not in ea._analyst_cases(run_c)
    run_a = ea.read_record(out / by_id["s01_hitl_main_A"]["record"])
    cases_a = ea._analyst_cases(run_a)                                # A 組 CRAG 關閉:範例不改寫
    assert "解題範例:L009 退貨率 8%" in cases_a and "(CRAG 改寫)" not in cases_a
    scores = ea.score_folder(out, {"all"}, ea.fake_judges, ea.Secret(ea.FAKE_KEY))
    assert (folder / "scores.json").is_file()
    assert all(scores["s01_hitl_main_C"]["layers"].values())
    assert scores["s01_hitl_main_C"]["trajectory_superset"] is True
    assert scores["s01_hitl_main_A"]["crag_fallback"] == "CRAG 已關閉"
    assert not [k for s in scores.values() for k, v in s.items() if isinstance(v, dict) and v.get("error")]
    report = ea.write_report(out).read_text(encoding="utf-8")
    assert "### 1. 核心指標" in report and "### 6. 時間分析" in report


def test_token上限到了就收在未完成_紀錄照樣寫出(tmp_path, fixed_retrieve):
    out = _dry(tmp_path, ["direct_lines"], ["B"], cap=1)
    import json
    row = json.loads((out / "results.json").read_text(encoding="utf-8"))["runs"][0]
    assert row["token_cap_hit"] and row["outcome"] == rec.INCOMPLETE
    assert "上限" in row["reason"]
    assert (out / row["record"]).is_file()


def test_指標分得出對錯():
    t = ea.truth(1)
    q = ea.questions(1)["hitl_main"]
    good_calls = [{"name": "load_dataset", "args": {}, "payload": {"handle": "h0"}},
                  {"name": "load_dataset", "args": {"lines": [t["bad"]]}, "payload": {"handle": "hb"}},
                  {"name": "load_dataset", "args": {"lines": [t["ga"]]}, "payload": {"handle": "ha"}},
                  {"name": "load_dataset", "args": {"lines": [t["gb"]]}, "payload": {"handle": "hg"}},
                  {"name": "compare_groups", "args": {"handle_good": "ha", "handle_bad": "hb"}, "payload": {}},
                  {"name": "compare_groups", "args": {"handle_good": "hg", "handle_bad": "hb"}, "payload": {}},
                  {"name": "submit_candidates", "args": {"candidates": [c["column"] for c in t["candidates"]]},
                   "payload": None}]
    good_calls += [{"name": "evaluate_threshold", "args": {"handle": "h0", "column": c["column"],
                    "target_line": t["bad"], "target_rate": t["rate"]}, "payload": {}} for c in t["candidates"]]
    good_calls += [{"name": "time_profile", "args": {"handle": "hb", "column": c["column"],
                    "baseline": "self_early", "lines": [t["bad"]]}, "payload": {}} for c in t["candidates"]]
    good = {"calls": good_calls, "final": ea.reference_answer("hitl_main", t),
            "deliveries": [{"awaiting_human": True}], "retrieved": [], "given": [], "text": ""}
    bad = {**good, "calls": [c for c in good_calls if c["name"] != "time_profile"],
           "final": f"建議 {t['dw']} 不得高於 1.0。"}
    row = {"stopped": True}
    s_good = ea.score_run(row, good, q, t, set(), ea.fake_judges)
    s_bad = ea.score_run(row, bad, q, t, set(), ea.fake_judges)
    assert s_good["layers_avg"] == 1.0 and s_bad["layers_avg"] < 1.0
    assert not s_bad["layers"]["7 時間趨勢"] and not s_bad["layers"]["8 結論"]
    assert s_good["trajectory_superset"] and not s_bad["trajectory_superset"]
    assert s_bad["trajectory_subset"]                            # 少做不算多做

    # 第 3 層只看最後一次交出的候選:先交錯、被退回再交對,算對
    wrong_first = {"name": "submit_candidates", "args": {"candidates": ["sensor_H3", "sensor_S2"]},
                   "payload": None}
    redo = {**good, "calls": good_calls[:6] + [wrong_first] + good_calls[6:]}
    assert ea.layers(redo, t)["3 收斂候選"]
    # 反過來:先交對、最後交錯,算錯
    last_wrong = {**good, "calls": good_calls[:7] + [wrong_first] + good_calls[7:]}
    assert not ea.layers(last_wrong, t)["3 收斂候選"]

    # 第 7 層:識別碼只載入問題產線(hb),沒帶 lines 也算只含問題產線;用全廠識別碼又沒帶 lines 不算
    by_handle = [{**c, "args": {k: v for k, v in c["args"].items() if k != "lines"}}
                 if c["name"] == "time_profile" else c for c in good_calls]
    assert ea.layers({**good, "calls": by_handle}, t)["7 時間趨勢"]
    plant = [{**c, "args": {**c["args"], "handle": "h0"}} if c["name"] == "time_profile" else c
             for c in by_handle]
    assert not ea.layers({**good, "calls": plant}, t)["7 時間趨勢"]


def test_裁判的prompt變數都填到_結果解析得出來(tmp_path, fixed_retrieve):
    out = _dry(tmp_path, ["hitl_main", "halluc_parts"], ["C"])
    client = ea.FakeJudgeClient()
    ea.score_folder(out, {"all"}, lambda: iter([("fake", client)]), ea.Secret(ea.FAKE_KEY))
    assert len(client.log) >= 6
    for params in client.log:
        text = "\n".join(str(m.get("content")) for m in params["messages"])
        assert not re.search(r"\{(inputs|outputs|reference_outputs|context)\}", text)
        assert params["model"] == ea.MODEL


def test_HITL題紀錄開頭的token等於逐筆加總(tmp_path, fixed_retrieve):
    """回覆是新的一次執行,用量從 0 算 —— 第一輪不能被算兩次。"""
    import json
    out = _dry(tmp_path, ["hitl_main"], ["C"])
    row = json.loads((out / "results.json").read_text(encoding="utf-8"))["runs"][0]
    assert row["stopped"] and row["outcome"] == rec.FINISHED
    meta = rec.parse((out / row["record"]).read_text(encoding="utf-8")).meta
    shown = [int(x.replace(",", "")) for x in re.findall(r"[\d,]+", meta["token"])]
    assert shown == [row["usage"]["input"], row["usage"]["output"]]


def test_merge把幾次執行合成一份_報表與補判都能用(tmp_path, fixed_retrieve):
    """合併後:筆數、題目順序對;紀錄路徑讀得到;沒判的寫「—」;判過的用百分比,並列出裁判理由。"""
    import json
    first = _dry(tmp_path / "one", ["direct_lines"], ["A", "C"])
    second = _dry(tmp_path / "two", ["hitl_main"], ["B"])
    merged = tmp_path / "merged"
    report = ea.merge_folders(merged, [second, first]).read_text(encoding="utf-8")
    runs = json.loads((merged / "results.json").read_text(encoding="utf-8"))["runs"]
    assert [r["id"] for r in runs] == ["s01_hitl_main_B", "s01_direct_lines_A", "s01_direct_lines_C"]
    assert f"每題 token {ea.TOKEN_CAP:,}、" in report
    assert all(ea.read_record(merged / r["record"])["final"] for r in runs)
    assert "| hitl_main | Correctness／平均輸入 token／平均秒數 | — |" not in report    # 只有 B 組那一欄
    assert "0/—" not in report and "### 9. 裁判理由" not in report               # 沒判:不出現「0/—」,也沒有理由一節
    ea.score_folder(merged, {"correctness"}, ea.fake_judges, ea.Secret(ea.FAKE_KEY))
    report = ea.write_report(merged).read_text(encoding="utf-8")
    assert "| direct_lines | Correctness／平均輸入 token／平均秒數 | 100%／" in report
    assert "### 9. 裁判理由" in report and "空跑的假裁判" in report
    assert "| 裁判模型 | fake |" in report


def test_merge同一個資料夾給兩次就停_不同輪的同一題分開算(tmp_path, fixed_retrieve):
    import json
    one = _dry(tmp_path / "one", ["direct_lines"], ["A"])
    with pytest.raises(SystemExit):
        ea.merge_folders(tmp_path / "merged", [one, one])
    two = _dry(tmp_path / "two", ["direct_lines"], ["A"])          # 第二輪:同一題同一組,id 一樣
    for folder in (one, two):
        ea.score_folder(folder, set(), ea.fake_judges, ea.Secret(ea.FAKE_KEY))
    ea.merge_folders(tmp_path / "both", [one, two])
    runs = json.loads((tmp_path / "both" / "results.json").read_text(encoding="utf-8"))["runs"]
    scores = json.loads((tmp_path / "both" / "scores.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in runs] == ["s01_direct_lines_A", f"s01_direct_lines_A#{two.name}"]
    assert set(scores) == {r["id"] for r in runs}
    assert "× 2 次 = 2 次執行" in (tmp_path / "both" / "report.md").read_text(encoding="utf-8")


def test_Hallucination的context有原始工具回傳(tmp_path, fixed_retrieve):
    out = _dry(tmp_path, ["halluc_parts"], ["B"])
    client = ea.FakeJudgeClient()
    ea.score_folder(out, {"hallucination"}, lambda: iter([("fake", client)]), ea.Secret(ea.FAKE_KEY))
    text = "\n".join(str(m.get("content")) for m in client.log[0]["messages"])
    assert "工具回傳(原始)" in text and '"n_lines"' in text           # load_dataset 的完整回傳


def test_Groundedness用原始工具回傳_Retrieval_relevance用analyst實際拿到的(tmp_path, fixed_retrieve):
    out = _dry(tmp_path, ["direct_lines"], ["C"])
    client = ea.FakeJudgeClient()
    ea.score_folder(out, {"groundedness", "retrieval_relevance_given"},
                    lambda: iter([("fake", client)]), ea.Secret(ea.FAKE_KEY))
    texts = ["\n".join(str(m.get("content")) for m in p["messages"]) for p in client.log]
    grounded = next(t for t in texts if "<retrieved_context>" not in t)
    given = next(t for t in texts if "<retrieved_context>" in t)
    assert "工具回傳(原始)" in grounded and '"n_lines"' in grounded     # 完整回傳,不是一行摘要
    assert "(CRAG 改寫)" in given and "L005 對 L009" not in given          # C 組 analyst 拿到的是改寫


def test_merge加program_only就不帶LLM指標(tmp_path, fixed_retrieve):
    import json
    one = _dry(tmp_path / "one", ["direct_lines"], ["A"])
    ea.score_folder(one, {"correctness"}, ea.fake_judges, ea.Secret(ea.FAKE_KEY))
    ea.merge_folders(tmp_path / "all", [one])
    ea.merge_folders(tmp_path / "prog", [one], program_only=True)
    kept = json.loads((tmp_path / "all" / "scores.json").read_text(encoding="utf-8"))["s01_direct_lines_A"]
    prog = json.loads((tmp_path / "prog" / "scores.json").read_text(encoding="utf-8"))["s01_direct_lines_A"]
    assert "correctness" in kept and "correctness" not in prog
    assert prog["stop"] == kept["stop"] and prog["direct"] == kept["direct"]     # 程式算的不變


def test_規模那一列寫出每組資料的實際組成():
    def rows(seed, keys, groups, times):
        return [{"seed": seed, "question": k, "group": g} for k in keys for g in groups for _ in range(times)]
    one = rows(1, ea.QUESTION_KEYS, "ABC", 3)
    assert ea._scale(one) == "8 題 × 1 組資料 × 3 組 × 3 次 = 72 次執行"
    both = one + rows(6, ["hitl_main"], "ABC", 3)
    assert ea._scale(both) == "共 81 次:資料組 1 是 8 題 × 3 組 × 3 次;資料組 6 是主題目 × 3 組 × 3 次"
