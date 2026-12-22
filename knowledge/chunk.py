"""知識庫 — 切段(只給比對用)。

向量模型一次只讀得到 128 個 token,中文大約 150~200 字,超過的部分算向量時直接被截掉。
照章節切成長段的話,每段只有開頭會被拿去比對,重點寫在後面就撈不到。

所以這裡切成模型讀得完的小段,只拿來「找」;撈到之後,交給模型的是那份文件的全文
(見 index.py),不是這一小段 —— 小段只負責比對,不負責交付,切在哪裡都不影響內容完整。

切法:先照標題分節,每一小段都帶著它所屬的標題(標題本身就是最好的比對線索);
節裡再照換行與句號分句,逐句裝進小段,裝滿就換下一段。一句本身就太長才硬切。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
SENTENCE_END = re.compile("(?<=[。；;！!？?])")   # 。;;!!??
PIECE_CHARS = 120     # 一小段正文的上限。加上標題之後仍在模型讀得完的範圍內


@dataclass(frozen=True)
class Chunk:
    heading: str
    text: str

    @property
    def label(self) -> str:
        return self.heading or "(前言)"

    @property
    def for_matching(self) -> str:
        """拿去算向量的那段文字:標題 + 正文。"""
        return f"{self.heading}\n{self.text}".strip()


def split(markdown: str) -> list[Chunk]:
    """一份文件 → 一串給比對用的小段。"""
    out: list[Chunk] = []
    for heading, body in _by_heading(markdown):
        for piece in _pack(_sentences(body)):
            out.append(Chunk(heading=heading, text=piece))
    return out


def _by_heading(markdown: str) -> list[tuple[str, str]]:
    heading = ""
    buffer: list[str] = []
    out: list[tuple[str, str]] = []
    for line in (markdown or "").splitlines():
        match = HEADING.match(line)
        if match:
            if "".join(buffer).strip():
                out.append((heading, "\n".join(buffer).strip()))
            heading = match.group(2).strip()
            buffer = []
        else:
            buffer.append(line)
    if "".join(buffer).strip():
        out.append((heading, "\n".join(buffer).strip()))
    return out


def _sentences(body: str) -> list[str]:
    units: list[str] = []
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        for part in SENTENCE_END.split(line):
            part = part.strip()
            while len(part) > PIECE_CHARS:          # 一句本身就太長才硬切
                units.append(part[:PIECE_CHARS])
                part = part[PIECE_CHARS:]
            if part:
                units.append(part)
    return units


def _pack(units: list[str]) -> list[str]:
    pieces: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + 1 + len(unit) > PIECE_CHARS:
            pieces.append(current)
            current = unit
        else:
            current = f"{current}\n{unit}" if current else unit
    if current:
        pieces.append(current)
    return pieces
