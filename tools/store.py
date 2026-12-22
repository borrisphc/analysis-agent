"""L3 — 資料保管。識別碼 ↔ 資料本體。

衍生資料只存 boolean mask,不存副本。
對外只暴露介面,不暴露資料住在哪 —— 換掉落點時 interface.py 不需修改。
"""
from __future__ import annotations
import base64
import numpy as np
import pandas as pd


class Store:
    def __init__(self) -> None:
        self._roots: dict[str, pd.DataFrame] = {}
        self._derived: dict[str, tuple[str, np.ndarray]] = {}
        self._labels: dict[str, str] = {}
        self._issued = 0

    def _next(self, prefix: str) -> str:
        self._issued += 1
        return f"{prefix}{self._issued:03d}"

    def put(self, df: pd.DataFrame, label: str = "root") -> str:
        handle = self._next("ds")
        self._roots[handle] = _clean_index(df)
        self._labels[handle] = label
        return handle

    def derive(self, parent: str, mask: np.ndarray, label: str) -> str:
        if parent not in self:
            raise KeyError(parent)
        parent_mask = self._resolve_mask(parent)
        full = np.zeros(len(self._root_frame(parent)), dtype=bool)
        full[np.flatnonzero(parent_mask)[np.asarray(mask, dtype=bool)]] = True
        handle = self._next("ds")
        self._derived[handle] = (self._root_of(parent), full)
        self._labels[handle] = label
        return handle

    def get(self, handle: str) -> pd.DataFrame:
        if handle in self._roots:
            return self._roots[handle]
        if handle in self._derived:
            root, mask = self._derived[handle]
            return self._roots[root].loc[mask]
        raise KeyError(handle)

    def label(self, handle: str) -> str:
        return self._labels.get(handle, "")

    def nbytes(self, handle: str) -> int:
        """這個識別碼自己佔多少記憶體(衍生的只算 mask)。"""
        if handle in self._roots:
            return int(self._roots[handle].memory_usage(deep=True).sum())
        return int(self._derived[handle][1].nbytes)

    def __contains__(self, handle: str) -> bool:
        return handle in self._roots or handle in self._derived

    def handles(self) -> list[str]:
        return [*self._roots, *self._derived]

    # --- internal ---
    def _root_of(self, handle: str) -> str:
        return handle if handle in self._roots else self._derived[handle][0]

    def _root_frame(self, handle: str) -> pd.DataFrame:
        return self._roots[self._root_of(handle)]

    def _resolve_mask(self, handle: str) -> np.ndarray:
        if handle in self._roots:
            return np.ones(len(self._roots[handle]), dtype=bool)
        return self._derived[handle][1]

    # --- 序列化:給無狀態環境用 ---
    def dump(self) -> dict:
        """把衍生狀態序列化。root 不放進來 —— 它由固定 seed 重算得出。

        遮罩用 packbits 壓成位元再轉 base64。60,000 列的遮罩存成布林陣列是
        60,000 位元組,壓完 7.5 KB —— 這是「衍生只存遮罩」這個設計的紅利。
        """
        return {
            "issued": self._issued,
            "derived": {
                h: {"root": root,
                    "n": int(mask.size),
                    "mask": base64.b64encode(np.packbits(mask)).decode("ascii"),
                    "label": self._labels.get(h, "")}
                for h, (root, mask) in self._derived.items()},
        }

    def load(self, state: dict) -> None:
        """把 dump() 的東西裝回來。

        只裝衍生的部分。root 由呼叫端先 put 好,衍生項目記的 root 識別碼會對到它
        —— 每個 Store 的編號都從 001 開始發,所以對得上。
        """
        for handle, item in (state.get("derived") or {}).items():
            n = int(item["n"])
            packed = np.frombuffer(base64.b64decode(item["mask"]), dtype=np.uint8)
            mask = np.unpackbits(packed)[:n].astype(bool)
            self._derived[handle] = (str(item["root"]), mask)
            self._labels[handle] = str(item.get("label", ""))
        issued = int(state.get("issued", 0))
        if issued > self._issued:
            self._issued = issued


def _clean_index(df: pd.DataFrame) -> pd.DataFrame:
    """索引已經是預設的 0..n-1 就原樣收下,不複製。

    共用的那份資料有幾十 MB,每個工作階段複製一次就白費了。
    reset_index(drop=True) 對已經乾淨的索引是無效功,但它照樣造副本。
    """
    idx = df.index
    if isinstance(idx, pd.RangeIndex) and idx.start == 0 and idx.step == 1:
        return df
    return df.reset_index(drop=True)
