"""L3 — 對模型的六個工具。

契約:
  * 回傳裡不出現資料本體,只出現識別碼與統計數字
  * 不拋例外。錯誤一律回可讀文字,並說明可以怎麼改(讀者是模型)
  * 不回傳判定。回「U% 是 -395」,不回「這欄被排除」;
    回「最長連續上升 9 段」,不回「觸發判異規則」
"""
from __future__ import annotations
import math
from dataclasses import dataclass
import numpy as np
import pandas as pd

from compute.compare import compare_groups as _compare
from compute.dispersion import u_percent as _u
from compute.profile import segment_profile as _profile
from compute.threshold import cut_rates as _cut
from domain.rules import apply_rules, compute_limits
from domain.schema import COLUMNS, LINE_COL, ORDER_COL
from domain.synth import Config, generate, roles_for
from tools.store import Store

OPS = {">": np.greater, ">=": np.greater_equal, "<": np.less,
       "<=": np.less_equal, "==": np.equal, "!=": np.not_equal}
MAX_ROWS_LISTED = 25


def _err(msg: str, hint: str) -> dict:
    return {"error": msg, "hint": hint}


def _finite_median(values) -> float | None:
    vals = sorted(v for v in values if isinstance(v, (int, float)) and math.isfinite(v))
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def _times(value, reference) -> float | None:
    """value 是 reference 的幾倍。算不出來(缺值、無限大、參照為零)回 None,不回 0。"""
    if not isinstance(value, (int, float)) or not math.isfinite(value) or not reference:
        return None
    return round(value / reference, 1)


def _round(value) -> float | None:
    return None if value is None else round(value, 4)


TARGET_GRID = 400     # 在目標線的最小值到最大值之間掃幾格


def threshold_for_rate(values: pd.Series, direction: str, rate: float) -> dict:
    """在目標線自己的分布上掃一遍網格,挑攔截率最貼近 rate 的那個門檻。

    upper 時就是目標線的 (1 - rate) 分位附近。用網格掃而不是直接取分位數,
    是因為要跟標準解一字不差 —— 報告頁的數字就是這樣算出來的。
    """
    if direction not in ("upper", "lower"):
        raise ValueError(direction)
    vals = values.to_numpy(dtype=float)
    lo, hi = float(values.min()), float(values.max())
    step = (hi - lo) / TARGET_GRID
    grid = [lo + step * i for i in range(TARGET_GRID + 1)]
    # 取到小數第 6 位再比 —— 跟工具回傳的攔截率同一個精度,挑出來的格子才會一致
    rates = [round(float(np.mean(vals > th) if direction == "upper"
                         else np.mean(vals < th)), 6)
             for th in grid]
    best = min(range(len(grid)), key=lambda i: abs(rates[i] - rate))
    return {"threshold": grid[best], "line_cut_rate": round(rates[best], 6),
            "basis": f"在目標線的分布上掃 {TARGET_GRID + 1} 個門檻,取攔截率最貼近 {rate} 的那個"}


def _guard(fn):
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except Exception as exc:  # noqa: BLE001 — 讀者是模型,不能拋
            return _err(
                f"{type(exc).__name__}: {exc}",
                "檢查參數名稱與型別;參數名可用 describe_columns 查,識別碼由 load_dataset 產生",
            )
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


@dataclass(frozen=True)
class Dataset:
    """造好的一份資料。唯讀,可跨工作階段共用 —— 不得原地修改。

    seed 固定,generate() 在任何機器上結果一樣,所以這份東西是「可重算」
    而不是「要保存」。無狀態環境(每次請求可能換一個行程)在模組層造一次,
    所有工作階段共用同一份,只有各自的衍生遮罩才是真的狀態。
    """
    data: pd.DataFrame
    rates: dict
    limits: dict
    # 這組資料的問題產線與兩條對照產線。每組不同;題目本來就會講,不是答案 ——
    # 答案(哪一站哪一項)仍然只在 roles 裡,不進任何工具回傳。
    focus_lines: tuple = ()


def prepare_data(config: Config | None = None) -> Dataset:
    """造一份可共用的資料。造完只准讀,不准改。"""
    data, rates = generate(config)
    data = data.reset_index(drop=True)
    roles = roles_for(config)
    focus = (roles.bad, roles.good_a, roles.good_b)
    reference = data[~data[LINE_COL].isin(focus)]
    return Dataset(data=data, rates=rates, limits=compute_limits(reference),
                   focus_lines=focus)


