"""Receiving-floor II: weekly walk-forward split over one season's examples.

Model, features, capping and top-coding are the first tab's.
Only the split differs: the latest completed weeks (before the upcoming week) are the test window, the
weeks before them are the (unused) tune split, and every earlier week trains the model.
"""
from __future__ import annotations

from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.receiving_floor import Example, _next_week
from app.analytics.receiving_floor_ii import SEASON, build_examples_ii, build_upcoming_ii
from app.analytics.receiving_floor_model import (
    ACTIVE_NOTE,
    _floor_cache,
    edge_label,
    evaluate_window,
    fit_model,
    predict,
)
from app.db.models import Game

TEST_WEEKS = 3
TUNE_WEEKS = 3
MIN_TRAIN_EXAMPLES = 100  # below this the window is skipped (not verified)


def backtest_weeks(examples: Sequence[Example],
                   before_week: int | None = None) -> dict | None:
    """Walk-forward split. ``before_week`` (the upcoming week) keeps a partly played
    week out of the window; ``None`` uses every labelled week."""
    labelled = [e for e in examples if e.yards is not None and e.catches is not None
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
        ("rf2_examples",), lambda: build_examples_ii(session, SEASON))
    labelled = [e for e in examples if e.yards is not None and e.catches is not None]
    if not labelled:
        return out
    try:
        model = fit_model(labelled)
    except ValueError:
        return out

    out["backtest"] = backtest_weeks(examples, before_week=_next_week(session, SEASON))

    upcoming = build_upcoming_ii(session, SEASON)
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
            "catch_probs": {str(k): round(p, 4) for k, p in pred.catch_probs.items()},
        }))
    games = []
    for gid, items in by_game.items():
        g = rows[gid]
        items.sort(key=lambda kv: kv[0])
        games.append({"game_id": gid, "week": g.week, "home": g.home_team,
                      "away": g.away_team, "receivers": [r for _, r in items]})
    games.sort(key=lambda x: (x["week"], x["game_id"]))
    out["games"] = games
    return out


def receiving_floor_ii_report(session: Session) -> dict:
    return _floor_cache.get_or_set(("rf2_report",), lambda: _build_report(session))
