"""Rushing II: naive Bayes for rush yards and carries, weekly walk-forward backtest.

Same features and split as the receiving II model: ``[edge_bin (3), form_bin (4)]``,
the latest completed weeks (before the upcoming week) are the test window, the
weeks before them are the (unused) tune split, and every earlier week trains.
Only the form differs: it is a recency-weighted mean of all earlier games.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.receiving_floor import _next_week
from app.analytics.receiving_floor_ii_model import MIN_TRAIN_EXAMPLES, TEST_WEEKS, TUNE_WEEKS
from app.analytics.receiving_floor_model import (
    ACTIVE_NOTE,
    EDGE_BINS,
    FORM_BINS,
    FORM_CAP_PCT,
    _floor_cache,
    calibration_buckets,
)
from app.analytics.rushing_ii import (
    SEASON, RushExample, build_examples_rush, build_upcoming_rush)
from app.db.models import Game
from app.ml.naive_bayes import (
    CategoricalNB, at_least, bin_index, percentile, quantile_edges, yard_class)

RUSH_YARD_THRESHOLDS = tuple(range(10, 101, 10))
CARRY_THRESHOLDS = (5, 10, 15, 20, 25)
YARD_CLASSES = 11
CARRY_CLASSES = 7          # min(c // 5, 6)
_EDGE_LABELS = ("tough", "neutral", "soft")

# Share of the form weight per recency group, by position p = (i + 0.5) / n.
RECENT_SHARE, MIDDLE_SHARE, OLD_SHARE = 0.5, 0.3, 0.2


def carry_class(carries: int) -> int:
    return min(max(carries, 0) // 5, CARRY_CLASSES - 1)


def recency_weights(n: int) -> list[float]:
    """Weights for ``n`` games, oldest first, summing to 1.

    p >= 0.75 is the recent group (50%), 0.25 <= p < 0.75 the middle (30%),
    the rest the old group (20%); each group splits evenly and empty groups
    are renormalized away.
    """
    if n <= 0:
        raise ValueError("need at least one game")
    groups: list[int] = []  # 0 old, 1 middle, 2 recent
    for i in range(n):
        p = (i + 0.5) / n
        groups.append(2 if p >= 0.75 else 1 if p >= 0.25 else 0)
    share = {0: OLD_SHARE, 1: MIDDLE_SHARE, 2: RECENT_SHARE}
    sizes = {g: groups.count(g) for g in share}
    total = sum(share[g] for g in share if sizes[g])
    return [share[g] / sizes[g] / total for g in groups]


def form_value(recent_yards: Sequence[int], cap: float) -> float:
    """Recency-weighted mean of every earlier game's rush yards, each capped."""
    if len(recent_yards) < 3:
        raise ValueError("form needs at least 3 games")
    weights = recency_weights(len(recent_yards))
    return sum(w * min(float(y), cap) for w, y in zip(weights, recent_yards))


@dataclass
class RushModel:
    form_cap: float
    edge_edges: list[float]
    form_edges: list[float]
    yards_nb: CategoricalNB
    carries_nb: CategoricalNB


@dataclass
class RushPrediction:
    yard_probs: dict[int, float]
    carry_probs: dict[int, float]


def _features(model: RushModel, ex: RushExample) -> list[int]:
    form = form_value(ex.recent_yards, model.form_cap)
    return [bin_index(ex.edge, model.edge_edges), bin_index(form, model.form_edges)]


def fit_model(train: Sequence[RushExample]) -> RushModel:
    if not train:
        raise ValueError("empty training set")
    if any(e.yards is None or e.carries is None for e in train):
        raise ValueError("training rows need yards and carries")
    cap = percentile([e.yards for e in train], FORM_CAP_PCT)
    edge_edges = quantile_edges([e.edge for e in train], EDGE_BINS)
    form_edges = quantile_edges([form_value(e.recent_yards, cap) for e in train], FORM_BINS)
    yards_nb = CategoricalNB(YARD_CLASSES, [EDGE_BINS, FORM_BINS])
    carries_nb = CategoricalNB(CARRY_CLASSES, [EDGE_BINS, FORM_BINS])
    model = RushModel(cap, edge_edges, form_edges, yards_nb, carries_nb)
    X = [_features(model, e) for e in train]
    yards_nb.fit(X, [yard_class(e.yards) for e in train])
    carries_nb.fit(X, [carry_class(e.carries) for e in train])
    return model


