"""Top-2 RBs per team, 2026 only (rushing II dataset, model and report)."""
import itertools

import pytest
from sqlalchemy import update

from app.analytics.rushing_ii import (
    MIN_PLAYER_GAMES, RANK_GAMES, SEASON, TOP_N, RushExample,
    build_examples_rush, build_upcoming_rush)
from app.analytics.rushing_ii_model import (
    backtest_weeks, carry_class, form_value, recency_weights, rushing_ii_report)
from app.db.models import Game, Play, Player, PlayerGameStat

_play_ids = itertools.count(1)
_GAPS = [("left", "end"), ("left", "tackle"), ("left", "guard"), ("middle", None),
         ("right", "guard"), ("right", "tackle"), ("right", "end")]


def _game(s, week, home, away, status="final", season=SEASON):
    gid = f"{season}_{week:02d}_{away}_{home}"
    s.add(Game(id=gid, season=season, phase="reg", week=week,
               home_team=home, away_team=away, status=status))
    return gid


def _stat(s, gid, pid, team, att, yds):
    s.add(PlayerGameStat(game_id=gid, player_id=pid, team=team, rush_att=att, rush_yds=yds))


def _run(s, gid, off, deff, loc, gap, rusher=None, epa=0.1):
    s.add(Play(game_id=gid, play_id=next(_play_ids), posteam=off, defteam=deff,
               play_type="run", run_location=loc, run_gap=gap, rusher_id=rusher,
               yards_gained=4.0, touchdown=False, epa=epa, success=epa > 0))


def _pass(s, gid, off, deff):
    s.add(Play(game_id=gid, play_id=next(_play_ids), posteam=off, defteam=deff,
               play_type="pass", pass_location="left", pass_depth="short", yards_gained=9.0,
               touchdown=False, interception=False, epa=5.0, success=True))


def _player(s, pid, position="RB", rookie_year=None):
    s.add(Player(id=pid, name=f"Name {pid}", position=position, team="AAA",
                 rookie_year=rookie_year))


def _seed(s, rows, *, weeks=(1, 2, 3, 4), target_rows=None, target_status="final"):
    """AAA hosts O<w> in ``weeks``; BBB's defense plays D<w>; the target game
    (AAA hosts BBB) is the week after. ``rows``: pid -> {week: (carries, yards)}."""
    pids = list(rows)
    for week in weeks:
        gid = _game(s, week, "AAA", f"O{week}")
        _run(s, gid, "AAA", f"O{week}", "middle", None, epa=-0.2)
        for i, pid in enumerate(pids):
            if week in rows[pid]:
                att, yds = rows[pid][week]
                _stat(s, gid, pid, "AAA", att, yds)
                loc, gap = _GAPS[i % len(_GAPS)]
                _run(s, gid, "AAA", f"O{week}", loc, gap, rusher=pid, epa=0.1 * (i + 1))
        gid = _game(s, week, f"D{week}", "BBB")
        _run(s, gid, f"D{week}", "BBB", "left", "end", epa=0.3)
        _run(s, gid, f"D{week}", "BBB", "right", "tackle", epa=0.8)
        _run(s, gid, f"D{week}", "BBB", "middle", None, epa=-0.4)
    target = _game(s, max(weeks) + 1, "AAA", "BBB", status=target_status)
    if target_status == "final":
        for pid, (att, yds) in (target_rows or {p: (10, 50) for p in pids}).items():
            _stat(s, target, pid, "AAA", att, yds)
            _run(s, target, "AAA", "BBB", "middle", None, rusher=pid, epa=1.5)
    s.commit()
    return target


def _four(att, yds=40):
    return {w: (att, yds) for w in (1, 2, 3, 4)}


def _slots(examples, gid):
    return [(e.player_id, e.slot) for e in examples if e.game_id == gid and e.team == "AAA"]


def test_constants():
    assert (SEASON, TOP_N, RANK_GAMES, MIN_PLAYER_GAMES) == (2026, 2, 4, 3)


def test_top2_by_carries_ties_by_yards_then_id(session):
    for pid in ("R1", "R2", "R3", "R4"):
        _player(session, pid)
    rows = {"R1": _four(15), "R2": _four(10, 90), "R3": _four(10, 60), "R4": _four(10, 60)}
    target = _seed(session, rows)
    assert _slots(build_examples_rush(session), target) == [("R1", 1), ("R2", 2)]


