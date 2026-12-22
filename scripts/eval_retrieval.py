"""量檢索品質:只用 Bi-Encoder、加 Cross-Encoder Rerank、再加 Rerank 門檻,三種做法比一次。

    python -m scripts.eval_retrieval

題目來自原稿 front matter 的評估標註(knowledge/source/):
    should_retrieve  應該撈到這份的問題 → 算「撈中」:這份有沒有出現在交給 LLM 的名額內
    decoy_for        容易誤撈到這份干擾文件的問題 → 算「誤撈」:干擾文件有沒有進名額
另外 8 題完全不相干的問題,看還會交出幾份。

第二張表量 CRAG 補撈的上限(不呼叫 LLM):Rerank 之後沒撈中的,有幾份在候選池裡、
名額外(往下撈拿得到)。「上限」的意思是:補撈的文件交給 CRAG 之後,還要 LLM 判斷有用才會留下。

印出的表格就是 knowledge/rerank_report.md 的「結果」。要先跑過 fetch_model、seed_knowledge。
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import knowledge.index as kb   # noqa: E402
from knowledge.index import QUOTAS, Index   # noqa: E402
from knowledge.rerank import default_reranker   # noqa: E402
from knowledge.store import Store   # noqa: E402
from scripts.seed_knowledge import sources, title_of   # noqa: E402

EXTRA_K = 3          # CRAG 往下撈時,名額外的候選最多拿幾份(跟 orchestrator/nodes/crag.py 一致)

NOISE = ["今天天氣如何", "幫我寫一首詩", "推薦一家好吃的拉麵", "Python 的 list 怎麼排序",
         "明天股市會漲嗎", "你叫什麼名字", "請翻譯成英文:早安", "台北到高雄要多久"]
KIND_LABEL = {"method": "方法", "background": "背景知識", "example": "解題範例"}


def labelled() -> tuple[list, list]:
    ids = {e.title: e for e in Store().entries()}
    right, decoy = [], []
    for path, _kind, meta, body in sources():
        entry = ids[title_of(body, path.stem)]
        right += [(q, entry.id, entry.kind) for q in meta.get("should_retrieve", [])]
        decoy += [(q, entry.id) for q in meta.get("decoy_for", [])]
    return right, decoy


def run(index: Index, right: list, decoy: list) -> dict:
    hit = {k: [0, 0] for k in QUOTAS}
    times = []

    def delivered(q):
        t = time.time()
        ids = [h["entry_id"] for h in index.search(q)]
        times.append(time.time() - t)
        return ids

    for q, eid, kind in right:
        hit[kind][0] += eid in delivered(q)
        hit[kind][1] += 1
    wrong = sum(eid in delivered(q) for q, eid in decoy)
    noise = [len(delivered(q)) for q in NOISE]
    return {"hit": hit, "wrong": wrong, "noise": noise, "median_s": sorted(times)[len(times) // 2]}


def crag_reach(index: Index, right: list) -> dict:
    """CRAG 補撈的上限:沒進名額的,有幾份在名額外的候選(前 EXTRA_K 份)裡。"""
    miss = in_pool = 0
    for q, eid, _kind in right:
        detail = index.search_detail(q)
        if eid in [h["entry_id"] for h in detail["hits"]]:
            continue
        miss += 1
        in_pool += eid in [h["entry_id"] for h in detail["extra"][:EXTRA_K]]
    return {"miss": miss, "in_pool": in_pool}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    reranker = default_reranker()
    if reranker is None:
        print("載不到 Rerank 模型,先跑 python -m scripts.fetch_model")
        return 1
    right, decoy = labelled()
    threshold = kb.RERANK_MIN
    rows = []
    rows.append(("只用 Bi-Encoder", run(Index(), right, decoy)))
    kb.RERANK_MIN = -math.inf
    rows.append(("Bi-Encoder + Cross-Encoder", run(Index(reranker=reranker), right, decoy)))
    kb.RERANK_MIN = threshold
    rows.append((f"Bi-Encoder + Cross-Encoder + Rerank 門檻 {threshold}",
                 run(Index(reranker=reranker), right, decoy)))

    n_right, n_decoy = len(right), len(decoy)
    print(f"應該撈到 {n_right} 題、干擾文件 {n_decoy} 題、不相干 {len(NOISE)} 題\n")
    print("| 做法 | 應該撈到的文件有進名額 | 干擾文件誤撈 | "
          + " | ".join(KIND_LABEL[k] for k in QUOTAS) + " | 不相干問題交出的份數 | 每題中位數秒數 |")
    print("|" + "---|" * (6 + len(QUOTAS) - 1))
    for name, r in rows:
        got = sum(a for a, _ in r["hit"].values())
        kinds = " | ".join(f"{a} / {b}" for a, b in r["hit"].values())
        print(f"| {name} | {got} / {n_right}({got / n_right:.0%}) | {r['wrong']} / {n_decoy} | "
              f"{kinds} | {sum(r['noise'])} | {r['median_s']:.2f} |")

    reach = crag_reach(Index(reranker=reranker), right)
    print(f"\nCRAG 補撈的上限(Rerank 門檻 {threshold} 之後)\n")
    print("| 項目 | 數字 |\n|---|---|")
    print(f"| 應該撈到、但沒進名額 | {reach['miss']} / {n_right} |")
    print(f"| 在候選池裡、名額外(往下撈前 {EXTRA_K} 份拿得到) | {reach['in_pool']} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
