"""知識庫 — 索引與檢索。

結構照 LangChain FAISS 物件的三個部分,自己組起來(langchain-community 已停止維護):
  * index                —— Meta 的 faiss,只做「存向量」和「找最近的向量」
  * docstore             —— 小段的原文與 metadata(文件 id、類別、標題、所屬段落)
  * index_to_docstore_id —— faiss 裡第幾個向量,對應 docstore 的哪一筆

索引是可重建的衍生品:壞了就照 store 裡的文件重算一次,不必備份。

小段比對、整份交付:索引存的是模型讀得完的小段(chunk.py),拿來找;
撈到之後回傳的是那份文件的全文,同一份不重複。長文件被切開後,只交那一段的話,
模型只拿到其中一節,看不到前後的推理。
"""
from __future__ import annotations

import json
from pathlib import Path

import faiss
import numpy as np

from knowledge import chunk as chunking
from knowledge.embed import Embedder, default_embedder
from knowledge.rerank import Reranker, default_reranker
from knowledge.store import BASE_DIR, Store

INDEX_DIR = "faiss"
INDEX_NAME = "index.faiss"
DOCSTORE_NAME = "docstore.json"
MAPPING_NAME = "index_to_docstore_id.json"

# 每個類別分開算名額。範例的開頭就是題目,跟新題目的相似度天生比分析方法高
# (實測 0.94 對 0.44);只取總分前幾名的話,範例一多就把分析方法全擠出去,模型拿不到方法。
METHOD_K = 2
BACKGROUND_K = 1
EXAMPLE_K = 2
QUOTAS = {"method": METHOD_K, "background": BACKGROUND_K, "example": EXAMPLE_K}   # 也是交付的順序
TOP_K = sum(QUOTAS.values())
METHOD_PREFIX = "分析方法"      # 沒標類別的舊資料:標題以此開頭算方法,其餘算範例
# Bi-Encoder 門檻只擋極端不相干的。43 份語料實測(paraphrase-multilingual-MiniLM):
# 應該撈到的 0.17–0.88、干擾文件 0.33–0.60、不相干的問題(天氣、寫詩)0.19–0.44,
# 三群重疊,任何門檻都分不開 —— 分開它們是 Cross-Encoder 的工作。
MIN_SCORE = 0.15
# 向量檢索:每個類別先取幾份交給 Cross-Encoder。只取總分前幾名的話,範例數量多,
# 會把方法全部擠出候選(實測方法撈中率掉到 5 / 21)。
POOL = {"method": 4, "background": 3, "example": 4}
# Cross-Encoder 分數門檻。實測干擾文件都在 -1.07 以下,應該撈到的九成在 -0.82 以上。
RERANK_MIN = -1.0


