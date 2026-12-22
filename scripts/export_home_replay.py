"""主頁的重播資料:從評估的逐字紀錄取出排名表、代價、時間趨勢與 Agent 的結論。

主頁不連後端就能播,所以資料在建置前產生、包進前端。數字全部來自工具當次的回傳,不另外計算分析結果。

輸入:demo_records/C/hitl_main/ 的兩份紀錄(進版控,任何機器都能跑)
    python -m scripts.export_home_replay
輸出:shells/web/src/data/home_replay.json。箭頭要用 Node 22.18 以上執行前端的 loop.ts

排名表:
  * 同一站只取兩次比較中差異最大的一項(跟 Agent 收斂候選的規則相同),依差異由大到小排。
  * 判定由固定規則標示,不是 Agent 的原話:
      noise  任一條好產線的 u_percent 超過全部參數中位數的 5 倍
      flip   跟兩條好產線比,方向相反
      cost   全廠良率損失超過候選中最低者的 5 倍
      pick   其餘候選中時間趨勢最大的一項
      flat   其餘候選
      none   通過前兩項檢查,但不在 Agent 的候選清單裡
  * 標示結果必須跟 Agent 當次的候選清單與結論一致,不一致就中止。

時序圖:
  * arrows  這次執行的每一個箭頭。規則是即時分析用的那一份(shells/web/src/loop.ts),兩頁的箭頭才會一樣。
  * caught  Reviewer 退回候選時點名的那幾名;主頁等退回的箭頭出現,才把它判定為雜訊。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from orchestrator import record as rec   # noqa: E402

OUT = ROOT / "shells" / "web" / "src" / "data" / "home_replay.json"
LOOP = ROOT / "shells" / "web" / "src" / "loop.ts"
# (紀錄, 顯示到第幾名)。第二組的方向翻轉排在第 8 名,所以多列一項
SOURCES = [("C/hitl_main/s01_r1.md", 7), ("C/hitl_main/s06_r1.md", 8)]

NOISE_X_MEDIAN = 5
COST_X_LOWEST = 5
_COLUMN = re.compile(r"sensor_[A-Z]\d")


def dataset(source: str, n_rows: int) -> dict:
    record = rec.parse((ROOT / "demo_records" / source).read_text(encoding="utf-8"))
    entries = record.entries
    question = next(e.text for e in entries if e.kind == rec.USER)
    results = [(e.tool, json.loads(e.text)) for e in entries if e.kind == rec.TOOL_RESULT]
    calls = [(e.tool, json.loads(e.text)) for e in entries if e.kind == rec.TOOL_CALL]

    compares = [{r["column"]: r for r in p["rows"] if r.get("available")}
                for tool, p in results if tool == "compare_groups"]
    if len(compares) != 2:
        raise ValueError(f"{source}: 應該有兩次產線比較,實際 {len(compares)} 次")
    a, b = compares
    loss = {p["column"]: p["results"][0]["overall_cut_rate"] * 100
            for tool, p in results if tool == "evaluate_threshold"}
    segments = {}
    for tool, p in results:
        if tool == "time_profile":
            medians = [s["median"] for s in next(iter(p["per_line"].values()))["segments"]]
            segments[p["column"]] = [(m / medians[0] - 1) * 100 for m in medians]
    candidates = [_COLUMN.search(c).group() for c in
                  [p for tool, p in calls if tool == "submit_candidates"][-1]["candidates"]]

    best: dict[str, tuple[float, str]] = {}          # 站 → (差異, 參數)
    for column in a.keys() & b.keys():
        size = max(a[column]["ratio"], b[column]["ratio"])
        station = column[len("sensor_")]
        best[station] = max(best.get(station, (0.0, "")), (size, column))
    ranked = [column for _, column in sorted(best.values(), reverse=True)[:n_rows]]

    lowest = min(loss.values())
    cheap = [c for c in loss if loss[c] <= COST_X_LOWEST * lowest]
    pick = max(cheap, key=lambda c: segments[c][-1])

    def verdict(column: str) -> str:
        x, y = a[column], b[column]
        if max(x["u_good_x_median"], y["u_good_x_median"]) > NOISE_X_MEDIAN:
            return "noise"
        if x["direction"] != y["direction"]:
            return "flip"
        if column not in loss:
            return "none"
        if column not in cheap:
            return "cost"
        return "pick" if column == pick else "flat"

    rows = []
    for rank, column in enumerate(ranked, 1):
        x, y = a[column], b[column]
        row = {"rank": rank, "column": column,
               "diff_a": round(x["direction"] * x["ratio"] * 100),
               "diff_b": round(y["direction"] * y["ratio"] * 100),
               "u": round(max(x["u_good"], y["u_good"]), 2), "verdict": verdict(column)}
        if column in loss:
            row |= {"loss": round(loss[column], 2), "trend": round(segments[column][-1], 1),
                    "segments": [round(s, 1) for s in segments[column]]}
        rows.append(row)

    conclusion = next(e.text for e in reversed(entries) if e.kind == rec.ASSISTANT)
    conclusion = conclusion.split("## 結論", 1)[1].split("##", 1)[0]
    if pick not in conclusion:
        raise ValueError(f"{source}: 標示的建議項 {pick} 跟 Agent 的結論不一致")
    if {r["column"] for r in rows if "loss" in r} != set(candidates):
        raise ValueError(f"{source}: 排名表的候選跟 Agent 的候選清單不一致")
    by = {r["verdict"]: r for r in rows}
    rejected = " ".join(p["comment"] for tool, p in calls if tool == "reviewing" and not p["pass"])
    return {
        "source": source,
        "seconds": round(sum(json.loads(e.text)["seconds"] for e in entries if e.kind == rec.DELIVERY)),
        "return_rate": re.search(r"退貨率 ([\d.]+)%", question).group(1),
        "pick": by["pick"]["rank"], "alternative": by["flat"]["rank"],
        "limit": f"{float(re.search(r'不得高於 ([0-9.]+)', conclusion).group(1)):.1f}",
        "loss": f"{by['pick']['loss']:.2f}",
        "rows": rows,
        "caught": [r["rank"] for r in rows if r["verdict"] == "noise" and f"{r['column']} 的" in rejected],
    }


def build() -> list[dict]:
    return [dataset(source, n) for source, n in SOURCES]


_ARROWS = """
import { readFileSync } from "node:fs";
const loop = await import(process.argv[1]);
const records = JSON.parse(readFileSync(0, "utf8"));
console.log(JSON.stringify(records.map((r) => loop.toRows(loop.toSteps(loop.eventsFromRecord(r)))
  .map(({ action, from, to, tone, tools }) => ({ action, from, to, tone, ...(tools ? { returned: true } : {}) })))));
"""


def arrows() -> list[list[dict]]:
    """每一份紀錄的箭頭,順序同 SOURCES。"""
    records = [{"entries": [{"index": e.index, "kind": e.kind, "text": e.text, "tool": e.tool}
                            for e in rec.parse((ROOT / "demo_records" / source).read_text(encoding="utf-8")).entries]}
               for source, _ in SOURCES]
    out = subprocess.run(["node", "--input-type=module", "-e", _ARROWS, LOOP.as_uri()],
                         input=json.dumps(records, ensure_ascii=False), capture_output=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


if __name__ == "__main__":
    data = [{**d, "arrows": a} for d, a in zip(build(), arrows())]
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    for d in data:
        print(d["source"], "建議第", d["pick"], "名", d["limit"], d["loss"] + "%", f"{d['seconds']} 秒",
              [r["verdict"] for r in d["rows"]])
