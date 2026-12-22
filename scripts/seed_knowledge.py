"""把 knowledge/source/ 裡的原稿入庫。

    python -m scripts.seed_knowledge            # 新增、更新
    python -m scripts.seed_knowledge --prune    # 另外移除原稿裡已經沒有的文件

原稿依類別放四個資料夾:
    method/      可執行的分析方法(步驟只用現有工具)
    background/  背景知識(現有工具做不到的方法)
    example/     解題範例
    distractor/  干擾文件(用詞相近、任務不同)。入庫時歸在 background,跟背景知識搶同一個名額

每份開頭是 front matter(--- 包起來),寫類別、是否可執行、適用題型與評估標註
(should_retrieve:應該撈到它的問題;decoy_for:容易誤撈到它的問題)。
front matter 不入庫 —— 模型看不到評估標註,入庫的只有正文。

knowledge/base/(入庫後的文件與索引)整包進版控、跟著 image 走,所以這支
只在改了原稿之後,在本機跑一次,再把 knowledge/base/ 一起 commit。

同標題、內容與類別都一樣就跳過;有改就把舊的拿掉、換成新的。跑幾次結果都一樣。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from knowledge.index import Index   # noqa: E402
from knowledge.store import Store   # noqa: E402

SOURCE_DIR = ROOT / "knowledge" / "source"
# 資料夾 → 入庫的類別
FOLDERS = {"method": "method", "background": "background",
           "example": "example", "distractor": "background"}
LIST_KEYS = ("should_retrieve", "decoy_for")


def title_of(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if line.startswith("#"):
            return line.lstrip("#").strip()
    return fallback


def parse(text: str) -> tuple[dict, str]:
    """原稿 → (front matter, 正文)。front matter 只有「鍵: 值」與「- 清單項目」兩種寫法。"""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text
    meta: dict = {}
    key = None
    for i, line in enumerate(lines[1:], start=1):
        stripped = line.strip()
        if stripped == "---":
            return meta, "".join(lines[i + 1:])
        if stripped.startswith("- ") and key in LIST_KEYS:
            meta[key].append(stripped[2:].strip())
        elif ":" in stripped:
            key, _, value = stripped.partition(":")
            key, value = key.strip(), value.strip()
            meta[key] = [] if key in LIST_KEYS else value
    return {}, text            # 沒有收尾的 ---:整份當正文


def sources() -> list[tuple[Path, str, dict, str]]:
    """所有原稿:(路徑, 入庫類別, front matter, 正文)。"""
    out = []
    for folder, kind in FOLDERS.items():
        for path in sorted((SOURCE_DIR / folder).glob("*.md")):
            meta, body = parse(path.read_text(encoding="utf-8"))
            out.append((path, kind, meta, body))
    return out


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    prune = "--prune" in (argv if argv is not None else sys.argv[1:])
    store = Store()
    index = Index(store=store)
    existing = {e.title: e for e in store.entries()}
    titles = set()
    for path, kind, _meta, body in sources():
        title = title_of(body, path.stem)
        titles.add(title)
        old = existing.get(title)
        if old and old.kind == kind and store.text(old.id) == body:
            print(f"已經是最新版,跳過:{title}")
            continue
        if old:
            index.remove(old.id)
            store.remove(old.id)
            print(f"內容有改,換掉舊版:{title}")
        entry = store.add(title, body, kind=kind)
        try:
            chunks = index.add(entry.id)
        except RuntimeError as exc:
            # 索引建不起來(通常是向量模型沒抓)就收回,不留查不到的孤兒
            store.remove(entry.id)
            print(f"入庫失敗:{title} —— {exc}\n先跑 python -m scripts.fetch_model")
            return 1
        print(f"入庫:{title}({chunks} 塊)")
    if prune:
        for title, entry in existing.items():
            if title not in titles:
                index.remove(entry.id)
                store.remove(entry.id)
                print(f"原稿裡沒有,移除:{title}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