class Analysis:
    """一次工作階段。資料留在這裡,對外只發識別碼。

    不給 dataset 就自己造一份 —— Analysis() 的行為跟以前完全一樣。
    給了就共用那一份,省下每個工作階段重造一次的記憶體與時間。
    """

    def __init__(self, config: Config | None = None,
                 dataset: Dataset | None = None) -> None:
        prepared = dataset if dataset is not None else prepare_data(config)
        self.store = Store()
        self._root = self.store.put(prepared.data, "全廠")
        self._rates = prepared.rates
        self._limits = prepared.limits
        self._focus = tuple(prepared.focus_lines)

    # ---- 1 ----
    @_guard
    def load_dataset(self, lines: list[str] | None = None) -> dict:
        """載入資料並套用現行 8 條出廠檢驗規則,回一個識別碼。"""
        root = self.store.get(self._root)
        if lines:
            unknown = sorted(set(lines) - set(root[LINE_COL].unique()))
            if unknown:
                return _err(
                    f"沒有這些產線: {unknown}",
                    "產線代號可從不帶參數的 load_dataset 回傳的 lines_sample 取得",
                )
            mask = root[LINE_COL].isin(lines).to_numpy()
            handle = self.store.derive(self._root, mask, "產線 " + ",".join(lines))
        else:
            handle = self._root
        df = self.store.get(handle)
        rules = apply_rules(df, self._limits)
        ids = sorted(df[LINE_COL].unique())
        return {
            "handle": handle,
            "n_rows": len(df),
            "n_lines": len(ids),
            "n_columns": len(COLUMNS),
            "lines_sample": ids[:MAX_ROWS_LISTED],
            "lines_truncated": max(0, len(ids) - MAX_ROWS_LISTED),
            "檢驗結果": {"pass": rules["n_pass"], "fail": rules["n_fail"],
                         "undetermined": rules["n_undetermined"]},
            "rule_status": rules["rule_status"],
            "客戶退貨率": {m: round(self._rates[m], 4) for m in ids
                           if self._rates.get(m, 0) > 0},
            "note": "退貨率是產線層級的,沒有逐件標籤。",
        }

    # ---- 2 ----
    @_guard
    def filter_dataset(self, handle: str, column: str, op: str, value: float) -> dict:
        """依單一條件篩出子集,回新的識別碼。衍生資料只存遮罩,不存副本。"""
        if op not in OPS:
            return _err(f"不支援的運算子 {op}", "可用: " + ", ".join(OPS))
        df = self.store.get(handle)
        if column not in df.columns:
            return _err(f"沒有這一項 {column}", "用 describe_columns 查參數名")
        mask = OPS[op](df[column].to_numpy(), value)
        new = self.store.derive(handle, mask, f"{column} {op} {value}")
        sub = self.store.get(new)
        per = sub[LINE_COL].value_counts().to_dict()
        return {
            "handle": new, "n_rows": len(sub), "from": handle,
            "condition": f"{column} {op} {value}",
            "rows_per_line": dict(list(per.items())[:MAX_ROWS_LISTED]),
            "lines_truncated": max(0, len(per) - MAX_ROWS_LISTED),
        }

    # ---- 3 ----
    @_guard
    def describe_columns(self, handle: str, columns: list[str] | None = None,
                         limit: int = 30) -> dict:
        """每欄的中位數、極值、離散度 U%、缺值數。U% = (max-min)/(2*median)。"""
        df = self.store.get(handle)
        requested = columns or COLUMNS
        unknown = [c for c in requested if c not in df.columns]
        if unknown:
            return _err(f"沒有這些參數: {unknown[:5]}", "參數名形如 sensor_A1、sensor_K3")
        cols = requested[:limit]
        return {
            "handle": handle, "n_rows": len(df), "n_columns_returned": len(cols),
            "columns": [{
                "column": c,
                "median": float(df[c].median()),
                "min": float(df[c].min()),
                "max": float(df[c].max()),
                "u_percent": _u(df[c]),
                "n_missing": int(df[c].isna().sum()),
            } for c in cols],
            "truncated": max(0, len(requested) - limit),
        }

    # ---- 4 ----
    @_guard
    def compare_groups(self, handle_good: str, handle_bad: str, top_n: int = 90) -> dict:
        """兩組逐欄比較,依 |(壞-好)/好| 降冪。離散度隨附,要不要排由你決定。

        u_percent 的高低只有跟其他參數比才有意義,但模型不會自己去比 ——
        實跑時 H 站是多數參數的 10 倍,它照樣判成「正常範圍」。
        所以參照值由這裡算好:全部 120 項的 u_percent 中位數,以及每一列是它的幾倍。
        這是事實不是判定,不標記排除。參照值放在 rows 前面,回傳被截斷時也看得到。
        """
        good, bad = self.store.get(handle_good), self.store.get(handle_bad)
        ranked = _compare(good, bad, COLUMNS)
        ref_good = _finite_median(r.get("u_good") for r in ranked)
        ref_bad = _finite_median(r.get("u_bad") for r in ranked)
        rows = []
        for r in ranked[:max(1, min(top_n, 120))]:
            row = {k: (round(v, 6) if isinstance(v, float) else v) for k, v in r.items()}
            if r.get("available"):
                row["u_good_x_median"] = _times(r.get("u_good"), ref_good)
                row["u_bad_x_median"] = _times(r.get("u_bad"), ref_bad)
            rows.append(row)
        return {
            "handle_good": handle_good, "handle_bad": handle_bad,
            "n_columns_compared": len(COLUMNS), "n_returned": len(rows),
            "ranked_by": "|(median_bad - median_good) / median_good| 降冪",
            "u_percent_reference": {
                "median_u_good": _round(ref_good), "median_u_bad": _round(ref_bad),
                "basis": f"全部 {len(COLUMNS)} 項的 u_percent 中位數;"
                         "每列的 u_*_x_median = 該列 u_percent ÷ 這個中位數",
            },
            "rows": rows,
        }

    # ---- 5 ----
    @_guard
    def evaluate_threshold(self, handle: str, column: str, direction: str,
                           thresholds: list[float] | None = None,
                           lines: list[str] | None = None,
                           target_line: str | None = None,
                           target_rate: float | None = None) -> dict:
        """一組門檻各自的攔截率。direction='upper' 攔高於門檻者,'lower' 反之。

        門檻有兩種給法:
          * thresholds —— 自己給一組門檻(原本的用法)
          * target_line + target_rate —— 「讓這條產線被攔掉這個比例」,門檻由這裡從
            那條產線自己的分布算出來,再照原本的方式在 handle 的範圍算代價。
            模型自己猜門檻時,各候選攔掉問題產線的比例都不一樣,代價就沒辦法比;
            統一在「問題產線攔掉退貨率那麼多」的條件下,比的就只剩全廠代價。
            算法與標準解(analysis/reference.py)是同一份,不是另寫一套。

        handle 裡沒有的產線不能回 0 —— 那個 0 的分母是零,意思是「這份資料裡
        沒有這條產線」,不是「這條產線沒被攔到」。兩者長得一模一樣,而讀的人
        是模型:它會把不存在當成沒誤攔,據此判定門檻只攔問題產線。
        """
        df = self.store.get(handle)
        present = set(df[LINE_COL].unique())
        target = None
        if target_line is not None or target_rate is not None:
            if target_line is None or target_rate is None:
                return _err("target_line 與 target_rate 要一起給",
                            "例如 target_line='L008', target_rate=0.04")
            if not 0 < float(target_rate) < 1:
                return _err(f"target_rate 要在 0 與 1 之間,目前 {target_rate}",
                            "退貨率 4% 就給 0.04")
            if target_line not in present:
                return _err(f"{handle} 裡沒有 {target_line} 的資料",
                            "門檻要從這條產線的分布算,換一個含它的識別碼(全廠最好)")
            target = threshold_for_rate(df[df[LINE_COL] == target_line][column],
                                        direction, float(target_rate))
            thresholds = [target["threshold"]]
        elif not thresholds:
            return _err("沒有門檻可以評估",
                        "給 thresholds,或給 target_line + target_rate 讓工具算門檻")
        if lines:
            missing = [m for m in lines if m not in present]
            if missing:
                return _err(
                    f"{handle} 裡沒有 {', '.join(missing)} 的資料",
                    "攔截率的分母是零,算不出來 —— 這不等於沒被攔到。"
                    "要看誤攔就換一個含這些產線的識別碼:"
                    "load_dataset() 不帶參數載入全廠,或 load_dataset(lines=[...]) 指定。",
                )
            focus = list(lines)
        else:
            # 預設那三條也可能不在這份資料裡,只列真的有的
            focus = [m for m in self._focus if m in present]
        out = []
        for th in thresholds:
            res = _cut(df, column, direction, float(th), LINE_COL)
            per = res["per_group"]
            ranked = sorted(per.items(), key=lambda kv: -kv[1])
            out.append({
                "threshold": res["threshold"],
                "overall_cut_rate": round(res["overall"], 6),
                "focus_lines": {m: round(per[m], 6) for m in focus},
                "n_lines_with_any_cut": sum(1 for v in per.values() if v > 0),
                "top_affected": [{"line": m, "cut_rate": round(v, 6)}
                                 for m, v in ranked[:10]],
            })
        body = {"handle": handle, "column": column, "direction": direction}
        if target:
            body["target"] = {"line": target_line, "rate": float(target_rate), **target}
        return {**body, "results": out}

    # ---- 6 ----
    @_guard
    def time_profile(self, handle: str, column: str, n_segments: int = 10,
                     baseline: str = "plant",
                     lines: list[str] | None = None) -> dict:
        """把每條產線依生產順序切段,回每段的統計與連續段數。不套判異規則。"""
        df = self.store.get(handle)
        if column not in df.columns:
            return _err(f"沒有這一項 {column}", "用 describe_columns 查參數名")
        targets = lines or sorted(df[LINE_COL].unique())
        if len(targets) > 5:
            return _err(
                f"一次最多 5 條,目前 {len(targets)} 台",
                "用 lines 參數指定,或先用 load_dataset(lines=[...]) 縮小",
            )
        if n_segments < 2:
            return _err(f"n_segments 至少要 2,目前 {n_segments}", "常用 10")
        root = self.store.get(self._root)

        # baseline 打錯字時,舊寫法會被當成產線代號、篩出空集合、
        # 中心線變成 nan,然後所有比較都是 False —— 不報錯但靜默算錯。
        ref_lines = None
        if baseline not in ("plant", "self_early"):
            ref_lines = [x.strip() for x in baseline.split(",") if x.strip()]
            known = set(root[LINE_COL].unique())
            unknown = [m for m in ref_lines if m not in known]
            if not ref_lines or unknown:
                return _err(
                    f"baseline 不認得: {baseline}",
                    "可用 'plant'(全廠中位數)、'self_early'(該產線最前一段)、"
                    "或逗號分隔的產線代號如 'L004,L006'",
                )

        out = {}
        for m in targets:
            sub = df[df[LINE_COL] == m]
            if sub.empty:
                out[m] = _err(f"{m} 在這個識別碼裡沒有資料", "換一個識別碼或產線")
                continue
            if len(sub) < n_segments:
                out[m] = _err(f"{m} 只有 {len(sub)} 列,切不出 {n_segments} 段",
                              "把 n_segments 調小,或換一個列數更多的識別碼")
                continue
            if baseline == "plant":
                center, src = float(root[column].median()), "全廠中位數"
            elif baseline == "self_early":
                early = sub.sort_values(ORDER_COL).head(max(1, len(sub) // n_segments))
                center, src = float(early[column].median()), "該產線最前一段的中位數"
            else:
                center = float(root[root[LINE_COL].isin(ref_lines)][column].median())
                src = f"產線 {ref_lines} 的中位數"
            prof = _profile(sub[column].to_numpy(), sub[ORDER_COL].to_numpy(),
                            n_segments, center)
            prof["baseline_source"] = src
            prof["segments"] = [{k: (round(v, 6) if isinstance(v, float) else v)
                                 for k, v in s.items()} for s in prof["segments"]]
            # 首末變化百分比:分辨「隨生產持續漂移(劣化)」與「固定偏移」的判準。
            # 絕對變化量要模型自己判斷大不大,實跑時同一組數字被讀出兩種結論
            first, last = prof["segments"][0]["median"], prof["segments"][-1]["median"]
            prof["delta_pct_first_to_last"] = ((last - first) / abs(first) * 100.0
                                               if first else 0.0)
            out[m] = prof
        return {"handle": handle, "column": column, "baseline": baseline,
                "per_line": out}
