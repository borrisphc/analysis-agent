"""離線預算 20 份報告 —— 執行期不重造資料、不跑守門、不重試。

image 裡就是這一份、CI 驗過的也是這一份,不會有「本機重算跟容器裡不一樣」
的空間。改了模擬器或標準解就要重跑,tests/test_reports.py 會擋。

    python scripts/build_reports.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from analysis.report import build_for_seed        # noqa: E402
from domain.seeds import SEEDS                    # noqa: E402

OUT_DIR = ROOT / "analysis" / "prebuilt"


def render(seed: int) -> dict:
    return build_for_seed(seed).to_dict()


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 先清掉不在白名單裡的。只寫不刪的話,換過幾次白名單之後這裡會積一堆
    # 過期的報告 —— 進版控、進 image,而且讓人以為那些種子還是活的。
    keep = {f"report_{s:03d}.json" for s in SEEDS} | {"index.json"}
    for stale in sorted(p for p in OUT_DIR.glob("*.json") if p.name not in keep):
        stale.unlink()
        print(f"  清掉過期的 {stale.name}")

    total = 0
    for seed in SEEDS:
        data = render(seed)
        path = OUT_DIR / f"report_{seed:03d}.json"
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"),
                          sort_keys=True)
        path.write_text(text, encoding="utf-8")
        total += len(text.encode("utf-8"))
        print(f"  seed {seed:>3}  {data['answer_column']:<12} "
              f"{len(text) / 1024:>6.1f} KB  {path.name}")
    # 索引只放編號。答案在各自的報告檔裡,那條路是給人看的,
    # 不能跟 /api/doc、/api/schema 那條混在一起。
    index = {"seeds": list(SEEDS)}
    (OUT_DIR / "index.json").write_text(
        json.dumps(index, ensure_ascii=False), encoding="utf-8")
    print(f"\n共 {len(SEEDS)} 份，{total / 1024 / 1024:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
