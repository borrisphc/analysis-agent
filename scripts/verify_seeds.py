"""種子驗收 —— 每一組上線用的種子都要通過這裡的每一條。

用法:
    python scripts/verify_seeds.py                 驗白名單,印出表格
    python scripts/verify_seeds.py --scan 1 300    掃一個範圍,挑出可用的種子

「產生新的模擬資料」那顆按鈕只從白名單挑,所以執行期不需要守門與重試 ——
所有把關都在這裡做完。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analysis.acceptance import CRITERIA, check   # noqa: E402


def _print_table(rows: list) -> None:
    head = (f"{'seed':>6} {'問題線':>6} {'對照線':>9} {'退貨率':>5} "
            f"{'答案':<12} {'站名次':>6} {'卡控標準':>8} {'目標線':>6} "
            f"{'其他線':>6} {'良率損失':>8} {'倍數':>6} {'升段':>4} {'首末':>7} {'相關':>7}  結果")
    print(head)
    print("-" * len(head))
    for r in rows:
        flag = "OK" if r["ok"] else "FAIL " + ",".join(r["failed"])
        print(f"{r['seed']:>6} {r.get('bad', ''):>6} {r.get('controls', ''):>9} "
              f"{r.get('rate_pct', ''):>4}% "
              f"{r['answer']:<12} {r['rank']:>6} {r['threshold']:>8} "
              f"{r['n_bad']:>6} {r['n_others']:>6} {r['loss_pct']:>7}% {r['cost_ratio']:>6} "
              f"{r['rise']:>4} {r['delta']:>+6.1f}% {r['corr']:>7}  {flag}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", nargs=2, type=int, metavar=("LO", "HI"))
    ap.add_argument("--out", default=None, help="掃描結果存到哪")
    args = ap.parse_args()

    if args.scan:
        lo, hi = args.scan
        rows = []
        for seed in range(lo, hi + 1):
            try:
                rows.append(check(seed))
            except Exception as exc:                     # noqa: BLE001
                rows.append({"seed": seed, "ok": False, "failed": [f"例外 {exc}"]})
            done = seed - lo + 1
            if done % 20 == 0:
                good = sum(1 for r in rows if r["ok"])
                print(f"  ...掃到 {seed}，通過 {good}/{done}", flush=True)
        good = [r for r in rows if r["ok"]]
        print(f"\n掃 {len(rows)} 個種子，通過 {len(good)} ({len(good)/len(rows)*100:.0f}%)")
        tally: dict = {}
        for r in rows:
            for k in r.get("failed", []):
                tally[k] = tally.get(k, 0) + 1
        print("各條不通過次數:", tally)

        seen, picked = set(), []
        for r in good:
            if r["answer"] in seen:
                continue
            seen.add(r["answer"])
            picked.append(r)
            if len(picked) == 20:
                break
        print(f"\n=== 挑出 {len(picked)} 組，答案各不相同 ===")
        _print_table(picked)
        print("\nSEEDS =", [r["seed"] for r in picked])
        if args.out:
            Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
        return 0 if len(picked) == 20 else 1

    from domain.seeds import SEEDS
    rows = [check(s) for s in SEEDS]
    print(f"=== 白名單 {len(SEEDS)} 組 ===")
    _print_table(rows)
    bad = [r for r in rows if not r["ok"]]
    answers = {r["answer"] for r in rows}
    print(f"\n答案相異: {len(answers)}/{len(rows)}")
    print("全部通過" if not bad else f"**{len(bad)} 組不通過**")
    return 1 if bad or len(answers) != len(rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
