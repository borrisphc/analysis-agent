"""即時分析頁的通用規則(shells/web/src/loop.ts):事件 → 動作。

同一套規則要能處理每一種題目、三種 RAG 模式與本機模型,而且重播跟即時執行得到一樣的動作。
規則寫在前端,用 Node 直接執行那份 TypeScript;沒有 Node 22.18 以上的機器略過。
"""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

import test_orchestrator as T
from orchestrator import record as rec
from orchestrator.config import Runtime

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOOP = ROOT / "shells" / "web" / "src" / "loop.ts"
CARDS = ROOT / "shells" / "web" / "src" / "data" / "live_cards.json"

SCRIPT = """
import { readFileSync } from "node:fs";
const loop = await import(process.argv[2]);
const cases = JSON.parse(readFileSync(process.argv[3], "utf8"));
console.log(JSON.stringify(cases.map((c) => {
  const steps = loop.toSteps(c.events ?? loop.eventsFromRecord(c));
  return { actions: steps.filter((s) => s.action).map((s) => [s.from, s.to, s.action]),
           comments: steps.filter((s) => s.comment !== undefined && s.action !== "block").map((s) => s.comment),
           blocks: loop.toRows(steps).filter((r) => r.action === "block" || r.tools).map((r) => [r.action, r.tools ?? r.comment, !!r.returned]),
           tools: loop.toRows(steps).flatMap((r) => r.tools ?? []),
           said: steps.flatMap((s) => s.said), counts: loop.reviewCounts(steps) };
})));
"""


def _node_ok() -> bool:
    node = shutil.which("node")
    if not node:
        return False
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    major, minor = (int(x) for x in version.lstrip("v").split(".")[:2])
    return (major, minor) >= (22, 18)


pytestmark = pytest.mark.skipif(not _node_ok(), reason="需要 Node 22.18 以上")


