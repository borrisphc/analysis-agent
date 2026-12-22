"""知識庫 — 語料的存放。

只收出版報告,而且只收人按下入庫的那些。自動入庫等於讓系統自己決定
什麼是好答案,那道關卡要留給人。

一份報告 = 一個 md 檔 + meta.json 裡的一筆。刪掉就是兩邊都刪。
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent / "base"
REPORTS_DIRNAME = "reports"
META_NAME = "meta.json"
SLUG = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")


@dataclass
class Entry:
    id: str
    title: str
    question: str
    added_at: str
    chars: int
    kind: str = ""       # method / background / example;舊資料沒有,由索引依標題推得


class Store:
    def __init__(self, base_dir: Path | str = BASE_DIR) -> None:
        self.base = Path(base_dir)
        self.reports = self.base / REPORTS_DIRNAME

    # ── 讀 ──────────────────────────────────────────────────────────
    def entries(self) -> list[Entry]:
        fields = set(Entry.__dataclass_fields__)
        return [Entry(**{k: v for k, v in item.items() if k in fields}) for item in self._meta()]

    def text(self, entry_id: str) -> str:
        path = self.reports / f"{entry_id}.md"
        if not path.is_file():
            raise KeyError(f"知識庫裡沒有 {entry_id}")
        return path.read_text(encoding="utf-8")

    # ── 寫 ──────────────────────────────────────────────────────────
    def add(self, title: str, text: str, question: str = "", kind: str = "") -> Entry:
        self.reports.mkdir(parents=True, exist_ok=True)
        entry = Entry(id=self._new_id(title), title=title.strip() or "未命名報告",
                      question=question.strip(),
                      added_at=datetime.now().isoformat(timespec="seconds"),
                      chars=len(text), kind=kind)
        (self.reports / f"{entry.id}.md").write_text(text, encoding="utf-8")
        self._write_meta([*self._meta(), asdict(entry)])
        return entry

    def remove(self, entry_id: str) -> bool:
        current = self._meta()
        rest = [item for item in current if item.get("id") != entry_id]
        if len(rest) == len(current):
            return False
        (self.reports / f"{entry_id}.md").unlink(missing_ok=True)
        self._write_meta(rest)
        return True

    # ── 內部 ────────────────────────────────────────────────────────
    def _meta(self) -> list[dict]:
        path = self.base / META_NAME
        if not path.is_file():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
        return data if isinstance(data, list) else []

    def _write_meta(self, items: list[dict]) -> None:
        self.base.mkdir(parents=True, exist_ok=True)
        (self.base / META_NAME).write_text(
            json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def _new_id(self, title: str) -> str:
        """時間戳 + 可讀的一小段。檔名要讓人在檔案總管裡也認得出來。"""
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = SLUG.sub("-", title).strip("-")[:24] or "report"
        taken = {item.get("id") for item in self._meta()}
        candidate = f"{stamp}_{slug}"
        suffix = 2
        while candidate in taken:
            candidate = f"{stamp}_{slug}_{suffix}"
            suffix += 1
        return candidate
