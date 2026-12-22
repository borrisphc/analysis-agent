"""把最終評估(資料組 1、6 共 81 次)整理成一份彙總,並把每筆重播的對錯寫進 replays.json。

輸入是 merge 好的評估資料夾(不進版控,要在跑過評估的機器上執行);第二個是本機模型基準(可省略):
    python -m scripts.export_performance eval_results/20261019_final_s01_s06 eval_results/20261022_qwen35_merged

輸出:
  * eval_reports/performance.json —— 三種模式的各項指標;有給本機模型基準時加 baseline
  * demo_records/replays.json 每筆加 correct(Correctness;幻覺題看 Hallucination)與 answered(一律看 Correctness)

畫面上的數字由 scripts/export_docs_numbers.py 從這兩份與逐字紀錄算出來。

數字的算法跟 eval_reports/final_seeds_01_06.md 同一套(重用 eval_agent 的 _pick / _rate 邏輯),
兩邊才不會對不上。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import eval_agent as ea   # noqa: E402

OUT = ROOT / "eval_reports" / "performance.json"
REPLAYS = ROOT / "demo_records" / "replays.json"
REPORT = "eval_reports/final_seeds_01_06.md"
# 本機模型基準:Agent 模型換成本機 qwen3.5:9b,其餘同 C 組。重播檔在 demo_records/qwen35_9b/,不登記到 replays.json
BASELINE_REPORT = "eval_reports/qwen35_9b_seeds_01_06.md"
BASELINE_MODEL = "qwen3.5:9b"
BASELINE_DIR = "qwen35_9b"
ANNOTATIONS = ROOT / "demo_records" / "annotations.json"

# 評估的組別代號 → 畫面的模式代號(shells/api/routes/chat.py 的 MODES)
MODE_OF = {"A": "naive", "B": "rerank", "C": "crag"}
# 每筆重播是哪一輪:評估資料夾 → 第幾次
ROUND_OF = {
    "20261016_174213_run": 1, "20261016_173148_run": 1, "20261016_094808_run": 1, "20261016_180247_run": 1,
    "20261017_132401_run": 2, "20261017_142022_run": 3,
    "20261019_000541_run": 1, "20261019_001239_run": 2, "20261019_002033_run": 3,
}
# 判分範例:資料組 1、第三輪、主題目、Corrective RAG
EXAMPLE = {"source": "20261017_142022_run", "seed": 1, "question": "hitl_main", "group": "C"}

CORE = [   # (官方分類, 評估器, 評估內容, 判定方式, 指標)
    ("RAG · Correctness／Agent · Final response", "CORRECTNESS_PROMPT",
     "Agent 的最終答案是否正確", "LLM-as-judge：與正解比對", "correctness"),
    ("RAG · Relevance", "RAG_HELPFULNESS_PROMPT",
     "正面回應 User 提問，而非答非所問", "LLM-as-judge：與提問比對", "helpfulness"),
    ("RAG · Groundedness", "RAG_GROUNDEDNESS_PROMPT",
     "最終答案是否都有依據，沒有編造", "LLM-as-judge：與交給 analyst 的文件＋工具回傳比對", "groundedness"),
    ("RAG · Retrieval relevance", "RAG_RETRIEVAL_RELEVANCE_PROMPT",
     "交給 analyst 的文件是否與問題相關", "LLM-as-judge：與提問比對", "retrieval_relevance_given"),
    ("Agent · Trajectory（沒有漏做步驟）", "create_trajectory_match_evaluator（superset）",
     "Agent 是否做完解題該做的每個步驟", "程式比對：工具呼叫與標準解", "trajectory_superset"),
    ("Agent · Trajectory（解題過程合理）", "TRAJECTORY_ACCURACY_PROMPT_WITH_REFERENCE",
     "Agent 的解題過程是否合理", "LLM-as-judge：工具呼叫與標準解比對", "trajectory_judge"),
]
# 判分範例那五個 LLM 指標:(指標, 名稱, openevals 的建構函式, prompt, 裁判看到的輸入)
JUDGED = [
    ("correctness", "Correctness", "create_llm_as_judge", "CORRECTNESS_PROMPT", "提問、最終回答、正解"),
    ("helpfulness", "Relevance", "create_llm_as_judge", "RAG_HELPFULNESS_PROMPT", "提問、最終回答"),
    ("groundedness", "Groundedness", "create_llm_as_judge", "RAG_GROUNDEDNESS_PROMPT",
     "最終回答、交給 analyst 的文件＋原始工具回傳"),
    ("retrieval_relevance_given", "Retrieval relevance", "create_llm_as_judge", "RAG_RETRIEVAL_RELEVANCE_PROMPT",
     "提問、交給 analyst 的文件"),
    ("trajectory_judge", "Trajectory（LLM-as-judge）", "create_trajectory_llm_as_judge",
     "TRAJECTORY_ACCURACY_PROMPT_WITH_REFERENCE", "工具呼叫順序、標準解"),
]


def _score(v):
    return v.get("score") if isinstance(v, dict) else v


def answer_metric(question: str) -> str:
    """答對與否:幻覺題看 Hallucination,其餘看 Correctness。"""
    return "hallucination" if question.startswith("halluc") else "correctness"


def rate(vals: list) -> dict:
    vals = [bool(v) for v in vals if v is not None]
    return {"pass": sum(vals), "n": len(vals)}


def build(folder: Path) -> tuple[dict, dict, dict]:
    data = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    scores = json.loads((folder / "scores.json").read_text(encoding="utf-8"))
    runs = data["runs"]
    groups = [g for g in ea.GROUPS if g in data["meta"]["groups"]]

    def pick(group, metric, keep=lambda r: True):
        return [_score(scores.get(r["id"], {}).get(metric)) for r in runs if r["group"] == group and keep(r)]

    def per_mode(fn):
        return {MODE_OF[g]: fn(g) for g in groups}

    def answered(g, keep=lambda r: True):
        return rate([_score(scores.get(r["id"], {}).get(answer_metric(r["question"])))
                     for r in runs if r["group"] == g and keep(r)])

    def avg(g, fn):
        vals = [fn(r) for r in runs if r["group"] == g]
        return sum(vals) / len(vals)

    seeds = sorted({r["seed"] for r in runs})
    perf = {
        "report": REPORT,
        "runs": len(runs),
        "agent_model": f"{data['meta']['model']}(供應商 {data['meta']['provider']})",
        "judge": ea._judged_by(scores),
        "scale": ea._scale(runs),
        "modes": [{"id": MODE_OF[g], "name": ea.GROUPS[g][0]} for g in groups],
        "core": [{"label": label, "evaluator": evaluator, "what": what, "how": how,
                  "values": per_mode(lambda g, m=metric: rate(pick(g, m)))}
                 for label, evaluator, what, how, metric in CORE],
        "usage": {
            "input_tokens": per_mode(lambda g: round(avg(g, lambda r: r["usage"]["input"]))),
            "seconds": per_mode(lambda g: round(avg(g, lambda r: r["seconds"]), 1)),
            "incomplete": per_mode(lambda g: sum(1 for r in runs if r["group"] == g and r["outcome"] != ea.rec.FINISHED)),
            "n": sum(1 for r in runs if r["group"] == groups[0]),
        },
        "overall": per_mode(answered),
        "hallucination": per_mode(lambda g: rate(pick(g, "hallucination"))),
        # 程式比對:這題該讀的分析方法,有沒有在交給 analyst 的文件裡(Retrieval relevance 分不出三組時看這個)
        "method_given": per_mode(lambda g: rate(pick(g, "method_given"))),
        "main_by_seed": {str(s): per_mode(lambda g, s=s: answered(g, lambda r: r["seed"] == s and r["question"] == "hitl_main"))
                         for s in seeds},
        "by_question": [{"key": k, "metric": "未產生幻覺（Hallucination）" if k.startswith("halluc") else "Correctness",
                         "values": per_mode(lambda g, k=k: answered(g, lambda r: r["question"] == k))}
                        for k in ea.QUESTION_KEYS if any(r["question"] == k for r in runs)],
    }

    ex = next(r for r in runs if r["source"] == EXAMPLE["source"] and r["seed"] == EXAMPLE["seed"]
              and r["question"] == EXAMPLE["question"] and r["group"] == EXAMPLE["group"])
    entry = scores[ex["id"]]
    perf["judge_example"] = {
        "seed": EXAMPLE["seed"], "round": ROUND_OF[EXAMPLE["source"]], "mode": MODE_OF[EXAMPLE["group"]],
        "question": ea.questions(EXAMPLE["seed"])[EXAMPLE["question"]]["text"],
        "reference": ea.reference_answer(EXAMPLE["question"], ea.truth(EXAMPLE["seed"])),
        "items": [{"metric": name, "builder": builder, "prompt": prompt, "inputs": inputs,
                   "score": bool(entry[key]["score"]),
                   "comment": entry[key]["comment"].split("Thus, the score should be")[0].strip()}
                  for key, name, builder, prompt, inputs in JUDGED],
    }

    verdict, answered_right = {}, {}
    for r in runs:
        rnd = ROUND_OF.get(r["source"])
        if rnd is not None:
            verdict[(r["seed"], r["question"], r["group"], rnd)] = _score(scores[r["id"]].get(answer_metric(r["question"])))
            answered_right[(r["seed"], r["question"], r["group"], rnd)] = _score(scores[r["id"]].get("correctness"))
    return perf, verdict, answered_right


def build_baseline(folder: Path) -> dict:
    """本機模型基準(只有 C 組):對照用的數字,加上每次執行的重播(對錯與錯因)。
    錯因標籤寫在 demo_records/annotations.json,跟重播的紅字註解放在一起。"""
    data = json.loads((folder / "results.json").read_text(encoding="utf-8"))
    scores = json.loads((folder / "scores.json").read_text(encoding="utf-8"))
    runs = data["runs"]
    notes = json.loads(ANNOTATIONS.read_text(encoding="utf-8")).get("items", {})

    def verdict(r):
        return _score(scores[r["id"]].get(answer_metric(r["question"])))

    replays = []
    for r in runs:
        rnd = int(r["source"].split("_r")[1].split("_")[0])     # 20261022_qwen35_r2_s01 → 2
        file = f"{BASELINE_DIR}/C/{r['question']}/s{r['seed']:02d}_r{rnd}.md"
        if not (ROOT / "demo_records" / file).is_file():
            raise SystemExit(f"找不到重播檔 demo_records/{file}")
        replays.append({"key": r["question"], "seed": r["seed"], "round": rnd, "id": f"demo:{file}",
                        "correct": bool(verdict(r)), "reason": notes.get(file, {}).get("reason")})
    replays.sort(key=lambda x: (ea.QUESTION_KEYS.index(x["key"]), x["seed"], x["round"]))
    return {
        "report": BASELINE_REPORT, "model": BASELINE_MODEL, "runs": len(runs),
        "correctness": rate([_score(scores[r["id"]].get("correctness")) for r in runs]),
        "main": rate([verdict(r) for r in runs if r["question"] == "hitl_main"]),
        "hallucination": rate([_score(scores[r["id"]].get("hallucination")) for r in runs]),
        "seconds": round(sum(r["seconds"] for r in runs) / len(runs), 1),
        "incomplete": sum(1 for r in runs if r["outcome"] != ea.rec.FINISHED),
        "replays": replays,
    }


def main(argv: list[str]) -> int:
    folder = ROOT / (argv[0] if argv else "eval_results/20261019_final_s01_s06")
    perf, verdict, answered_right = build(folder)
    if len(argv) > 1:
        perf["baseline"] = build_baseline(ROOT / argv[1])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(perf, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    d = json.loads(REPLAYS.read_text(encoding="utf-8"))
    missing = []
    for it in d["items"]:
        key = (it["seed"], it["key"], it.get("group", ""), it.get("round", 0))
        v = verdict.get(key)
        if v is None:
            missing.append(it["file"])
        else:
            it["correct"] = bool(v)
            it["answered"] = bool(answered_right[key])
    REPLAYS.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"performance.json:{perf['runs']} 次;重播 {len(d['items'])} 筆,對不上 {len(missing)} 筆 {missing[:3]}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