class Index:
    def __init__(self, store: Store | None = None,
                 embedder: Embedder | None = None,
                 base_dir: Path | str = BASE_DIR,
                 reranker: Reranker | None = None) -> None:
        """reranker 不給就不做 Rerank(測試、離線建索引時);上線的檢索由 retrieve_cases 帶入。"""
        self.store = store or Store(base_dir)
        self.dir = Path(base_dir) / INDEX_DIR
        self._embedder = embedder
        self._reranker = reranker
        self._loaded = False
        self.index: faiss.Index | None = None
        self.docstore: dict[str, dict] = {}
        self.index_to_docstore_id: list[str] = []

    # ── 對外 ────────────────────────────────────────────────────────
    def add(self, entry_id: str) -> int:
        """把一份已經在 store 裡的文件加進索引。回加了幾小段。"""
        pieces = chunking.split(self.store.text(entry_id))
        if not pieces:
            return 0
        entry = next((e for e in self.store.entries() if e.id == entry_id), None)
        title = entry.title if entry else entry_id
        kind = _kind(entry.kind if entry else "", title)
        vectors = np.ascontiguousarray(
            self.embedder.encode([p.for_matching for p in pieces]), dtype="float32")
        self._load()
        if self.index is None:
            # 向量先正規化過,內積就是 cosine
            self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(vectors)
        for n, piece in enumerate(pieces):
            doc_id = f"{entry_id}#{n}"
            self.docstore[doc_id] = {"text": piece.for_matching, "entry_id": entry_id,
                                     "kind": kind, "title": title,
                                     "source": f"{title} · {piece.label}"}
            self.index_to_docstore_id.append(doc_id)
        self._save()
        return len(pieces)

    def remove(self, entry_id: str) -> int:
        """把一份文件的小段全部拿掉。回拿掉幾段。"""
        self._load()
        drop = [i for i, doc_id in enumerate(self.index_to_docstore_id)
                if self.docstore.get(doc_id, {}).get("entry_id") == entry_id]
        if not drop:
            return 0
        # IndexFlat 移除後,後面的向量往前補位;對照表照同樣的順序收緊
        self.index.remove_ids(np.array(drop, dtype="int64"))
        gone = set(drop)
        for i in drop:
            self.docstore.pop(self.index_to_docstore_id[i], None)
        self.index_to_docstore_id = [d for i, d in enumerate(self.index_to_docstore_id)
                                     if i not in gone]
        self._save()
        return len(drop)

    def search(self, query: str, k: int | None = None) -> list[dict]:
        """三步:Bi-Encoder 門檻與依類別檢索候選 → Cross-Encoder 全文 Rerank 與門檻 → 依類別取名額。
        k 有給就再限制總份數(知識庫頁的試查用)。順序:方法、背景、範例。"""
        return self.search_detail(query, k)["hits"]

    def search_detail(self, query: str, k: int | None = None) -> dict:
        """交出去的(hits),加上沒交出去的裡面最接近的一份(nearest)與名額外的候選(extra)。
        nearest 讓人看得出卡在哪一道門檻:沒過相似度門檻,就是相似度最高的那份;
        過了相似度門檻、沒過 Rerank 門檻,就是 Rerank 分數最高的那份。有交出東西時為 None。
        extra 是候選池裡沒進名額的(含沒過 Rerank 門檻的),依 Rerank 分數排 —— CRAG 判斷
        不夠時往下撈的就是這些。"""
        self._load()
        if not query.strip() or self.index is None or self.index.ntotal == 0:
            return {"hits": [], "nearest": None, "extra": []}
        vector = np.ascontiguousarray(self.embedder.encode([query]), dtype="float32")
        scores, positions = self.index.search(vector, self.index.ntotal)
        # 向量檢索:一份文件的分數 = 它最像的那一小段;每個類別各取 POOL 份
        pools: dict[str, dict[str, tuple[float, dict]]] = {kind: {} for kind in QUOTAS}
        top: tuple[float, dict] | None = None      # 不論門檻,相似度最高的那一份
        for score, pos in zip(scores[0], positions[0]):
            if pos >= 0 and top is None:
                doc = self.docstore.get(self.index_to_docstore_id[pos])
                top = (float(score), doc) if doc else None
            if pos < 0 or score < MIN_SCORE:
                break
            doc = self.docstore.get(self.index_to_docstore_id[pos])
            if doc is None:
                continue
            pool = pools.get(doc["kind"])
            if pool is None or doc["entry_id"] in pool or len(pool) >= POOL[doc["kind"]]:
                continue
            pool[doc["entry_id"]] = (float(score), doc)
            if all(len(pools[kind]) >= cap for kind, cap in POOL.items()):
                break
        reranked = self._rerank(query, pools)
        chosen = []
        for kind, cap in QUOTAS.items():
            items = sorted(pools[kind].items(),
                           key=lambda item: -reranked.get(item[0], item[1][0]))
            if reranked:
                items = [item for item in items if reranked.get(item[0], RERANK_MIN) >= RERANK_MIN]
            chosen += items[:cap]
        if k is not None:
            chosen = chosen[:k]
        hits = [hit for hit in (self._deliver(entry_id, score, doc, reranked.get(entry_id))
                                for entry_id, (score, doc) in chosen) if hit]
        nearest = None
        if not hits:
            if reranked:
                entry_id = max(reranked, key=reranked.get)
                score, doc = next(pools[kind][entry_id] for kind in QUOTAS if entry_id in pools[kind])
                nearest = self._deliver(entry_id, score, doc, reranked[entry_id])
            elif top is not None:
                nearest = self._deliver(top[1]["entry_id"], top[0], top[1])
        taken = {entry_id for entry_id, _ in chosen}
        rest = sorted(((entry_id, score, doc) for kind in QUOTAS
                       for entry_id, (score, doc) in pools[kind].items() if entry_id not in taken),
                      key=lambda item: -reranked.get(item[0], item[1]))
        extra = [hit for hit in (self._deliver(entry_id, score, doc, reranked.get(entry_id))
                                 for entry_id, score, doc in rest) if hit]
        return {"hits": hits, "nearest": nearest, "extra": extra}

    def rebuild(self) -> int:
        """照 store 現有的文件整份重算。索引壞掉或換模型時用。"""
        self._loaded = True
        self.index, self.docstore, self.index_to_docstore_id = None, {}, []
        total = 0
        for entry in self.store.entries():
            total += self.add(entry.id)
        if not total:
            self._save()
        return total

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            self._embedder = default_embedder()
        return self._embedder

    # ── 內部 ────────────────────────────────────────────────────────
    def _rerank(self, query: str, pools: dict) -> dict[str, float]:
        """Cross-Encoder 拿問題對每份候選的全文打分數。沒有 Rerank 模型或出錯就回空,退回 Bi-Encoder 排序。"""
        if self._reranker is None:
            return {}
        ids = [entry_id for kind in QUOTAS for entry_id in pools[kind]]
        texts, kept = [], []
        for entry_id in ids:
            try:
                texts.append(self.store.text(entry_id))
                kept.append(entry_id)
            except KeyError:
                continue
        try:
            return dict(zip(kept, self._reranker.score(query, texts)))
        except Exception:   # noqa: BLE001 —— Rerank 掛了也要交得出東西
            return {}

    def _deliver(self, entry_id: str, score: float, doc: dict,
                 rerank_score: float | None = None) -> dict | None:
        """整份交付:比中的是小段,交出去的是那份文件的全文。"""
        try:
            text = self.store.text(entry_id)
        except KeyError:        # 索引跟語料不同步(檔案被手動刪掉):跳過,不要整個掛掉
            return None
        return {"source": doc["title"], "text": text, "entry_id": entry_id,
                "score": round(score, 4), "matched": doc["source"], "kind": doc["kind"],
                "rerank_score": None if rerank_score is None else round(rerank_score, 4)}

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        paths = [self.dir / name for name in (INDEX_NAME, DOCSTORE_NAME, MAPPING_NAME)]
        if not all(p.is_file() for p in paths):
            return
        # 用位元組讀寫,不交給 faiss 開檔:Windows 上的中文路徑它開不了
        self.index = faiss.deserialize_index(np.frombuffer(paths[0].read_bytes(), dtype="uint8"))
        self.docstore = json.loads(paths[1].read_text(encoding="utf-8"))
        self.index_to_docstore_id = json.loads(paths[2].read_text(encoding="utf-8"))

    def _save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        if self.index is not None:
            (self.dir / INDEX_NAME).write_bytes(faiss.serialize_index(self.index).tobytes())
        else:
            (self.dir / INDEX_NAME).unlink(missing_ok=True)
        (self.dir / DOCSTORE_NAME).write_text(
            json.dumps(self.docstore, ensure_ascii=False), encoding="utf-8")
        (self.dir / MAPPING_NAME).write_text(
            json.dumps(self.index_to_docstore_id, ensure_ascii=False), encoding="utf-8")