def run(tmp_path, cases: list[dict]) -> list[dict]:
    script, data = tmp_path / "run.mjs", tmp_path / "cases.json"
    script.write_text(SCRIPT, encoding="utf-8")
    data.write_text(json.dumps(cases, ensure_ascii=False, default=str), encoding="utf-8")
    out = subprocess.run(["node", str(script), LOOP.as_uri(), str(data)], capture_output=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def entries(text: str) -> dict:
    return {"entries": [{"index": e.index, "kind": e.kind, "text": e.text, "tool": e.tool}
                        for e in rec.parse(text).entries]}


def test_全部重播紀錄都走得通同一套規則(tmp_path):
    from shells.api.deps import DEMO_RECORDS_DIR
    files = sorted(DEMO_RECORDS_DIR.rglob("*.md"))
    assert len(files) == 108
    texts = [f.read_text(encoding="utf-8") for f in files]
    stage = {"reviewing", "grading", "finish", "submit_candidates"}
    for f, text, got in zip(files, texts, run(tmp_path, [entries(t) for t in texts])):
        es = rec.parse(text).entries
        assert got["tools"] == [e.tool for e in es if e.kind == rec.TOOL_CALL and e.tool not in stage], f
        reviews = [json.loads(e.text) for e in es if e.kind == rec.TOOL_CALL and e.tool == "reviewing"]
        assert got["counts"]["accepted"] == sum(r["pass"] for r in reviews), f
        assert got["counts"]["rejected"] + got["counts"]["forced"] == sum(not r["pass"] for r in reviews), f
        assert got["comments"] == [r["comment"] for r in reviews if not r["pass"]], f      # 審核原文,不改寫
        asked = [e.text for e in es if e.kind == rec.USER]
        assert [s["text"] for s in got["said"] if s["who"] == "user"] == asked, f
        # 每一步都接得上:前一步交給誰,下一步就從誰開始(使用者回覆之前除外)
        for (_, to, _), (start, _, action) in zip(got["actions"], got["actions"][1:]):
            assert to == start or action == "reply", (f, action)


def test_護欄攔下自成一行_文字跟後端一致(tmp_path):
    from orchestrator.nodes.tools import GUARD_ERROR
    from shells.api.deps import DEMO_RECORDS_DIR
    files = sorted(DEMO_RECORDS_DIR.rglob("*.md"))
    got = run(tmp_path, [entries(f.read_text(encoding="utf-8")) for f in files])
    hit = {f.relative_to(DEMO_RECORDS_DIR).as_posix(): g["blocks"] for f, g in zip(files, got)
           if any(a == "block" for a, _, _ in g["blocks"])}
    assert set(hit) == {"qwen35_9b/C/hitl_main/s06_r1.md", "qwen35_9b/C/hitl_main/s06_r2.md"}
    for name, rows in hit.items():
        i = next(i for i, (a, _, _) in enumerate(rows) if a == "block")
        assert rows[i] == ["block", GUARD_ERROR["error"], False], name
        assert rows[i - 1] == ["call", ["evaluate_threshold"], False], name      # 呼叫出去,沒有回傳數據


def test_即時執行跟重播得到一樣的動作(tmp_path):
    """同一次執行,一邊是即時送給瀏覽器的事件,一邊是寫下來的逐字紀錄。"""
    hits = [{"entry_id": "1", "source": "分析方法:x", "kind": "method", "text": "t"}]
    scripts = {
        "查詢": [T.crag_ok(), T.LOAD(), T.FINISH(), T.REVIEW_SHORT, "答"],
        "候選被退回": [T.crag_ok(), T.LOAD(), T.COMPARE(), T.SUBMIT(), T.REVIEW_BAD, T.SUBMIT(), T.REVIEW_PASS],
        "護欄攔下": [T.crag_ok(), T.LOAD(), T.COMPARE(), T.EVALUATE(), T.SUBMIT(), T.REVIEW_PASS],
        "退回到上限": [T.crag_ok(), T.LOAD(), T.FINISH(), T.REVIEW_BAD, T.FINISH(),
                  {**T.REVIEW_BAD, "delivery_kind": "short"}, "答"],
    }
    cases, names = [], []
    for crag in (True, False):
        for name, script in scripts.items():
            folder = tmp_path / f"{name}{crag}"
            folder.mkdir()
            _, _, events, _ = T._run(folder, script if crag else script[1:], cases=hits,
                                     runtime=Runtime(records_dir=folder, crag=crag))
            live = [{"kind": k, "data": d} for k, d in events]
            cases += [{"events": live}, entries(next(folder.glob("*.md")).read_text(encoding="utf-8"))]
            names.append((name, crag))
    got = run(tmp_path, cases)
    for i, name in enumerate(names):
        live, replay = got[2 * i], got[2 * i + 1]
        assert live["actions"] == replay["actions"] and live["comments"] == replay["comments"], name
        assert live["tools"] == replay["tools"] and live["counts"] == replay["counts"], name
        assert live["blocks"] == replay["blocks"] and any(a == "block" for a, _, _ in live["blocks"]) == (name[0] == "護欄攔下"), name
    assert [a for _, _, a in got[2]["actions"]][-5:] == [
        "submit_candidates", "reject_candidates", "submit_candidates", "accept_candidates", "wait"]


def test_三張題目卡的文字跟錄影一致_而且都是答對的那一次():
    from shells.api.deps import DEMO_RECORDS_DIR
    correct = {i["file"]: i["correct"] for i in
               json.loads((DEMO_RECORDS_DIR / "replays.json").read_text(encoding="utf-8"))["items"]}
    cards = json.loads(CARDS.read_text(encoding="utf-8"))
    assert len(cards) == 3
    for card in cards:
        name = card["id"].removeprefix("demo:")
        assert correct[name] is True
        text = (DEMO_RECORDS_DIR / name).read_text(encoding="utf-8")
        assert next(e.text for e in rec.parse(text).entries if e.kind == rec.USER) == card["question"]


def test_每個工具都有中英文用途():
    from domain.prompts import TOOL_SPECS
    source = (ROOT / "shells" / "web" / "src" / "components" / "Live.tsx").read_text(encoding="utf-8")
    for name in (spec["name"] for spec in TOOL_SPECS):
        assert len(re.findall(rf"\b{name}: \"", source)) == 2, name


def test_主頁的箭頭跟即時分析重播同一份紀錄時一樣():
    from scripts import export_home_replay as hr
    saved = json.loads(hr.OUT.read_text(encoding="utf-8"))
    assert [d["arrows"] for d in saved] == hr.arrows()
    first, second = ([a["action"] for a in d["arrows"]] for d in saved)
    assert first.count("reject_candidates") == 1 and "reject_candidates" not in second
    for actions in (first, second):
        assert actions[0] == "search" and actions[-1] == "answer"
        assert actions.count("call") == 2                                   # 主頁靠這兩次決定報告填哪一段
        assert actions.index("wait") < [i for i, a in enumerate(actions) if a == "call"][1]


def test_存好金鑰_看完重播也能直接提問_自己的對話不動():
    states = {"剛打開": (False, False, False), "重播中": (True, True, False), "重播播完": (True, False, False),
              "自己的分析進行中": (False, True, True), "自己的分析做完": (False, False, True)}
    cases = [{"hasKey": key, "replaying": r, "running": n, "talked": t}
             for key in (True, False) for r, n, t in states.values()]
    script = "const l = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2]).map(l.onKeyChange)))"
    out = subprocess.run(["node", "--input-type=module", "-e", script, LOOP.as_uri(), json.dumps(cases)],
                         capture_output=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert dict(zip(states, got[:5])) == {"剛打開": "ask", "重播中": "ask", "重播播完": "ask",
                                          "自己的分析進行中": "keep", "自己的分析做完": "keep"}
    assert dict(zip(states, got[5:])) == {"剛打開": "replay", "重播中": "keep", "重播播完": "keep",
                                          "自己的分析進行中": "keep", "自己的分析做完": "keep"}
