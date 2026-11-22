"""Receiving-yards floor: naive Bayes model, safe floor, calibration, backtest.

Works only on the ``Example`` rows built by ``receiving_floor`` (no database
access). The backtest is walk-forward: each window fits on its train seasons,
tunes the floor cutoff on its tune season and reports on its test season with
no re-tuning, so tuning data and reported data never overlap.
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.receiving_floor import Example, build_examples, build_upcoming
from app.cache import TTLCache
from app.db.models import Game
from app.ml.naive_bayes import (
    CategoricalNB,
    at_least,
    bin_index,
    catch_class,
    percentile,
    quantile_edges,
    yard_class,
)

YARD_THRESHOLDS = tuple(range(10, 101, 10))
CATCH_THRESHOLDS = tuple(range(2, 9))
CUTOFF_LADDER = (0.90, 0.93, 0.95, 0.97)
TARGET_HIT_RATE = 0.90
MIN_FLOOR_GAMES = 30  # realized floor sample needed before the label can say safe
# (train seasons, tune season, test season)
BACKTEST_WINDOWS = (
    (tuple(range(2021, 2023)), 2023, 2024),
    (tuple(range(2021, 2024)), 2024, 2025),
)

FORM_CAP_PCT = 95.0
EDGE_BINS = 3
FORM_BINS = 4
YARD_CLASSES = 11
CATCH_CLASSES = 9
CALIBRATION_BUCKETS = 10
_EDGE_LABELS = ("tough", "neutral", "soft")


@dataclass
class FloorModel:
    form_cap: float
    edge_edges: list[float]
    form_edges: list[float]
    yards_nb: CategoricalNB
    catches_nb: CategoricalNB


@dataclass
class Prediction:
    yard_probs: dict[int, float]
    catch_probs: dict[int, float]


def form_value(recent_yards: Sequence[int], cap: float) -> float:
    """Median of the last four capped games when five are known, else the capped mean (3+ games)."""
    if len(recent_yards) < 3:
        raise ValueError("form needs at least 3 games")
    capped = [min(float(y), cap) for y in recent_yards]
    if len(capped) >= 5:
        return float(median(capped[-4:]))
    return sum(capped) / len(capped)


def _features(model: FloorModel, ex: Example) -> list[int]:
    form = form_value(ex.recent_yards, model.form_cap)
    return [bin_index(ex.edge, model.edge_edges), bin_index(form, model.form_edges)]


def fit_model(train: Sequence[Example]) -> FloorModel:
    if not train:
        raise ValueError("empty training set")
    if any(e.yards is None or e.catches is None for e in train):
        raise ValueError("training rows need yards and catches")
    cap = percentile([e.yards for e in train], FORM_CAP_PCT)
    edge_edges = quantile_edges([e.edge for e in train], EDGE_BINS)
    form_edges = quantile_edges([form_value(e.recent_yards, cap) for e in train], FORM_BINS)
    yards_nb = CategoricalNB(YARD_CLASSES, [EDGE_BINS, FORM_BINS])
    catches_nb = CategoricalNB(CATCH_CLASSES, [EDGE_BINS, FORM_BINS])
    model = FloorModel(cap, edge_edges, form_edges, yards_nb, catches_nb)
    X = [_features(model, e) for e in train]
    yards_nb.fit(X, [yard_class(e.yards) for e in train])
    catches_nb.fit(X, [catch_class(e.catches) for e in train])
    return model


def predict(model: FloorModel, ex: Example) -> Prediction:
    x = _features(model, ex)
    py = model.yards_nb.predict_proba(x)
    pc = model.catches_nb.predict_proba(x)
    return Prediction(
        yard_probs={t: at_least(py, t // 10) for t in YARD_THRESHOLDS},
        catch_probs={k: at_least(pc, k) for k in CATCH_THRESHOLDS},
    )


def edge_label(model: FloorModel, edge: float) -> str:
    """Higher edge = softer defense."""
    return _EDGE_LABELS[bin_index(edge, model.edge_edges)]


def safe_floor(yard_probs: dict[int, float], cutoff: float) -> int | None:
    passing = [t for t, p in yard_probs.items() if p >= cutoff]
    return max(passing) if passing else None


def floor_hit_rate(
    scored: Sequence[tuple[dict[int, float], int]], cutoff: float
) -> tuple[int, float | None]:
    """(games that got a floor, fraction of those whose actual yards reached it)."""
    hits = []
    for probs, actual in scored:
        floor = safe_floor(probs, cutoff)
        if floor is not None:
            hits.append(actual >= floor)
    return len(hits), (sum(hits) / len(hits) if hits else None)


def tune_cutoff(
    scored: Sequence[tuple[dict[int, float], int]],
    target: float = TARGET_HIT_RATE,
    ladder: Sequence[float] = CUTOFF_LADDER,
) -> float | None:
    for cutoff in ladder:
        n, rate = floor_hit_rate(scored, cutoff)
        if n >= 1 and rate >= target:
            return cutoff
    return None


def calibration_buckets(pairs: Sequence[tuple[float, int]]) -> list[dict]:
    """Pool (predicted probability, 0/1 outcome) pairs into 0.1-wide buckets."""
    sums = [[0, 0.0, 0] for _ in range(CALIBRATION_BUCKETS)]  # n, sum p, sum outcome
    for p, outcome in pairs:
        i = min(int(p * CALIBRATION_BUCKETS), CALIBRATION_BUCKETS - 1)
        sums[i][0] += 1
        sums[i][1] += p
        sums[i][2] += outcome
    out = []
    for i, (n, sp, so) in enumerate(sums):
        if n:
            out.append({
                "low": round(i / CALIBRATION_BUCKETS, 1),
                "high": round((i + 1) / CALIBRATION_BUCKETS, 1),
                "n": n,
                "predicted": sp / n,
                "actual": so / n,
            })
    return out


def evaluate_window(
    train: Sequence[Example], tune: Sequence[Example], test: Sequence[Example],
) -> dict:
    """Fit on train, tune the cutoff on tune, report on test with no re-tuning."""
    model = fit_model(train)
    tune_scored = [(predict(model, e).yard_probs, e.yards) for e in tune]
    cutoff = tune_cutoff(tune_scored)
    used = cutoff if cutoff is not None else CUTOFF_LADDER[0]

    test_preds = [(predict(model, e), e) for e in test]
    floor_games, rate = floor_hit_rate([(p.yard_probs, e.yards) for p, e in test_preds], used)
    yard_pairs = [(p.yard_probs[t], int(e.yards >= t)) for p, e in test_preds for t in YARD_THRESHOLDS]
    catch_pairs = [(p.catch_probs[k], int(e.catches >= k)) for p, e in test_preds for k in CATCH_THRESHOLDS]
    return {
        "games": len(test),
        "tuned": cutoff is not None,
        "cutoff": cutoff,
        "floor_cutoff_used": used,
        "floor_games": floor_games,
        "floor_hit_rate": rate,
        "calibration": {
            "yards": calibration_buckets(yard_pairs),
            "catches": calibration_buckets(catch_pairs),
        },
    }


def _run_window(
    model_rows: Sequence[Example], tune_rows: Sequence[Example], test_rows: Sequence[Example],
    train_seasons: Sequence[int], tune_season: int, test_season: int,
) -> dict:
    return {
        "train_seasons": list(train_seasons),
        "tune_season": tune_season,
        "test_season": test_season,
        **evaluate_window(model_rows, tune_rows, test_rows),
    }


def backtest(examples: Sequence[Example], windows=BACKTEST_WINDOWS) -> dict:
    labelled = [e for e in examples if e.yards is not None and e.catches is not None]
    out = []
    for train_seasons, tune_season, test_season in windows:
        train = [e for e in labelled if e.season in train_seasons]
        tune = [e for e in labelled if e.season == tune_season]
        test = [e for e in labelled if e.season == test_season]
        if train and tune and test:
            out.append(_run_window(train, tune, test, train_seasons, tune_season, test_season))
    return {"windows": out}


# --- report ------------------------------------------------------------------

ACTIVE_NOTE = ("This tool has no injury or inactive data. "
               "Confirm a player is active before using any number.")

# Holds Example lists and report/backtest dicts. league_cache is documented as
# plain scalars only, so the floor gets its own cache.
_floor_cache = TTLCache(ttl=3600.0, maxsize=32)


def clear_floor_cache() -> None:
    _floor_cache.clear()


def season_bounds(session: Session) -> tuple[int, int] | None:
    """(first, latest) season holding regular-season games, or None."""
    lo, hi = session.execute(
        select(func.min(Game.season), func.max(Game.season)).where(Game.phase == "reg")
    ).one()
    return None if lo is None else (lo, hi)


def _all_examples(session: Session, first: int, latest: int) -> list[Example]:
    """One build over the whole history; features only use earlier games, so a
    season-s view is just the rows with season <= s."""
    return _floor_cache.get_or_set(
        ("rf_examples",), lambda: build_examples(session, range(first, latest + 1)))


def _examples_for(session: Session, season: int, bounds: tuple[int, int]) -> list[Example]:
    return [e for e in _all_examples(session, *bounds) if e.season <= season]


def latest_season(session: Session) -> int | None:
    b = season_bounds(session)
    return None if b is None else b[1]


def floor_backtest(session: Session, season: int) -> dict:
    bounds = season_bounds(session)
    if bounds is None or not bounds[0] <= season <= bounds[1]:
        return {"windows": []}
    return _floor_cache.get_or_set(
        ("rf_backtest", season),
        lambda: backtest(_examples_for(session, season, bounds)))


def _live_cutoff(labelled: Sequence[Example], season: int) -> float | None:
    earlier = sorted({e.season for e in labelled if e.season < season})
    if not earlier:
        return None
    tune_season = earlier[-1]
    train = [e for e in labelled if e.season < tune_season]
    tune = [e for e in labelled if e.season == tune_season]
    if not train or not tune:
        return None
    try:
        model = fit_model(train)
        return tune_cutoff([(predict(model, e).yard_probs, e.yards) for e in tune])
    except ValueError:
        return None


def _empty_report(season: int, phase: str) -> dict:
    return {"season": season, "phase": phase, "cutoff": None, "cutoff_used": CUTOFF_LADDER[0],
            "cutoff_source": "default", "safe": False, "verified_season": None, "verified_hit_rate": None,
            "verified_floor_games": None, "games": [], "note": ACTIVE_NOTE}


def _build_report(session: Session, season: int, bounds: tuple[int, int]) -> dict:
    out = _empty_report(season, "reg")
    window_ok = False
    examples = _examples_for(session, season, bounds)
    windows = backtest(examples)["windows"]
    if windows:
        last = windows[-1]
        rate = last["floor_hit_rate"]
        out["verified_season"] = last["test_season"]
        out["verified_hit_rate"] = rate
        out["verified_floor_games"] = last["floor_games"]
        window_ok = (bool(last["tuned"]) and rate is not None
                     and rate >= TARGET_HIT_RATE
                     and last["floor_games"] >= MIN_FLOOR_GAMES)

    upcoming = build_upcoming(session, season)
    if not upcoming:
        return out
    labelled = [e for e in examples
                if e.yards is not None and e.catches is not None]
    if not labelled:
        return out
    model = fit_model(labelled)
    cutoff = _live_cutoff(labelled, season)
    out["cutoff"] = cutoff
    out["cutoff_source"] = "tuned" if cutoff is not None else "default"
    used = cutoff if cutoff is not None else CUTOFF_LADDER[0]
    out["cutoff_used"] = used
    # "Safe" needs the verified window to have tuned AND today's floors to use a tuned cutoff.
    out["safe"] = window_ok and out["cutoff_source"] == "tuned"

    game_ids = {e.game_id for e in upcoming}
    rows = {g.id: g for g in session.scalars(select(Game).where(Game.id.in_(game_ids)))}
    by_game: dict[str, list[dict]] = {}
    for e in upcoming:
        pred = predict(model, e)
        by_game.setdefault(e.game_id, []).append({
            "player_id": e.player_id, "name": e.name, "team": e.team,
            "opponent": e.opponent, "edge_bin": edge_label(model, e.edge),
            "floor": safe_floor(pred.yard_probs, used),
            "yard_probs": {str(t): round(p, 4) for t, p in pred.yard_probs.items()},
            "catch_probs": {str(k): round(p, 4) for k, p in pred.catch_probs.items()},
        })
    games = []
    for gid, receivers in by_game.items():
        g = rows[gid]
        receivers.sort(key=lambda r: (r["floor"] is None, -(r["floor"] or 0), r["name"]))
        games.append({"game_id": gid, "week": g.week, "home": g.home_team,
                      "away": g.away_team, "receivers": receivers})
    games.sort(key=lambda x: (x["week"], x["game_id"]))
    out["games"] = games
    return out


def receiving_floor_report(session: Session, season: int, phase: str) -> dict:
    # Reject everything that is not a valid (season, "reg") pair before a cache
    # key exists, so junk requests cannot evict the expensive examples entry.
    bounds = season_bounds(session)
    if phase != "reg" or bounds is None or not bounds[0] <= season <= bounds[1]:
        return _empty_report(season, phase)
    return _floor_cache.get_or_set(
        ("rf_report", season, phase), lambda: _build_report(session, season, bounds))