def predict(model: RushModel, ex: RushExample) -> RushPrediction:
    x = _features(model, ex)
    py = model.yards_nb.predict_proba(x)
    pc = model.carries_nb.predict_proba(x)
    return RushPrediction(
        yard_probs={t: at_least(py, t // 10) for t in RUSH_YARD_THRESHOLDS},
        carry_probs={k: at_least(pc, k // 5) for k in CARRY_THRESHOLDS},
    )


def edge_label(model: RushModel, edge: float) -> str:
    """Higher edge = softer run defense."""
    return _EDGE_LABELS[bin_index(edge, model.edge_edges)]


def evaluate_window(train: Sequence[RushExample], tune: Sequence[RushExample],
                    test: Sequence[RushExample]) -> dict:
    """Fit on train and report calibration on test (``tune`` is unused)."""
    model = fit_model(train)
    preds = [(predict(model, e), e) for e in test]
    yard_pairs = [(p.yard_probs[t], int(e.yards >= t))
                  for p, e in preds for t in RUSH_YARD_THRESHOLDS]
    carry_pairs = [(p.carry_probs[k], int(e.carries >= k))
                   for p, e in preds for k in CARRY_THRESHOLDS]
    return {
        "games": len(test),
        "calibration": {
            "yards": calibration_buckets(yard_pairs),
            "carries": calibration_buckets(carry_pairs),
        },
    }


def backtest_weeks(examples: Sequence[RushExample],
                   before_week: int | None = None) -> dict | None:
    """Weekly walk-forward split, mirroring ``receiving_floor_ii_model.backtest_weeks``."""
    labelled = [e for e in examples if e.yards is not None and e.carries is not None
                and (before_week is None or e.week < before_week)]
    weeks = sorted({e.week for e in labelled})
    test_weeks = weeks[-TEST_WEEKS:]
    tune_weeks = weeks[-(TEST_WEEKS + TUNE_WEEKS):-TEST_WEEKS]
    train_weeks = weeks[:-(TEST_WEEKS + TUNE_WEEKS)]
    train = [e for e in labelled if e.week in train_weeks]
    tune = [e for e in labelled if e.week in tune_weeks]
    test = [e for e in labelled if e.week in test_weeks]
    if not (train and tune and test) or len(train) < MIN_TRAIN_EXAMPLES:
        return None
    return {
        **evaluate_window(train, tune, test),
        "train_weeks": train_weeks,
        "tune_weeks": tune_weeks,
        "test_weeks": test_weeks,
    }


# --- report ------------------------------------------------------------------

def _empty_report() -> dict:
    return {"season": SEASON, "backtest": None, "games": [], "note": ACTIVE_NOTE}


def _build_report(session: Session) -> dict:
    out = _empty_report()
    examples = _floor_cache.get_or_set(
        ("rush2_examples",), lambda: build_examples_rush(session, SEASON))
    labelled = [e for e in examples if e.yards is not None and e.carries is not None]
    if not labelled:
        return out
    try:
        model = fit_model(labelled)
    except ValueError:
        return out

    out["backtest"] = backtest_weeks(examples, before_week=_next_week(session, SEASON))

    upcoming = build_upcoming_rush(session, SEASON)
    if not upcoming:
        return out
    game_ids = {e.game_id for e in upcoming}
    rows = {g.id: g for g in session.scalars(select(Game).where(Game.id.in_(game_ids)))}
    by_game: dict[str, list[tuple[tuple, dict]]] = {}
    for e in upcoming:
        pred = predict(model, e)
        by_game.setdefault(e.game_id, []).append(((e.team, e.slot), {
            "player_id": e.player_id, "name": e.name, "team": e.team,
            "opponent": e.opponent, "slot": e.slot,
            "edge_bin": edge_label(model, e.edge),
            "yard_probs": {str(t): round(p, 4) for t, p in pred.yard_probs.items()},
            "carry_probs": {str(k): round(p, 4) for k, p in pred.carry_probs.items()},
        }))
    games = []
    for gid, items in by_game.items():
        g = rows[gid]
        items.sort(key=lambda kv: kv[0])
        games.append({"game_id": gid, "week": g.week, "home": g.home_team,
                      "away": g.away_team, "rushers": [r for _, r in items]})
    games.sort(key=lambda x: (x["week"], x["game_id"]))
    out["games"] = games
    return out


def rushing_ii_report(session: Session) -> dict:
    return _floor_cache.get_or_set(("rush2_report",), lambda: _build_report(session))
