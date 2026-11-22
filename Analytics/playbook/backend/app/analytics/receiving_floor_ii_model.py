"""Receiving-floor II: weekly walk-forward split over one season's examples.

Model, features, capping, top-coding and cutoff ladder are the first tab's.
Only the split differs: the latest completed weeks are the test window, the
weeks before them tune the cutoff, and every earlier week trains the model.
"""
from __future__ import annotations

from typing import Sequence

from app.analytics.receiving_floor import Example
from app.analytics.receiving_floor_model import evaluate_window

TEST_WEEKS = 3
TUNE_WEEKS = 3
MIN_TRAIN_EXAMPLES = 100  # below this the window is skipped (not verified)


def backtest_weeks(examples: Sequence[Example]) -> dict | None:
    labelled = [e for e in examples if e.yards is not None and e.catches is not None]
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
