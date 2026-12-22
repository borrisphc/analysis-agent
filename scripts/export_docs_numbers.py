"""技術說明頁的數字:全部從評估的逐字紀錄算出來,不在畫面上寫死。

輸入(都進版控,任何機器都能跑):
  demo_records/replays.json、demo_records/{A,B,C}/、demo_records/qwen35_9b/、eval_reports/performance.json
    python -m scripts.export_docs_numbers
輸出:shells/web/src/data/docs_numbers.json

每個數字的定義:
  * accuracy       答對率(Correctness),CRAG 27 次。
  * reviewer       導入前 → 導入後的答對率。導入前是推算:找根因的題目,analyst 第一次提交的候選
                   沒有正解時,不更正就一定答錯(後面只會評這份候選)。
  * confirm        需要 User 確認的題目:候選由 Agent 自己挑出來的(找根因)。
  * guard          換成本機模型時,候選還沒經 User 確認就要評門檻的比例,分母是需要確認的題目。
  * rag.right      交給 analyst 的文件裡,有這題需要的分析方法。
  * rag.noise      交給 analyst 的文件裡,有跟這題題型不同的文件。
  * runs           CRAG 每一次執行的判定:ok 答對、wrong 答錯、extra 答對但附帶內容產生幻覺。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from orchestrator import record as rec                      # noqa: E402
from orchestrator.nodes.tools import GUARD_ERROR            # noqa: E402

RECORDS = ROOT / "demo_records"
OUT = ROOT / "shells" / "web" / "src" / "data" / "docs_numbers.json"
MODES = {"A": "naive", "B": "rerank", "C": "crag"}
TYPES = {"hitl": "cause", "direct": "fact", "halluc": "scope"}
METHOD = {"hitl": "threshold_method", "direct": "descriptive_method", "halluc": "out_of_scope_method"}
LOCAL = "qwen35_9b"
# 技術說明的重播按鈕
REJECTED = "C/hitl_main/s01_r1.md"
BLOCKED = f"{LOCAL}/C/hitl_main/s06_r1.md"


def kind_of(key: str) -> str:
    return key.split("_")[0]


def read(file: str) -> list:
    return rec.parse((RECORDS / file).read_text(encoding="utf-8")).entries


def rate(flags) -> dict:
    flags = [bool(f) for f in flags]
    return {"pass": sum(flags), "n": len(flags)}


def titles() -> dict[str, tuple[str, str]]:
    """文件標題 → (類別, 檔名)。"""
    out = {}
    for f in (ROOT / "knowledge" / "source").rglob("*.md"):
        line = next(x for x in f.read_text(encoding="utf-8").splitlines() if x.startswith("# "))
        out[line[2:].strip()] = (f.parent.name, f.stem)
    return out


def delivered(entries) -> list[str]:
    """交給 analyst 的文件。沒開 CRAG 的模式,撈到什麼就交什麼。"""
    found = json.loads(next(e.text for e in entries if e.kind == rec.CASES))["items"]
    crag = json.loads(next(e.text for e in entries if e.kind == rec.CRAG))
    return found if crag.get("fallback") or not crag.get("rounds") else crag["rounds"][-1]["relevant"]


def submissions(entries) -> list[str]:
    return [e.text for e in entries if e.kind == rec.TOOL_CALL and e.tool == "submit_candidates"]


def blocked(entries) -> bool:
    return any(e.kind == rec.TOOL_RESULT and GUARD_ERROR["error"] in e.text for e in entries)


def waited(entries) -> bool:
    return any(e.kind == rec.NODE and json.loads(e.text)["name"] == "awaiting" for e in entries)


def answer(seed: int) -> str:
    return json.loads((ROOT / "analysis" / "prebuilt" / f"report_{seed:03d}.json").read_text(encoding="utf-8"))["answer_column"]


def build() -> dict:
    items = json.loads((RECORDS / "replays.json").read_text(encoding="utf-8"))["items"]
    docs = titles()
    right: dict[str, list] = {m: [] for m in MODES.values()}
    noise: dict[str, list] = {m: [] for m in MODES.values()}
    runs: dict[str, list] = {t: [] for t in TYPES.values()}
    before, after, need = [], [], []
    for it in items:
        kind, entries = kind_of(it["key"]), read(it["file"])
        given = [docs[d] for d in delivered(entries)]
        right[MODES[it["group"]]].append(any(stem == METHOD[kind] for _, stem in given))
        # 同題型:這題需要的方法,或同題型的解題範例(檔名 s09_hitl_main 的中間那段)
        noise[MODES[it["group"]]].append(any(
            stem != METHOD[kind] and not (folder == "example" and stem.split("_")[1] == kind)
            for folder, stem in given))
        if it["group"] != "C":
            continue
        subs = submissions(entries)
        found = not subs or answer(it["seed"]) in subs[0]
        after.append(it["answered"])
        before.append(it["answered"] and found)
        need.append(bool(subs))
        assert waited(entries) == bool(subs), it["file"]      # 該停的都停、不該停的都沒停
        state = "wrong" if not it["answered"] else "ok" if it["correct"] else "extra"
        runs[TYPES[kind]].append({"id": f"demo:{it['file']}", "state": state})

    local = [read(f.relative_to(RECORDS).as_posix())
             for f in sorted((RECORDS / LOCAL).rglob("*.md")) if kind_of(f.parent.name) == "hitl"]
    perf = json.loads((ROOT / "eval_reports" / "performance.json").read_text(encoding="utf-8"))
    accuracy = next(c for c in perf["core"] if "Correctness" in c["label"])["values"]["crag"]
    assert rate(after) == accuracy
    assert blocked(read(BLOCKED)) and '"pass": false' in "".join(e.text for e in read(REJECTED))
    return {
        "accuracy": accuracy,
        "reviewer": {"before": rate(before), "after": rate(after)},
        "confirm": rate(need),
        "guard": rate(blocked(e) for e in local),
        "rag": {"right": {m: rate(v) for m, v in right.items()}, "noise": {m: rate(v) for m, v in noise.items()}},
        "runs": runs,
        "replays": {"rejected": f"demo:{REJECTED}", "blocked": f"demo:{BLOCKED}"},
    }


def main() -> int:
    data = build()
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print({k: v for k, v in data.items() if k not in ("runs", "replays")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