def test_tie_on_carries_and_yards_goes_to_lower_player_id(session):
    for pid in ("00-B", "00-A", "00-C"):
        _player(session, pid)
    rows = {"00-C": _four(20), "00-B": _four(10), "00-A": _four(10)}
    target = _seed(session, rows)
    assert _slots(build_examples_rush(session), target) == [("00-C", 1), ("00-A", 2)]


def test_rank_ignores_the_game_itself_and_later_games(session):
    for pid in ("R1", "R2", "R3"):
        _player(session, pid)
    target = _seed(session, {"R1": _four(15), "R2": _four(10), "R3": _four(5)})

    def snapshot():
        return [(e.player_id, e.slot, e.edge, e.recent_yards)
                for e in build_examples_rush(session) if e.game_id == target]

    before = snapshot()
    assert [p for p, *_ in before] == ["R1", "R2"]
    session.execute(update(PlayerGameStat).where(PlayerGameStat.game_id == target,
                                                 PlayerGameStat.player_id == "R3")
                    .values(rush_att=60, rush_yds=400))
    later = _game(session, 6, "AAA", "O6")
    _stat(session, later, "R3", "AAA", 50, 300)
    _run(session, later, "AAA", "O6", "left", "end", rusher="R3", epa=3.0)
    session.commit()
    assert snapshot() == before


def test_non_rbs_and_rookies_never_take_a_slot(session):
    _player(session, "WR1", position="WR")
    _player(session, "QB1", position="QB")
    _player(session, "ROOK", rookie_year=SEASON)
    _player(session, "R1")
    _player(session, "R2")
    rows = {"WR1": _four(30), "QB1": _four(25), "ROOK": _four(20),
            "R1": _four(5), "R2": _four(3)}
    target = _seed(session, rows)
    assert _slots(build_examples_rush(session), target) == [("R1", 1), ("R2", 2)]


def test_dropped_ranked_player_leaves_slot_empty(session):
    for pid in ("R1", "R2", "R3"):
        _player(session, pid)
    # R1 has only 2 earlier games, so he is ranked 1st but dropped; R3 stays 3rd (unranked).
    rows = {"R1": {3: (30, 100), 4: (30, 100)}, "R2": _four(10), "R3": _four(8)}
    target = _seed(session, rows)
    assert _slots(build_examples_rush(session), target) == [("R2", 2)]


def test_edge_uses_run_gaps_only(session):
    _player(session, "R1")
    target = _seed(session, {"R1": _four(10)})

    def edges():
        return [e.edge for e in build_examples_rush(session) if e.game_id == target]

    (before,) = edges()
    # Pass plays, however loud, do not move the edge.
    for week in (1, 2, 3, 4):
        _pass(session, f"{SEASON}_{week:02d}_O{week}_AAA", "AAA", f"O{week}")
        _pass(session, f"{SEASON}_{week:02d}_BBB_D{week}", f"D{week}", "BBB")
    session.commit()
    assert edges() == [before]
    # Run plays against BBB's defense in R1's gap do.
    for _ in range(6):
        _run(session, f"{SEASON}_01_BBB_D1", "D1", "BBB", "left", "end", epa=-3.0)
    session.commit()
    assert edges() != [before]


def test_thin_team_history_gives_no_examples(session):
    _player(session, "R1")
    _seed(session, {"R1": {1: (10, 40), 2: (10, 40)}}, weeks=(1, 2))
    assert build_examples_rush(session) == []


def test_missing_rush_att_counts_as_zero(session):
    for pid in ("R1", "R2"):
        _player(session, pid)
    session.add(PlayerGameStat(game_id=_game(session, 1, "AAA", "O1"), player_id="R1",
                               team="AAA", rush_att=None, rush_yds=None))
    session.commit()
    rows = {"R1": {2: (10, 40), 3: (10, 40), 4: (10, 40)}, "R2": _four(5)}
    _seed(session, rows, weeks=(2, 3, 4))  # week 1 above is a partial extra; must not crash
    build_examples_rush(session)