def _kind(kind: str, title: str) -> str:
    if kind in QUOTAS:
        return kind
    return "method" if title.startswith(METHOD_PREFIX) else "example"


def method_catalog(store: Store | None = None) -> list[dict]:
    """給 CRAG 的方法清單:知識庫裡所有 kind=method 的文件,各取「標題、適用、不適用」三行。
    全文也一起帶著 —— CRAG 選到沒撈到的方法時,程式直接拿它補進去,不用再查一次。
    知識庫還沒建好時回空,不要讓分析掛掉。"""
    try:
        store = store or Store()
        out = []
        for entry in store.entries():
            if _kind(entry.kind, entry.title) != "method":
                continue
            try:
                text = store.text(entry.id)
            except KeyError:
                continue
            out.append({"entry_id": entry.id, "source": entry.title, "kind": "method",
                        "applies": _line(text, "適用"), "not_applies": _line(text, "不適用"),
                        "text": text})
        return out
    except Exception:   # noqa: BLE001 —— 沒有知識庫也要能分析
        return []


def _line(text: str, label: str) -> str:
    """「適用:」「不適用:」那一行。沒有以它開頭的行,就找開頭幾行裡寫著「不適用」的那句。"""
    lines = [ln.strip() for ln in text.splitlines()]
    for ln in lines:
        if ln.startswith(f"{label}:") or ln.startswith(f"{label}："):
            return ln
    if label == "不適用":
        for ln in lines[:8]:
            if "不適用" in ln:
                return ln
    return ""


def retrieve_cases(query: str, rerank: bool = True) -> dict:
    """給 retriever 節點用:交出去的(hits)與名額外的候選(extra,CRAG 往下撈用)。
    rerank=False 是 Naive RAG:只照向量相似度排、不套 Rerank 門檻(同評估的 A 組)。
    知識庫還沒建好時回空,不要讓分析掛掉。"""
    try:
        detail = Index(reranker=default_reranker() if rerank else None).search_detail(query)
        return {"hits": detail["hits"], "extra": detail["extra"]}
    except Exception:   # noqa: BLE001 —— 沒有知識庫也要能分析
        return {"hits": [], "extra": []}
