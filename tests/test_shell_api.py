"""L5 HTTP 外殼。不需要金鑰 —— 需要金鑰的路徑只驗它擋得對不對。

這一層是無狀態的:伺服器不記得上一次發生什麼,狀態(oplog)跟著請求往返。
所以測試也要照那樣寫 —— 把上一次回傳的 oplog 帶回去,識別碼才會還在。
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from domain.synth import BAD, GOOD_A, GOOD_B, TRUE_COLUMN

from knowledge.embed import CACHE_DIR
from shells.api.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def call(_client, tool: str, oplog: list[dict] | None = None, seed=None, **args):
    """照 /api/chat 的做法跑一個工具:oplog 由瀏覽器送上來,照著重建識別碼,
    成功產生識別碼的操作才記進新的 oplog(同 orchestrator/nodes/tools.py)。回 (result, 新的 oplog)。"""
    from domain.seeds import DEFAULT_SEED
    from shells.api.deps import analysis_for
    from shells.api.session import HANDLE_MAKERS, clean_oplog, clean_seed
    log = clean_oplog(oplog)
    result = getattr(analysis_for(log, clean_seed(DEFAULT_SEED if seed is None else seed)), tool)(**args)
    if tool in HANDLE_MAKERS and "handle" in result:
        log = [*log, {"tool": tool, **args}]
    return result, log


# ── 常數與說明 ──────────────────────────────────────────────────────

def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and isinstance(body["rerank"], bool) and body["rerank_min_gb"] == 6


def test_schema_gives_the_frontend_what_it_needs(client):
    s = client.get("/api/schema").json()
    assert len(s["columns"]) == 120
    assert len(s["lines"]) == 20
    assert s["focus_lines"] == [BAD, GOOD_A, GOOD_B]
    assert ">" in s["operators"] and "!=" in s["operators"]
    assert {st["value"] for st in s["styles"]} == {"anthropic", "openai_compatible"}
    assert s["limits"]["time_profile_max_lines"] == 5


def test_doc_comes_from_the_domain_package(client):
    """說明頁的內容向 L1 取,不寫死在外殼 —— 換領域時說明要跟著換。"""
    from domain.prompts import SYSTEM_INSTRUCTION, TOOL_SPECS
    d = client.get("/api/doc").json()
    assert d["system_instruction"] == SYSTEM_INSTRUCTION
    assert [t["name"] for t in d["tools"]] == [t["name"] for t in TOOL_SPECS]


# ── 無狀態:沒有工作階段可以建立或銷毀 ──────────────────────────────

def test_no_session_endpoints():
    """伺服器不保管狀態,所以那三個端點應該不存在了。"""
    from shells.api.routes import provider
    paths = {getattr(r, "path", "") for r in provider.router.routes}
    assert paths == {"/models"}


def test_拿掉的路由不存在(client):
    """分析工具頁與入庫功能拿掉了:工具直通、知識庫新增與刪除都不該再開著。"""
    assert client.post("/api/tools/load_dataset", json={}).status_code in (404, 405)
    assert client.post("/api/knowledge", json={"text": "x"}).status_code in (404, 405)
    assert client.delete("/api/knowledge/whatever").status_code in (404, 405)


# ── 工具與 oplog(瀏覽器保管的操作紀錄)──────────────────────────────

def test_load_dataset_passthrough(client):
    r, log = call(client, "load_dataset", lines=None)
    assert log == [{"tool": "load_dataset", "lines": None}]
    assert r["n_rows"] == 60000 and r["n_lines"] == 20 and r["n_columns"] == 120
    assert set(r["檢驗結果"]) == {"pass", "fail", "undetermined"}
    assert BAD in r["客戶退貨率"]


def _bounds(client, log, handle, column):
    """門檻不寫死 —— 每一組模擬資料的值域都不同。"""
    d, log = call(client, "describe_columns", log, handle=handle, columns=[column])
    c = d["columns"][0]
    return c["median"], log


def test_filter_then_describe_uses_the_new_handle(client):
    root, log = call(client, "load_dataset")
    mid, log = _bounds(client, log, root["handle"], TRUE_COLUMN)
    f, log = call(client, "filter_dataset", log, handle=root["handle"],
                  column=TRUE_COLUMN, op=">", value=mid)
    assert f["from"] == root["handle"] and f["handle"] != root["handle"]
    assert 0 < f["n_rows"] < 60000
    d, _ = call(client, "describe_columns", log, handle=f["handle"],
                columns=[TRUE_COLUMN])
    assert d["n_rows"] == f["n_rows"]
    assert d["columns"][0]["min"] > mid


def test_state_survives_across_requests(client):
    """每個請求都是新的 Analysis。把 oplog 帶回去,識別碼就還在。"""
    root, log = call(client, "load_dataset")
    mid, log = _bounds(client, log, root["handle"], TRUE_COLUMN)
    top = mid * 1.2
    a, log = call(client, "filter_dataset", log, handle=root["handle"],
                  column=TRUE_COLUMN, op=">", value=mid)
    b, log = call(client, "filter_dataset", log, handle=a["handle"],
                  column=TRUE_COLUMN, op="<", value=top)
    again, _ = call(client, "describe_columns", log, handle=b["handle"],
                    columns=[TRUE_COLUMN])
    assert again["n_rows"] == b["n_rows"] > 0
    assert mid < again["columns"][0]["min"]
    assert again["columns"][0]["max"] < top


def test_without_the_oplog_the_handle_is_gone(client):
    """不帶 oplog 就等於一個全新的分頁 —— 別人的識別碼在這裡不存在。"""
    root, log = call(client, "load_dataset")
    made, log = call(client, "filter_dataset", log, handle=root["handle"],
                     column="sensor_K3", op=">", value=34)
    orphan, _ = call(client, "describe_columns", [], handle=made["handle"])
    assert "error" in orphan


def test_oplog_only_records_handle_makers(client):
    """純讀的工具不進 oplog —— 重跑它們只是浪費時間。"""
    root, log = call(client, "load_dataset")
    _, log = call(client, "describe_columns", log, handle=root["handle"],
                  columns=["sensor_K3"])
    _, log = call(client, "evaluate_threshold", log, handle=root["handle"],
                  column="sensor_K3", direction="upper", thresholds=[36])
    assert [step["tool"] for step in log] == ["load_dataset"]


def test_oplog_stays_small(client):
    """存的是「怎麼做的」不是遮罩。10 次操作要遠小於一份遮罩(10 KB)。"""
    root, log = call(client, "load_dataset")
    for i in range(10):
        _, log = call(client, "filter_dataset", log, handle=root["handle"],
                      column="sensor_K3", op=">", value=30 + i)
    assert len(log) == 11
    assert len(json.dumps(log)) < 2000


def test_a_broken_step_does_not_kill_the_request(client):
    """oplog 是使用者送上來的。裡面有壞東西時要還能回話,不能 500。"""
    bad = [{"tool": "filter_dataset", "handle": "沒這個", "column": "x",
            "op": ">", "value": 1},
           {"tool": "沒這個工具"},
           {"tool": "load_dataset", "lines": [BAD]}]
    r, _ = call(client, "load_dataset", bad)
    assert r["n_rows"] == 60000


def test_compare_and_threshold_and_profile(client):
    good, log = call(client, "load_dataset", lines=[GOOD_A])
    bad, log = call(client, "load_dataset", log, lines=[BAD])
    cmp_, log = call(client, "compare_groups", log, handle_good=good["handle"],
                     handle_bad=bad["handle"], top_n=5)
    assert cmp_["n_returned"] == 5 and cmp_["n_columns_compared"] == 120

    root, log = call(client, "load_dataset", log)
    th, log = call(client, "evaluate_threshold", log, handle=root["handle"],
                   column="sensor_K3", direction="upper", thresholds=[36, 38])
    rates = [x["overall_cut_rate"] for x in th["results"]]
    assert rates == sorted(rates, reverse=True)

    tp, _ = call(client, "time_profile", log, handle=root["handle"],
                 column=TRUE_COLUMN, lines=[BAD])
    assert BAD in tp["per_line"]


def test_tool_errors_are_readable_not_exceptions(client):
    """工具的契約是「不拋例外,回可讀文字」。HTTP 層不准把它變成 5xx。"""
    root, log = call(client, "load_dataset")
    r, _ = call(client, "time_profile", log, handle=root["handle"], column="sensor_K3")
    assert "error" in r and "hint" in r

    r, _ = call(client, "filter_dataset", log, handle=root["handle"],
                column="沒這欄", op=">", value=1)
    assert "error" in r


# ── 紀錄 ────────────────────────────────────────────────────────────

@pytest.fixture
def demo_dir(tmp_path, monkeypatch):
    """範例紀錄放在暫存資料夾,不依賴 demo_records/ 裡剛好有哪些檔案。"""
    import json as _json
    from orchestrator import record as rec
    from shells.api.routes import records as records_route
    w = rec.RecordWriter(tmp_path / "demo_one.md", "fake", "fake-1")
    w.record.meta["資料組"] = "1"
    w.add(rec.USER, "這批資料裡有幾條產線?")
    w.add(rec.CASES, {"items": ["分析方法:簡單的查詢題"]})
    w.add(rec.NODE, {"name": "analyst", "round": 0, "state": {"工具輪數": 0}}, tool="analyst")
    w.add(rec.TOOL_CALL, {}, tool="load_dataset")
    w.add(rec.TOOL_RESULT, {"handle": "ds001", "n_lines": 20}, tool="load_dataset")
    w.add(rec.ASSISTANT, "共 20 條產線。")
    w.add(rec.DELIVERY, {"outcome": "完成", "delivery_kind": "short", "awaiting_human": False})
    w.finalize("完成", {}, "系統指令")
    (tmp_path / "replays.json").write_text(_json.dumps({"items": [
        {"seed": 1, "key": "direct_lines", "file": "demo_one.md"},
        {"seed": 1, "key": "direct_lines", "file": "demo_one.md", "group": "C"},
        {"seed": 1, "key": "missing", "file": "not_there.md", "group": "A"}]}), encoding="utf-8")
    monkeypatch.setattr(records_route, "DEMO_RECORDS_DIR", tmp_path)
    return tmp_path


def test_重播對照表只列存在的檔案(client, demo_dir):
    items = client.get("/api/records/replays").json()["replays"]
    assert items == [{"seed": 1, "key": "direct_lines", "id": "demo:demo_one.md", "group": "", "round": 0,
                      "correct": None, "reason": None},
                     {"seed": 1, "key": "direct_lines", "id": "demo:demo_one.md", "group": "C", "round": 0,
                      "correct": None, "reason": None}]


def test_子資料夾的紀錄列得出來_讀得到_下載得到(client, demo_dir):
    """評估的紀錄依「組/題目/資料組」放在子資料夾,名稱裡有「/」。"""
    import json as _json
    sub = demo_dir / "C" / "hitl_main"
    sub.mkdir(parents=True)
    (sub / "s01.md").write_text((demo_dir / "demo_one.md").read_text(encoding="utf-8"), encoding="utf-8")
    (demo_dir / "replays.json").write_text(_json.dumps({"items": [
        {"seed": 1, "key": "hitl_main", "file": "C/hitl_main/s01.md", "group": "C", "round": 2,
         "correct": False}]}), encoding="utf-8")
    # 答錯的紀錄:錯因標籤跟著重播清單走,紅字註解跟著紀錄走
    (demo_dir / "annotations.json").write_text(_json.dumps({"items": {"C/hitl_main/s01.md": {
        "reason": "候選選錯", "notes": [{"after": 3, "text": "漏掉成因"}]}}}), encoding="utf-8")
    assert client.get("/api/records/replays").json()["replays"] == [
        {"seed": 1, "key": "hitl_main", "id": "demo:C/hitl_main/s01.md", "group": "C", "round": 2,
         "correct": False, "reason": "候選選錯"}]
    assert "demo:C/hitl_main/s01.md" in [r["id"] for r in client.get("/api/records").json()["records"]]
    from urllib.parse import quote
    one = client.get("/api/records/" + quote("demo:C/hitl_main/s01.md", safe="")).json()
    assert one["name"] == "C/hitl_main/s01.md" and one["entries"]
    assert one["notes"] == [{"after": 3, "text": "漏掉成因"}]
    res = client.get("/api/records/" + quote("demo:C/hitl_main/s01.md", safe="") + "/download")
    assert res.status_code == 200 and "C_hitl_main_s01.md" in res.headers["content-disposition"]
    assert client.get("/api/records/demo:..%2Fsecrets.toml").status_code == 404   # 只認清單裡的名稱


def test_重播紀錄的子資料夾會進image_不被dockerignore擋掉():
    from pathlib import Path
    rules = Path(".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "!demo_records/**/*.md" in rules
    assert rules.index("!demo_records/**/*.md") > rules.index("*.md")


def test_重播紀錄帶著節點檢索與交付(client, demo_dir):
    one = client.get("/api/records/demo:demo_one.md").json()
    kinds = [e["kind"] for e in one["entries"]]
    assert {"node", "cases", "delivery"} <= set(kinds)
    assert one["meta"]["資料組"] == "1"


def test_only_demo_records_are_served(client, demo_dir):
    items = client.get("/api/records").json()["records"]
    assert items and all(x["source"] == "demo" for x in items)
    one = client.get("/api/records/" + items[0]["id"]).json()
    assert one["entries"] and one["meta"].get("模型")


def test_record_download_is_the_raw_markdown(client, demo_dir):
    rid = client.get("/api/records").json()["records"][0]["id"]
    r = client.get("/api/records/" + rid + "/download")
    assert r.text.startswith("# 分析紀錄")
    assert "attachment" in r.headers["content-disposition"]


def test_parse_endpoint_stores_nothing(client, demo_dir):
    """瀏覽器有內容但沒有解析器。格式只有後端這一份實作。"""
    rid = client.get("/api/records").json()["records"][0]["id"]
    text = client.get("/api/records/" + rid + "/download").text
    parsed = client.post("/api/records/parse",
                         json={"text": text, "name": "mine.md"}).json()
    assert parsed["source"] == "session" and parsed["name"] == "mine.md"
    assert len(parsed["entries"]) == len(client.get("/api/records/" + rid)
                                         .json()["entries"])
    # 解析完不會留下任何東西
    assert all(x["source"] == "demo" for x in
               client.get("/api/records").json()["records"])


def test_parse_survives_rubbish(client):
    assert client.post("/api/records/parse", json={"text": ""}).json()["entries"] == []
    assert client.post("/api/records/parse",
                       json={"text": "不是紀錄"}).json()["entries"] == []


def test_unknown_record(client):
    assert client.get("/api/records/demo:沒這份.md").status_code == 404
    assert client.get("/api/records/亂寫").status_code == 400
    assert client.get("/api/records/session:x.md").status_code == 400


# ── 自帶金鑰的把關 ──────────────────────────────────────────────────

def test_chat_rejects_missing_or_broken_credentials(client):
    assert client.post("/api/chat", json={"question": "hi"}).status_code == 401
    bad_style = {"X-Api-Key": "k", "X-Provider-Style": "no-such-style", "X-Model": "m"}
    assert client.post("/api/chat", json={"question": "hi"},
                       headers=bad_style).status_code == 400
    no_url = {"X-Api-Key": "k", "X-Provider-Style": "openai_compatible", "X-Model": "m"}
    r = client.post("/api/chat", json={"question": "hi"}, headers=no_url)
    assert r.status_code == 400 and "base_url" in r.json()["detail"]


def test_headers_must_be_latin1(client):
    """HTTP header 只裝得下 latin-1。金鑰或模型名混到全形字元時,
    請求根本送不出去 —— 所以前端要先驗,不能等後端回話。
    """
    with pytest.raises(UnicodeEncodeError):
        client.post("/api/chat", json={"question": "hi"},
                    headers={"X-Api-Key": "金鑰", "X-Provider-Style": "anthropic",
                             "X-Model": "m"})


def test_models_endpoint_never_raises(client):
    r = client.post("/api/models", json={"style": "anthropic", "api_key": "壞金鑰"})
    assert r.status_code == 200
    assert r.json()["models"] == [] and r.json()["hint"]


def test_查詢模型失敗依原因給提示():
    """金鑰錯、連不到、其他,三種提示要分得開。用同名的假例外,不連外網。"""
    from orchestrator.providers import models_hint

    def fake(name: str) -> Exception:
        return type(name, (Exception,), {})("x")

    assert "請確認金鑰" in models_hint(fake("AuthenticationError"))
    assert "請確認金鑰" in models_hint(fake("PermissionDeniedError"))
    assert "請檢查網路" in models_hint(fake("APIConnectionError"))
    assert "請檢查網路" in models_hint(fake("APITimeoutError"))
    assert "請直接輸入模型名稱" in models_hint(fake("NotFoundError"))


def test_bad_credentials_stream_an_error_not_a_500(client):
    """供應商呼叫失敗要走 SSE 的 error 事件,不能讓連線無聲斷掉。"""
    h = {"X-Api-Key": "sk-broken", "X-Provider-Style": "openai_compatible",
         "X-Model": "m", "X-Base-Url": "https://127.0.0.1:9/v1"}
    with client.stream("POST", "/api/chat", json={"question": "測試"}, headers=h) as s:
        assert s.status_code == 200
        kinds = [ln[7:] for ln in s.iter_lines() if ln.startswith("event: ")]
    assert "error" in kinds and "incomplete" in kinds and kinds[-1] == "done"


def test_empty_question_is_answered_not_crashed(client):
    h = {"X-Api-Key": "k", "X-Provider-Style": "anthropic", "X-Model": "m"}
    with client.stream("POST", "/api/chat", json={"question": "   "}, headers=h) as s:
        kinds = [ln[7:] for ln in s.iter_lines() if ln.startswith("event: ")]
    assert kinds == ["error", "done"]


# ── 題目報告:給人看的那條出口 ──────────────────────────────────────

def test_seeds_gives_the_whitelist(client):
    from domain.seeds import DEFAULT_SEED, SEEDS
    body = client.get("/api/seeds").json()
    assert body["seeds"] == list(SEEDS) and body["default"] == DEFAULT_SEED
    assert "answer" not in json.dumps(body, ensure_ascii=False), "白名單不該帶答案"


def test_report_returns_the_prebuilt_bundle(client):
    from domain.seeds import SEEDS
    r = client.get(f"/api/report/{SEEDS[0]}").json()
    assert set(r) == {"seed", "answer_column", "answer_station", "charts"}, "報告文字已廢棄,只留數字"
    assert len(r["charts"]["ranking"]) == 10
    assert len(r["charts"]["cdf"]) == 20


def test_report_refuses_a_seed_outside_the_whitelist(client):
    assert client.get("/api/report/999").status_code == 404
    assert client.get("/api/report/3").status_code == 404


def test_每一組種子的報告都不一樣(client):
    from domain.seeds import SEEDS
    answers = {client.get(f"/api/report/{s}").json()["answer_column"] for s in SEEDS}
    assert len(answers) == len(SEEDS)


# ── 隔離:模型讀的那條路不准帶到答案 ────────────────────────────────

def test_模型讀的那條路換了答案也一字不變(client):
    """/api/doc 與 /api/schema 是模型讀的,/api/report 才帶答案。

    驗法不是「搜不到答案欄位名」—— 120 個欄位名本來就都在 schema 裡。
    要驗的是**換一組答案之後那兩條路逐字不變**:不變就不可能洩題。
    """
    from domain.seeds import SEEDS
    a, b = SEEDS[0], SEEDS[-1]
    assert client.get(f"/api/report/{a}").json()["answer_column"] != \
        client.get(f"/api/report/{b}").json()["answer_column"], "兩組的答案要不同才驗得出來"

    for path in (f"/api/schema?seed={a}", "/api/doc"):
        other = path.replace(f"seed={a}", f"seed={b}")
        assert client.get(path).text == client.get(other).text, f"{path} 隨種子改變了"


def test_模型讀的那條路沒有報告專用的欄位(client):
    """verdict、candidates 這些是判定,工具只回事實。"""
    leaky = ["answer", "verdict", "candidates", "is_answer", "true_", "roles"]
    for path in ("/api/schema", "/api/doc"):
        blob = client.get(path).text
        hit = [w for w in leaky if w in blob]
        assert not hit, f"{path} 出現報告專用的欄位 {hit}"


# ── 種子:換一組就是換一份資料 ──────────────────────────────────────

def test_工具照種子取資料(client):
    from domain.seeds import SEEDS
    a, b = SEEDS[0], SEEDS[-1]
    ra, _ = call(client, "load_dataset", None, seed=a)
    rb, _ = call(client, "load_dataset", None, seed=b)
    assert ra["n_rows"] == rb["n_rows"] == 60000
    assert ra["客戶退貨率"] != rb["客戶退貨率"], "換種子之後背景退貨率應該不同"


def test_不認得的種子退回預設那一組(client):
    from domain.seeds import DEFAULT_SEED
    from shells.api.session import clean_seed
    assert clean_seed(999999) == DEFAULT_SEED


def _scripted_runner(tmp_path):
    """瀏覽器那條路用的假模型與 Runner。saver 由 checkpoint.restore 還原,跟外殼一樣。"""
    from orchestrator import checkpoint as ckpt
    from orchestrator import record as rec
    from orchestrator.config import Runtime
    from orchestrator.graph import Runner
    from orchestrator.providers import STOP_END, ToolCall, Turn

    def turn(name, **args):
        return Turn(tool_calls=[ToolCall(id=f"id-{name}-{len(args)}", name=name,
                                         arguments=args)], stop_reason=STOP_END)

    class Scripted:
        def __init__(self, items):
            self.items, self.histories = list(items), []

        def stream_turn(self, system, history, tools, **_kw):
            self.histories.append(list(history))
            item = self.items.pop(0)
            if isinstance(item, dict):
                return Turn(tool_calls=[ToolCall(id="r", name="回報", arguments=item)],
                            stop_reason=STOP_END)
            return item if isinstance(item, Turn) else Turn(text=item, stop_reason=STOP_END)

    def runner(provider, checkpoint=""):
        return Runner(provider=provider, execute=lambda n, a: {"handle": "h1", "tool": n},
                      runtime=Runtime(records_dir=tmp_path),
                      writer_=rec.RecordWriter(tmp_path / "r.md", "fake", "fake-1"),
                      saver=ckpt.restore(checkpoint))

    first = runner(Scripted([
        turn("load_dataset", lines=["L008"]),
        turn("compare_groups", handle_good="h2", handle_bad="h1"),
        turn("submit_candidates", candidates=["X 站 sensor_X3"]),
        {"pass": True}])).run("找出收緊哪個參數能攔下 L008")
    return first, turn, Scripted, runner


def test_候選交出去_checkpoint經瀏覽器往返_回一次就從awaiting接著做完(tmp_path):
    """瀏覽器實際走的那條路:checkpoint 字串 → JSON 請求 → 全新的 MemorySaver → resume。"""
    import json
    first, turn, Scripted, runner = _scripted_runner(tmp_path)
    assert first.awaiting_human

    sent = json.loads(json.dumps({"checkpoint": first.checkpoint}, ensure_ascii=False))
    second_provider = Scripted([
        turn("evaluate_threshold", handle="h0", column="sensor_X3",
             direction="upper", thresholds=[1.0]),
        turn("finish", summary="sensor_X3 門檻 1.0"),
        {"pass": True, "delivery_kind": "report"}, "# 報告"])
    second = runner(second_provider, sent["checkpoint"]).run("可以")
    assert second.delivery == "# 報告"
    resumed = second_provider.histories[0]
    assert resumed[0]["content"].startswith("使用者的問題")   # 同一段對話接下去
    assert "可以" in resumed[-1]["content"]


def test_竄改checkpoint塞進白名單外的型別會被擋下(tmp_path):
    """checkpoint 是瀏覽器送上來的。白名單外的型別不重建成物件,只剩一般資料。"""
    import base64
    import json
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from orchestrator import checkpoint as ckpt
    from orchestrator.providers import Turn

    first, *_ = _scripted_runner(tmp_path)
    raw = json.loads(first.checkpoint)
    loose = JsonPlusSerializer(allowed_msgpack_modules=True)    # 攻擊者那一端:什麼都收
    item = raw["checkpoint"]
    cp = loose.loads_typed((item["t"], base64.b64decode(item["b"])))
    cp["channel_values"]["question"] = Turn(text="不該被還原成物件")
    raw["checkpoint"] = ckpt._enc(loose, cp)

    kept = ckpt.values(ckpt.restore(json.dumps(raw)))
    assert not isinstance(kept["question"], Turn)
    assert kept["history"]                            # 其餘照常還原


def test_畫面上流程圖的節點跟後端graph一致():
    """時序圖的欄位寫在前端。改了 graph 忘了改畫面,動作就會接到不存在的站。"""
    import re
    from pathlib import Path
    from orchestrator.graph import NODES, Runner
    from orchestrator.config import Runtime
    from orchestrator import record as rec

    source = Path("shells/web/src/loop.ts").read_text(encoding="utf-8")
    match = re.search(r"export const STATIONS: Station\[\] = \[([^\]]*)\]", source)
    assert match, "loop.ts 找不到 STATIONS"
    drawn = re.findall(r'"([^"]+)"', match.group(1))
    # 最後一欄是使用者,對應停下來等人的 awaiting
    assert drawn[-1] == "user" and (*drawn[:-1], "awaiting") == NODES

    # NODES 本身也要跟實際接線的節點一致
    runner = Runner(provider=None, execute=lambda n, a: {},
                    runtime=Runtime(), writer_=rec.MemoryRecordWriter("fake", "fake-1"))
    wired = {n for n in runner.graph.get_graph().nodes if not n.startswith("__")}
    assert wired == set(NODES)


def test_專案的重播對照表每筆都對得到檔案(client):
    """replays.json 登記的每一筆,檔案都在、讀得到;組別只能是 A/B/C 或沒寫。"""
    import json
    from shells.api.routes import records as records_route
    items = json.loads((records_route.DEMO_RECORDS_DIR / "replays.json").read_text(encoding="utf-8"))["items"]
    res = client.get("/api/records/replays")
    assert res.status_code == 200
    listed = res.json()["replays"]
    assert len(listed) == len(items)                          # 沒有一筆因為檔案不在而被略過
    for item in listed:
        assert item["group"] in ("", "A", "B", "C") and item["round"] >= 0
        assert isinstance(item["correct"], bool), item["id"]      # 評估的重播每筆都有判分(畫面標 ✓/✗)
        assert client.get(f"/api/records/{item['id']}").status_code == 200


def test_performance資料跟最終報告同一套數字():
    """評估彙總 performance.json:三模式齊全、n 跟最終報告一致、判分範例是五個 LLM 指標。"""
    import json
    from pathlib import Path
    p = json.loads(Path("eval_reports/performance.json").read_text(encoding="utf-8"))
    modes = ["naive", "rerank", "crag"]
    assert [m["id"] for m in p["modes"]] == modes and p["runs"] == 81
    assert {m: v["n"] for m, v in p["overall"].items()} == {m: 27 for m in modes}
    assert {m: v["n"] for m, v in p["method_given"].items()} == {m: 27 for m in modes}
    assert p["agent_model"]
    n = {c["label"]: {v["n"] for v in c["values"].values()} for c in p["core"]}
    assert n["RAG · Correctness／Agent · Final response"] == {27}
    assert n["Agent · Trajectory（解題過程合理）"] == {18}
    assert {s: {v["n"] for v in by.values()} for s, by in p["main_by_seed"].items()} == {"1": {3}, "6": {3}}
    ex = p["judge_example"]
    assert (ex["seed"], ex["round"], ex["mode"]) == (1, 3, "crag") and len(ex["items"]) == 5
    assert all(i["comment"] and "Thus, the score" not in i["comment"] for i in ex["items"])


def test_技術說明的數字跟逐字紀錄一致():
    """頁面上的每個百分比都由程式從評估紀錄算出來。重新匯出要跟版控裡的 JSON 一樣,
    而且等於簡報、講稿在講的那幾個數字。"""
    from scripts import export_docs_numbers as dn
    data = dn.build()
    assert data == json.loads(dn.OUT.read_text(encoding="utf-8"))
    pct = lambda r: round(r["pass"] / r["n"] * 100)                     # noqa: E731
    assert (data["accuracy"], pct(data["accuracy"])) == ({"pass": 26, "n": 27}, 96)
    assert (pct(data["reviewer"]["before"]), pct(data["reviewer"]["after"])) == (81, 96)
    assert (pct(data["confirm"]), pct(data["guard"])) == (33, 22)
    assert [pct(r) for r in data["rag"]["right"].values()] == [56, 78, 100]
    assert [pct(r) for r in data["rag"]["noise"].values()] == [100, 89, 22]
    states = [r["state"] for rs in data["runs"].values() for r in rs]
    assert {k: len(v) for k, v in data["runs"].items()} == {"cause": 9, "fact": 9, "scope": 9}
    assert (states.count("ok"), states.count("wrong"), states.count("extra")) == (25, 1, 1)


def test_主頁重播跟逐字紀錄一致_而且跟Agent的結論一致():
    """主頁的數字由程式從逐字紀錄取出。重新匯出要跟版控裡的 JSON 一樣;
    候選或建議項跟 Agent 當次的答案不一致時,build() 會直接中止。"""
    from pathlib import Path
    from scripts import export_home_replay as hr
    data = hr.build()
    saved = json.loads(hr.OUT.read_text(encoding="utf-8"))      # 箭頭要用 Node 算,在 test_loop.py 比
    assert data == [{k: v for k, v in d.items() if k != "arrows"} for d in saved]
    first, second = data
    assert [r["verdict"] for r in first["rows"]] == ["noise", "cost", "noise", "pick", "flat", "noise", "flip"]
    assert [r["verdict"] for r in second["rows"]] == ["noise", "noise", "noise", "cost", "flat", "pick", "none", "flip"]
    assert (first["caught"], second["caught"]) == ([1], [])      # 第一組:排第一的雜訊是 Reviewer 退回的
    assert (first["pick"], first["limit"], first["loss"]) == (4, "48.2", "0.33")
    assert (second["pick"], second["limit"], second["loss"]) == (6, "60.4", "0.37")
    assert all(90 <= d["seconds"] <= 150 for d in data)      # 主頁寫「實際約 2 分鐘」
    # 主頁只放評估判為答對的紀錄
    replays = json.loads(Path("demo_records/replays.json").read_text(encoding="utf-8"))["items"]
    assert all(next(i["correct"] for i in replays if i["file"] == d["source"]) for d in data)


# ── 模式:Naive RAG / Rerank RAG / Corrective RAG ────────────────────

def test_三種模式各自決定要不要Rerank與CRAG_不認得的退回CRAG(monkeypatch):
    from orchestrator.config import ProviderConfig
    from shells.api.routes import chat as chat_route
    seen = []
    monkeypatch.setattr(chat_route, "retrieve_cases",
                        lambda q, rerank=True: seen.append(rerank) or {"hits": [], "extra": []})
    provider = ProviderConfig(name="p", style="openai_compatible", api_key="k", model="m")
    for mode, rerank, crag in [("naive", False, False), ("rerank", True, False),
                               ("crag", True, True), ("亂寫", True, True)]:
        cfg, retrieve = chat_route.mode_parts(provider, mode)
        retrieve("問題")
        assert seen[-1] is rerank and cfg.runtime.crag is crag, mode
    assert chat_route.Ask(question="q").mode == "crag"


def test_記憶體不足時_要Rerank的兩種模式即時分析回錯誤_Naive照常(monkeypatch):
    from shells.api import deps
    from shells.api.routes import chat as chat_route
    monkeypatch.setattr(chat_route, "rerank_enabled", lambda: False)
    monkeypatch.setattr(chat_route, "build_runner", lambda **_: (_ for _ in ()).throw(AssertionError("不該跑圖")))
    app.dependency_overrides[deps.provider_from_headers] = lambda: None
    try:
        c = TestClient(app)
        for mode, name in [("rerank", "Rerank RAG"), ("crag", "Corrective RAG(CRAG)")]:
            text = c.post("/api/chat", json={"question": "q", "mode": mode}).text
            assert "event: error" in text and f"{name} 的即時分析已停用" in text and "不足 6 GB" in text
    finally:
        app.dependency_overrides.clear()
    assert chat_route.MODES["naive"][1] is False      # Naive 不需要 Rerank,不會被擋


@pytest.mark.skipif(not any(CACHE_DIR.glob("models--*")),
                    reason="沒有向量模型,先跑 python -m scripts.fetch_model")
def test_記憶體不足時_檢索測試只排向量相似度(client, monkeypatch):
    from shells.api.routes import knowledge as knowledge_route
    monkeypatch.setattr(knowledge_route, "default_reranker", lambda: None)
    body = client.post("/api/knowledge/search", json={"query": "退貨率偏高"}).json()
    assert body["rerank"] is False and all(h["rerank_score"] is None for h in body["hits"])


def test_逐字紀錄寫下這次用的模式():
    from shells.api.routes import chat as chat_route
    w = chat_route.ConversationRecordWriter("p", "m", chat_route.Ask(question="q", mode="naive"))
    assert w.record.meta["模式"] == "Naive RAG"


# ── 前端靜態檔:建置時預先壓好的 .br / .gz ──────────────────────────────

def test_靜態檔依AcceptEncoding送預先壓好的檔(tmp_path):
    """瀏覽器收 br 就送 .br,只收 gzip 就送 .gz,都不收送原檔;回應標上 Content-Encoding 與 Vary。"""
    import gzip
    from fastapi import FastAPI
    from shells.api.static_files import PrecompressedStaticFiles
    raw = b"console.log('plotly');" * 200
    (tmp_path / "a.js").write_bytes(raw)
    (tmp_path / "a.js.br").write_bytes(b"BR-BYTES")
    (tmp_path / "a.js.gz").write_bytes(gzip.compress(raw))
    (tmp_path / "plain.js").write_bytes(raw)                  # 沒有壓縮檔:照常送原檔
    app_ = FastAPI()
    app_.mount("/assets", PrecompressedStaticFiles(directory=tmp_path), name="assets")
    c = TestClient(app_)

    def get(path, accept):
        with c.stream("GET", path, headers={"Accept-Encoding": accept}) as r:
            return r.status_code, r.headers, b"".join(r.iter_raw())

    status, h, body = get("/assets/a.js", "gzip, deflate, br")
    assert status == 200 and h["content-encoding"] == "br" and body == b"BR-BYTES"
    assert "javascript" in h["content-type"] and h["vary"] == "Accept-Encoding"
    _, h, body = get("/assets/a.js", "gzip")
    assert h["content-encoding"] == "gzip" and gzip.decompress(body) == raw
    _, h, body = get("/assets/a.js", "br;q=0, gzip")
    assert h["content-encoding"] == "gzip"
    _, h, body = get("/assets/a.js", "identity")
    assert "content-encoding" not in h and body == raw
    _, h, body = get("/assets/plain.js", "br, gzip")
    assert "content-encoding" not in h and body == raw
    assert get("/assets/nope.js", "br")[0] == 404