def test_upcoming_needs_a_row_in_latest_completed_game(session):
    for pid in ("R1", "R2"):
        _player(session, pid)
    rows = {"R1": _four(15), "R2": {1: (10, 40), 2: (10, 40), 3: (10, 40)}}
    _seed(session, rows, target_status="scheduled")
    up = build_upcoming_rush(session)
    assert [(e.player_id, e.slot, e.yards) for e in up] == [("R1", 1, None)]


# --- recency weights ---------------------------------------------------------

@pytest.mark.parametrize("n, expected", [
    (3, [0.2, 0.3, 0.5]),
    (4, [0.2, 0.15, 0.15, 0.5]),
    (8, [0.1, 0.1, 0.075, 0.075, 0.075, 0.075, 0.25, 0.25]),
    (1, [1.0]),
    (2, [0.375, 0.625]),   # old group empty: 0.3 and 0.5 renormalized
])
def test_recency_weights(n, expected):
    w = recency_weights(n)
    assert w == pytest.approx(expected)
    assert sum(w) == pytest.approx(1.0)


def test_form_value_caps_and_weights():
    assert form_value((10, 20, 100), cap=50.0) == pytest.approx(0.2 * 10 + 0.3 * 20 + 0.5 * 50)
    with pytest.raises(ValueError):
        form_value((10, 20), cap=50.0)


def test_carry_class():
    assert [carry_class(c) for c in (0, 4, 5, 24, 25, 30, 99)] == [0, 0, 1, 4, 5, 6, 6]


# --- backtest and report -----------------------------------------------------

def _ex(week, i, yards=50, carries=12):
    return RushExample(f"p{i}", "n", "AAA", "BBB", f"g{week}", SEASON, week,
                       edge=(i % 5) / 5, recent_yards=(30 + i % 7 * 10, 40, 50 + i % 3 * 10),
                       yards=yards, carries=carries, slot=1)


def test_backtest_weeks_split_and_shape():
    examples = [_ex(w, i, yards=20 + i * 7 % 90, carries=5 + i % 20)
                for w in range(1, 11) for i in range(40)]
    bt = backtest_weeks(examples, before_week=11)
    assert (bt["train_weeks"], bt["tune_weeks"], bt["test_weeks"]) == (
        [1, 2, 3, 4], [5, 6, 7], [8, 9, 10])
    assert bt["games"] == 120
    assert set(bt["calibration"]) == {"yards", "carries"}
    # the partial upcoming week stays out of the window
    assert backtest_weeks(examples, before_week=10)["test_weeks"] == [7, 8, 9]
    assert backtest_weeks(examples[:30]) is None


def test_report_empty_without_2026_data(session):
    r = rushing_ii_report(session)
    assert r["season"] == SEASON and r["backtest"] is None and r["games"] == []
    assert r["note"]


def test_report_thin_season_is_empty(session):
    _player(session, "R1")
    _seed(session, {"R1": {1: (10, 40)}}, weeks=(1,), target_status="scheduled")
    r = rushing_ii_report(session)
    assert r["games"] == [] and r["backtest"] is None


def test_report_shape(session):
    for pid in ("R1", "R2"):
        _player(session, pid)
    _seed(session, {"R1": _four(15), "R2": _four(10)}, target_rows={"R1": (12, 60), "R2": (8, 30)})
    # an upcoming game for the next week: AAA vs BBB again
    _game(session, 6, "AAA", "BBB", status="scheduled")
    session.commit()
    r = rushing_ii_report(session)
    assert set(r) == {"season", "backtest", "games", "note"}
    (game,) = r["games"]
    assert (game["week"], game["home"], game["away"]) == (6, "AAA", "BBB")
    assert [x["slot"] for x in game["rushers"]] == [1, 2]
    rb = game["rushers"][0]
    assert set(rb) == {"player_id", "name", "team", "opponent", "slot", "edge_bin",
                       "yard_probs", "carry_probs"}
    assert set(rb["yard_probs"]) == {str(t) for t in range(10, 101, 10)}
    assert set(rb["carry_probs"]) == {"5", "10", "15", "20", "25"}
    assert rb["edge_bin"] in ("tough", "neutral", "soft")
