"""解題軌跡與解題範例 — 入庫用的東西。

軌跡由程式從逐字紀錄抽出:做了什麼、看到哪個關鍵數字、誰說了什麼。工具回傳本體不放
(一次 compare_groups 就近 2 萬字),被使用者糾正的地方一定要留著 —— 那才是經驗。
"""
from orchestrator import record as rec

QUESTION = "L008 退貨率 4%,L004、L006 是 0。找出收緊哪一個 Sensor 量測參數的卡控標準。"


def _record() -> str:
    w = rec.MemoryRecordWriter("fake", "fake-1")

    def call(tool, args, result=None):
        w.add(rec.TOOL_CALL, args, tool=tool)
        if result is not None:
            w.add(rec.TOOL_RESULT, result, tool=tool)

    w.add(rec.USER, QUESTION)
    call("load_dataset", {"lines": ["L008"]}, {"handle": "ds002", "n_lines": 1, "n_rows": 3000})
    call("load_dataset", {"lines": ["L004"]}, {"handle": "ds003", "n_lines": 1, "n_rows": 3000})
    call("compare_groups", {"handle_good": "ds003", "handle_bad": "ds002"},
         {"rows": [{"column": "sensor_H3", "available": True, "ratio": 0.83,
                    "u_good_x_median": 10.5, "median_good": 0.2, "secret_body": "不該出現"}]})
    call("submit_candidates", {"candidates": ["S 站 sensor_S2"],
                               "note": "\\u6392\\u9664 H \\u7ad9"})     # 模型寫成跳脫字元
    call("reviewing", {"pass": True})
    w.add(rec.ASSISTANT, "候選:S 站 sensor_S2。以上候選要照這樣做門檻評估嗎?")
    w.add(rec.USER, "太少了, 至少要3個候選")
    call("evaluate_threshold",
         {"handle": "ds001", "column": "sensor_B5", "direction": "upper",
          "target_line": "L008", "target_rate": 0.04},
         {"target": {"line": "L008", "rate": 0.04, "threshold": 48.2},
          "results": [{"threshold": 48.2, "overall_cut_rate": 0.0033,
                       "focus_lines": {"L008": 0.0407, "L004": 0.0},
                       "n_lines_with_any_cut": 6}]})
    call("time_profile", {"handle": "ds002", "column": "sensor_B5"},
         {"per_line": {"L008": {"delta_pct_first_to_last": 37.245}}})
    call("finish", {"summary": "B5"})
    call("reviewing", {"pass": False, "comment": "少了全廠代價"})
    w.add(rec.ASSISTANT, "## 結論\n最後那份報告")
    w.add(rec.USER, "為什麼不是 K1?")                            # 下一題
    call("load_dataset", {}, {"handle": "ds009", "n_lines": 20, "n_rows": 60000})
    return w.text()


def test_軌跡把識別碼換成產線_還原跳脫字元_不放回傳本體():
    out = rec.trajectory(_record(), QUESTION)
    assert "handle_good=L004、handle_bad=L008" in out
    assert "ds003" not in out and "ds002" not in out
    assert "排除 H 站" in out and "\\u6392" not in out
    assert "secret_body" not in out and "不該出現" not in out
    assert "sensor_H3(比值 0.83、u 倍數 10.5)" in out


def test_軌跡留著被糾正的地方與每一步的關鍵數字():
    out = rec.trajectory(_record(), QUESTION)
    assert "【使用者】太少了, 至少要3個候選" in out
    assert "依 L008 攔 4% 算出門檻" in out and "全廠 0.33%、6 條產線" in out
    assert "L008 首末變化 +37.2%" in out
    assert "【審核】退回:少了全廠代價" in out


def test_軌跡只取這一題_停在交出結論_不含最後的報告():
    out = rec.trajectory(_record(), QUESTION)
    assert out.startswith("【使用者】" + QUESTION)
    assert "【交出結論】" in out
    assert "最後那份報告" not in out
    assert "為什麼不是 K1" not in out and "60000" not in out


def test_舊紀錄沒有新欄位也抽得出來():
    """u 倍數、首末變化百分比是後來才加的;舊紀錄要退回能顯示的東西,不能整個掛掉。"""
    w = rec.MemoryRecordWriter("fake", "fake-1")
    w.add(rec.USER, QUESTION)
    w.add(rec.TOOL_CALL, {"handle": "ds001", "column": "sensor_K3"}, tool="time_profile")
    w.add(rec.TOOL_RESULT, {"per_line": {"C7": {"delta_first_to_last": 1.5}}}, tool="time_profile")
    w.add(rec.TOOL_CALL, {"handle_good": "a", "handle_bad": "b"}, tool="compare_groups")
    w.add(rec.TOOL_RESULT, {"rows": [{"column": "sensor_P", "ratio": 0.4}]}, tool="compare_groups")
    out = rec.trajectory(w.text(), QUESTION)
    assert "C7 首末變化量 +1.5" in out and "sensor_P(比值 0.40)" in out
