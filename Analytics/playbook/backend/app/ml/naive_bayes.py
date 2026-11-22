"""Pure-Python categorical naive Bayes and binning helpers."""
from __future__ import annotations

import math
from bisect import bisect_right
from typing import Sequence


def yard_class(yards: int) -> int:
    return min(max(yards, 0) // 10, 10)


def catch_class(catches: int) -> int:
    return min(max(catches, 0), 8)


def at_least(proba: Sequence[float], k: int) -> float:
    return float(sum(proba[max(k, 0):]))


def percentile(values: Sequence[float], q: float) -> float:
    """q in [0, 100]; linear interpolation between order statistics."""
    if not values:
        raise ValueError("percentile of empty sequence")
    s = sorted(values)
    pos = (len(s) - 1) * min(max(q, 0.0), 100.0) / 100.0
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(s) - 1)
    return float(s[lo] + (s[hi] - s[lo]) * (pos - lo))


def quantile_edges(values: Sequence[float], k: int) -> list[float]:
    """k-1 cut points at the i/k quantiles."""
    return [percentile(values, 100.0 * i / k) for i in range(1, k)]


def bin_index(value: float, edges: Sequence[float]) -> int:
    """A value equal to an edge falls in the upper bin; result is 0..len(edges)."""
    return bisect_right(edges, value)


class CategoricalNB:
    def __init__(self, n_classes: int, n_bins: Sequence[int], alpha: float = 1.0):
        self.n_classes = n_classes
        self.n_bins = list(n_bins)
        self.alpha = alpha
        self._class_counts = [0] * n_classes
        self._counts = [[[0] * b for _ in range(n_classes)] for b in self.n_bins]
        self._n = 0

    def fit(self, X: Sequence[Sequence[int]], y: Sequence[int]) -> "CategoricalNB":
        if len(X) == 0 or len(X) != len(y):
            raise ValueError("X and y must be non-empty and the same length")
        self._class_counts = [0] * self.n_classes
        self._counts = [[[0] * b for _ in range(self.n_classes)] for b in self.n_bins]
        for row, c in zip(X, y):
            if not 0 <= c < self.n_classes or len(row) != len(self.n_bins):
                raise ValueError("class or row length out of range")
            for j, v in enumerate(row):
                if not 0 <= v < self.n_bins[j]:
                    raise ValueError("feature value out of range")
            self._class_counts[c] += 1
            for j, v in enumerate(row):
                self._counts[j][c][v] += 1
        self._n = len(y)
        return self

    def predict_proba(self, x: Sequence[int]) -> list[float]:
        a = self.alpha
        logs = []
        for c in range(self.n_classes):
            lp = math.log((self._class_counts[c] + a) / (self._n + a * self.n_classes))
            for j, v in enumerate(x):
                lp += math.log(
                    (self._counts[j][c][v] + a)
                    / (self._class_counts[c] + a * self.n_bins[j])
                )
            logs.append(lp)
        m = max(logs)
        exps = [math.exp(l - m) for l in logs]
        t = sum(exps)
        return [e / t for e in exps]
