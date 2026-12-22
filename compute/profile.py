"""L2 — 時間分段統計。

不做判定: 不套 Nelson rule,不說「異常」。
回「最長連續上升 9 段」這種事實,判定歸上層,決定歸人。
"""
import numpy as np
import pandas as pd


def _longest_run(flags) -> int:
    best = run = 0
    for f in flags:
        run = run + 1 if f else 0
        best = max(best, run)
    return int(best)


def segment_profile(values, order, n_segments: int, center: float) -> dict:
    s = pd.Series(np.asarray(values, dtype=float)).iloc[np.argsort(np.asarray(order))]
    chunks = np.array_split(s.to_numpy(), n_segments)
    segments = [{
        "index": i,
        "n": int(len(c)),
        "median": float(np.median(c)),
        "std": float(np.std(c, ddof=1)) if len(c) > 1 else 0.0,
        "n_above_center": int((c > center).sum()),
        "n_below_center": int((c < center).sum()),
    } for i, c in enumerate(chunks)]

    medians = [seg["median"] for seg in segments]
    return {
        "center": float(center),
        "n_segments": int(n_segments),
        "segments": segments,
        "longest_rising_run": _longest_run(np.diff(medians) > 0),
        "longest_run_above_center": _longest_run([m > center for m in medians]),
        "delta_first_to_last": float(medians[-1] - medians[0]),
    }
