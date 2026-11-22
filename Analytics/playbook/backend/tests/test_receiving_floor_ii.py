"""Top-3 receivers per team per game, 2026 only (receiving-floor II dataset)."""
import itertools

import pytest

from sqlalchemy import update

from app.analytics.receiving_floor_ii import (
    MIN_PLAYER_GAMES,
    RANK_GAMES,
    SEASON,
    TOP_N,
    build_examples_ii,
    build_upcoming_ii,
)
from app.db.models import Game, Play, Player, PlayerGameStat

_play_ids = itertools.count(1)
_ZONES = [("left", "short"), ("middle", "short"), ("right", "short"),
          ("left", "deep"), ("middle", "deep"), ("right", "deep")]


def _gid(season, week, away, home):
    return f"{season}_{week:02d}_{away}_{home}"


def _game(s, season, week, home, away, status="final"):
    gid = _gid(season, week, away, home)
    s.add(Game(id=gid, season=season, phase="reg", week=week,
               home_team=home, away_team=away, status=status))
    return gid


def _stat(s, gid, pid, team, yds=40, rec=3, targets=0):
    s.add(PlayerGameStat(game_id=gid, player_id=pid, team=team,
                         targets=targets, receptions=rec, rec_yds=yds))


def _pass(s, gid, off, deff, loc, depth, receiver=None, epa=0.2, complete=True):
    s.add(Play(game_id=gid, play_id=next(_play_ids), posteam=off, defteam=deff,
               play_type="pass", pass_location=loc, pass_depth=depth, receiver_id=receiver,
               complete_pass=complete, yards_gained=8.0 if complete else 0.0,
               touchdown=False, interception=False, epa=epa, success=epa > 0))


def _player(s, pid, position="WR", rookie_year=None, team="AAA"):
    s.add(Player(id=pid, name=f"Name {pid}", position=position, team=team,
                 rookie_year=rookie_year))


def _seed(s, rows, *, season=SEASON, team_weeks=(1, 2, 3, 4), def_weeks=(1, 2, 3, 4),
          target_rows=None, target_status="final"):
    """AAA hosts O<w> in ``team_weeks``; BBB's defense plays D<w> in ``def_weeks``.

    The target game (AAA hosts BBB) is the week after the last team week.
    ``rows`` maps pid -> {week: (targets, yards)} for AAA's earlier games;
    ``target_rows`` maps pid -> (targets, yards) in the target game (defaults to
    every pid in ``rows`` with (1, 30)). Players must be added by the caller.
    Returns the target game id.
    """
    pids = list(rows)
    for week in team_weeks:
        gid = _game(s, season, week, "AAA", f"O{week}")
        _pass(s, gid, "AAA", f"O{week}", "middle", "deep", epa=-0.2, complete=False)
        for i, pid in enumerate(pids):
            if week in rows[pid]:
                tgt, yds = rows[pid][week]
                _stat(s, gid, pid, "AAA", yds=yds, targets=tgt)
                _pass(s, gid, "AAA", f"O{week}", *_ZONES[i % len(_ZONES)], receiver=pid,
                      epa=0.1 * (i + 1))
    for week in def_weeks:
        gid = _game(s, season, week, f"D{week}", "BBB")
        _pass(s, gid, f"D{week}", "BBB", "left", "short", epa=0.3)
        _pass(s, gid, f"D{week}", "BBB", "right", "deep", epa=0.8)
        _pass(s, gid, f"D{week}", "BBB", "middle", "short", epa=-0.4)
    target_week = max(team_weeks) + 1
    target = _game(s, season, target_week, "AAA", "BBB", status=target_status)
    if target_status == "final":
        if target_rows is None:
            target_rows = {pid: (1, 30) for pid in pids}
        for pid, (tgt, yds) in target_rows.items():
            _stat(s, target, pid, "AAA", yds=yds, rec=4, targets=tgt)
            _pass(s, target, "AAA", "BBB", "middle", "short", receiver=pid, epa=1.5)
    s.commit()
    return target


def _four(targets, yards=30):
    return {w: (targets, yards) for w in (1, 2, 3, 4)}


def _slots(examples, game_id, team="AAA"):
    return [(e.player_id, e.slot) for e in examples if e.game_id == game_id and e.team == team]


def test_constants():
    assert (SEASON, TOP_N, RANK_GAMES, MIN_PLAYER_GAMES) == (2026, 3, 4, 3)


def test_top3_ranked_by_targets_over_previous_four_team_games(session):
    for pid in ("W1", "W2", "W3", "W4", "W5"):
        _player(session, pid)
    weeks = (1, 2, 3, 4, 5)
    rows = {
        "W1": {w: (9, 10 * w) for w in weeks},
        "W2": {w: (7, 30) for w in weeks},
        "W3": {w: (5, 30) for w in weeks},
        "W4": {w: (4, 30) for w in weeks},
        # Huge week 1 (outside the 4-game window for week 6), little after.
        "W5": {1: (90, 200), 2: (1, 5), 3: (1, 5), 4: (1, 5), 5: (1, 5)},
    }
    target = _seed(session, rows, team_weeks=weeks)
    examples = build_examples_ii(session)
    assert _slots(examples, target) == [("W1", 1), ("W2", 2), ("W3", 3)]
    ex = next(e for e in examples if e.player_id == "W1")
    assert (ex.season, ex.week, ex.team, ex.opponent) == (2026, 6, "AAA", "BBB")
    assert ex.recent_yards == (10, 20, 30, 40, 50)
    assert (ex.yards, ex.catches) == (30, 4)
    assert isinstance(ex.edge, float)
    assert all(e.slot in (1, 2, 3) for e in examples)
    keys = [(e.week, e.game_id, e.team, e.slot) for e in examples]
    assert keys == sorted(keys)


def test_rank_ignores_the_game_itself_and_later_games(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    rows = {"W1": _four(9), "W2": _four(7), "W3": _four(5), "W4": _four(3)}
    target = _seed(session, rows)

    def snapshot():
        return [(e.player_id, e.slot, e.edge, e.recent_yards)
                for e in build_examples_ii(session) if e.game_id == target]

    before = snapshot()
    assert [p for p, *_ in before] == ["W1", "W2", "W3"]
    session.execute(update(PlayerGameStat).where(PlayerGameStat.game_id == target,
                                                 PlayerGameStat.player_id == "W4")
                    .values(targets=99, rec_yds=250))
    later = _game(session, SEASON, 6, "AAA", "O6")
    _stat(session, later, "W4", "AAA", yds=300, targets=80)
    _pass(session, later, "AAA", "O6", "right", "deep", receiver="W4", epa=3.0)
    session.commit()
    assert snapshot() == before


def test_ties_broken_by_yards_then_player_id(session):
    for pid in ("00-A", "00-B", "00-C", "00-D"):
        _player(session, pid)
    rows = {
        "00-A": _four(10, yards=50),
        "00-B": _four(10, yards=60),
        "00-D": _four(5, yards=20),
        "00-C": _four(5, yards=20),
    }
    target = _seed(session, rows)
    assert _slots(build_examples_ii(session), target) == [("00-B", 1), ("00-A", 2), ("00-C", 3)]


def test_fewer_than_three_eligible_returns_only_those(session):
    for pid in ("W1", "W2"):
        _player(session, pid)
    target = _seed(session, {"W1": _four(3), "W2": _four(6)})
    assert _slots(build_examples_ii(session), target) == [("W2", 1), ("W1", 2)]


def test_rookie_does_not_take_a_slot(session):
    _player(session, "W1", rookie_year=2026)
    for pid in ("W2", "W3", "W4"):
        _player(session, pid)
    _player(session, "W5", rookie_year=2025)  # rookie last year: eligible now
    rows = {"W1": _four(20), "W2": _four(9), "W3": _four(7), "W4": _four(3),
            "W5": _four(8)}
    target = _seed(session, rows)
    assert _slots(build_examples_ii(session), target) == [("W2", 1), ("W5", 2), ("W3", 3)]


def test_rb_and_te_rules(session):
    _player(session, "R1", position="RB")
    _player(session, "T1", position="TE")
    for pid in ("W1", "W2", "W3"):
        _player(session, pid)
    rows = {"R1": _four(20), "T1": _four(10), "W1": _four(8), "W2": _four(6),
            "W3": _four(4)}
    target = _seed(session, rows)
    assert _slots(build_examples_ii(session), target) == [("T1", 1), ("W1", 2), ("W2", 3)]


def test_player_needs_three_prior_games(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    # W1 leads in targets but has only two earlier games: he keeps slot 1 in the
    # ranking and is dropped; the 4th player does not move up.
    rows = {"W1": {3: (30, 50), 4: (30, 50)}, "W2": _four(9), "W3": _four(7),
            "W4": _four(5)}
    target = _seed(session, rows)
    assert _slots(build_examples_ii(session), target) == [("W2", 2), ("W3", 3)]


def test_player_with_three_prior_games_is_kept(session):
    _player(session, "W1")
    target = _seed(session, {"W1": {2: (5, 40), 3: (5, 40), 4: (5, 40)}})
    assert _slots(build_examples_ii(session), target) == [("W1", 1)]


def test_team_with_two_prior_games_is_withheld(session):
    _player(session, "W1")
    target = _seed(session, {"W1": {3: (5, 40), 4: (5, 40)}}, team_weeks=(3, 4))
    assert _slots(build_examples_ii(session), target) == []


def test_defense_with_two_prior_games_is_withheld(session):
    _player(session, "W1")
    target = _seed(session, {"W1": _four(5)}, def_weeks=(3, 4))
    assert _slots(build_examples_ii(session), target) == []


def test_ranked_player_without_a_row_in_the_game_is_dropped(session):
    for pid in ("W1", "W2"):
        _player(session, pid)
    target = _seed(session, {"W1": _four(9), "W2": _four(5)},
                   target_rows={"W2": (2, 20)})
    assert _slots(build_examples_ii(session), target) == [("W2", 2)]


def test_traded_player_targets_count_only_with_that_team(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    rows = {"W1": {3: (1, 10), 4: (1, 10)}, "W2": _four(9), "W3": _four(7),
            "W4": _four(5)}
    for week in (1, 2):
        zgid = _game(session, SEASON, week, "ZZZ", f"Q{week}")
        _stat(session, zgid, "W1", "ZZZ", yds=150, targets=50)
        _pass(session, zgid, "ZZZ", f"Q{week}", "right", "deep", receiver="W1", epa=0.9)
    target = _seed(session, rows)
    assert _slots(build_examples_ii(session), target) == [("W2", 1), ("W3", 2), ("W4", 3)]


def test_traded_player_earlier_games_with_other_team_count_as_played(session):
    _player(session, "W1")
    for week in (1, 2):
        zgid = _game(session, SEASON, week, "ZZZ", f"Q{week}")
        _stat(session, zgid, "W1", "ZZZ", yds=15 * week, targets=5)
    target = _seed(session, {"W1": {3: (4, 45), 4: (4, 60)}})
    examples = build_examples_ii(session)
    assert _slots(examples, target) == [("W1", 1)]
    assert examples[0].recent_yards == (15, 30, 45, 60)


def test_opponent_receivers_in_ranking_games_do_not_count(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    for i in range(3):
        _player(session, f"X{i}", team="OPP")
    rows = {"W1": _four(9), "W2": _four(7), "W3": _four(5), "W4": _four(3)}
    target = _seed(session, rows)
    # Opponent WRs with huge target counts in AAA's own ranking games.
    for week in (1, 2, 3, 4):
        gid = _gid(SEASON, week, f"O{week}", "AAA")
        for i in range(3):
            _stat(session, gid, f"X{i}", f"O{week}", yds=200, targets=50)
    session.commit()
    assert _slots(build_examples_ii(session), target) == [("W1", 1), ("W2", 2), ("W3", 3)]


def test_player_on_the_other_side_of_the_game_is_not_labelled_for_old_team(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    rows = {"W1": _four(9), "W2": _four(7), "W3": _four(5), "W4": _four(3)}
    # W1 was traded to BBB and plays against AAA in the target game.
    target = _seed(session, rows, target_rows={"W2": (1, 30), "W3": (1, 30), "W4": (1, 30)})
    _stat(session, target, "W1", "BBB", yds=90, rec=6, targets=10)
    session.commit()
    examples = build_examples_ii(session)
    assert _slots(examples, target) == [("W2", 2), ("W3", 3)]
    assert _slots(examples, target, team="BBB") == []


def test_other_seasons_are_ignored(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    rows = {"W1": {3: (30, 50), 4: (30, 50)}, "W2": _four(9), "W3": _four(7),
            "W4": _four(5)}
    target = _seed(session, rows)
    before = [(e.game_id, e.player_id, e.slot, e.edge, e.recent_yards)
              for e in build_examples_ii(session)]
    for week in range(1, 18):
        gid = _game(session, 2025, week, "AAA", f"P{week}")
        _stat(session, gid, "W1", "AAA", yds=100, targets=40)
        _stat(session, gid, "W4", "AAA", yds=100, targets=40)
        _pass(session, gid, "AAA", f"P{week}", "left", "deep", receiver="W4", epa=2.0)
    session.commit()
    after = [(e.game_id, e.player_id, e.slot, e.edge, e.recent_yards)
             for e in build_examples_ii(session)]
    assert after == before
    assert _slots(build_examples_ii(session), target) == [("W2", 2), ("W3", 3)]


def test_build_upcoming_ii_uses_next_week_has_slots_and_no_outcomes(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    rows = {"W1": _four(9), "W2": _four(7), "W3": _four(5), "W4": _four(3)}
    target = _seed(session, rows, target_status="scheduled")
    _game(session, SEASON, 6, "AAA", "O6", status="scheduled")
    session.commit()
    upcoming = build_upcoming_ii(session)
    assert [(e.game_id, e.player_id, e.slot) for e in upcoming] == [
        (target, "W1", 1), (target, "W2", 2), (target, "W3", 3)]
    assert all(e.yards is None and e.catches is None and e.week == 5 for e in upcoming)
    assert upcoming[0].recent_yards == (30, 30, 30, 30)


def test_upcoming_matches_the_completed_game_features(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    rows = {"W1": _four(9), "W2": _four(7), "W3": _four(5), "W4": _four(3)}
    done = _seed(session, rows)
    done_view = [(e.player_id, e.slot, e.edge, e.recent_yards)
                 for e in build_examples_ii(session) if e.game_id == done]
    session.execute(update(Game).where(Game.id == done).values(status="scheduled"))
    session.commit()
    up_view = [(e.player_id, e.slot, e.edge, e.recent_yards)
               for e in build_upcoming_ii(session)]
    assert up_view == done_view


def test_upcoming_requires_a_row_in_the_teams_latest_game(session):
    for pid in ("W1", "W2", "W3", "W4"):
        _player(session, pid)
    rows = {"W1": {1: (12, 30), 2: (12, 30), 3: (12, 30)}, "W2": _four(7),
            "W3": _four(5), "W4": _four(3)}
    _seed(session, rows, target_status="scheduled")
    upcoming = build_upcoming_ii(session)
    assert [(e.player_id, e.slot) for e in upcoming] == [("W2", 2), ("W3", 3)]


def test_upcoming_empty_when_nothing_scheduled(session):
    _player(session, "W1")
    _seed(session, {"W1": _four(5)})
    assert build_upcoming_ii(session) == []
    assert build_upcoming_ii(session, 2030) == []


# --- weekly walk-forward split ------------------------------------------------

from app.analytics.receiving_floor import Example
from app.analytics.receiving_floor_ii_model import (
    MIN_TRAIN_EXAMPLES,
    TEST_WEEKS,
    TUNE_WEEKS,
    backtest_weeks,
)


def _ex(week, i, labelled=True):
    return Example(
        player_id=f"p{i}", name=f"P{i}", team="AAA", opponent="BBB",
        game_id=f"2026_{week:02d}_BBB_AAA", season=2026, week=week,
        edge=((i * 7) % 11) - 5.0,
        recent_yards=tuple(20 + ((i * 13 + k * 5) % 60) for k in range(4)),
        yards=(10 + (i * 17) % 90) if labelled else None,
        catches=((i * 3) % 9) if labelled else None,
    )


def _examples(weeks, per_week=60, labelled=True):
    return [_ex(w, i, labelled) for w in weeks for i in range(per_week)]


def test_window_constants():
    assert (TEST_WEEKS, TUNE_WEEKS, MIN_TRAIN_EXAMPLES) == (3, 3, 100)


def test_backtest_weeks_splits_by_week_without_overlap():
    r = backtest_weeks(_examples(range(4, 12)))
    assert r["test_weeks"] == [9, 10, 11]
    assert r["tune_weeks"] == [6, 7, 8]
    assert r["train_weeks"] == [4, 5]
    assert r["games"] == 3 * 60
    assert not set(r["train_weeks"]) & set(r["tune_weeks"])
    assert not set(r["tune_weeks"]) & set(r["test_weeks"])
    assert {"tuned", "cutoff", "floor_cutoff_used", "floor_games",
            "floor_hit_rate", "calibration"} <= set(r)


def test_backtest_weeks_none_when_too_few_weeks():
    assert backtest_weeks(_examples(range(4, 9))) is None  # no train weeks
    assert backtest_weeks([]) is None


def test_backtest_weeks_none_when_train_too_small():
    ex = _examples(range(6, 12)) + _examples([4], per_week=MIN_TRAIN_EXAMPLES - 1)
    assert backtest_weeks(ex) is None
    ex = _examples(range(6, 12)) + _examples([4], per_week=MIN_TRAIN_EXAMPLES)
    assert backtest_weeks(ex) is not None


def test_backtest_weeks_ignores_unlabelled_rows():
    ex = _examples(range(4, 12)) + _examples([12, 13], labelled=False)
    r = backtest_weeks(ex)
    assert r["test_weeks"] == [9, 10, 11]


def test_backtest_weeks_before_week_drops_the_partial_week_from_the_window():
    # week 11 has a single final game (a Thursday game), week 12 is upcoming.
    ex = (_examples([4], per_week=MIN_TRAIN_EXAMPLES) + _examples(range(5, 11))
          + _examples([11], per_week=4))
    old = backtest_weeks(ex)
    assert old["test_weeks"] == [9, 10, 11]  # old behaviour: partial week counts
    r = backtest_weeks(ex, before_week=11)
    assert r["test_weeks"] == [8, 9, 10]
    assert r["tune_weeks"] == [5, 6, 7]
    assert r["train_weeks"] == [4]
    assert r["games"] == 3 * 60
    assert 11 not in r["test_weeks"] + r["tune_weeks"] + r["train_weeks"]


def test_backtest_weeks_before_week_none_keeps_old_behaviour():
    ex = _examples(range(4, 12))
    assert backtest_weeks(ex, before_week=None) == backtest_weeks(ex)
    assert backtest_weeks(ex, before_week=12) == backtest_weeks(ex)


# --- report -------------------------------------------------------------------

from app.analytics.receiving_floor_ii_model import receiving_floor_ii_report
import app.analytics.receiving_floor_ii_model as ii_model


def _upcoming(game_id="2026_12_BBB_AAA"):
    out = []
    for team, opp in (("BBB", "AAA"), ("AAA", "BBB")):
        for slot in (2, 1, 3):
            e = _ex(12, slot, labelled=False)
            out.append(Example(
                player_id=f"{team}{slot}", name=f"{team} {slot}", team=team, opponent=opp,
                game_id=game_id, season=2026, week=12, edge=e.edge,
                recent_yards=e.recent_yards, yards=None, catches=None, slot=slot))
    return out


def _patch_data(monkeypatch, session, examples, upcoming):
    session.add(Game(id="2026_12_BBB_AAA", season=2026, phase="reg", week=12,
                     home_team="AAA", away_team="BBB", status="scheduled"))
    session.commit()
    monkeypatch.setattr(ii_model, "build_examples_ii", lambda s, season=2026: examples)
    monkeypatch.setattr(ii_model, "build_upcoming_ii", lambda s, season=2026: upcoming)


def _window(rate, floor_games, tuned=True):
    return {"games": 180, "tuned": tuned, "cutoff": 0.93 if tuned else None,
            "floor_cutoff_used": 0.93, "floor_games": floor_games,
            "floor_hit_rate": rate, "calibration": {},
            "train_weeks": [1], "tune_weeks": [2], "test_weeks": [3]}


def test_report_empty_without_2026_data(session):
    r = receiving_floor_ii_report(session)
    assert r["season"] == 2026 and r["games"] == [] and r["safe"] is False
    assert r["backtest"] is None and r["cutoff_source"] == "default"
    assert r["cutoff_used"] == 0.90 and r["note"]


def test_report_safe_false_when_window_missing(session, monkeypatch):
    _patch_data(monkeypatch, session, _examples(range(4, 6)), _upcoming())
    r = receiving_floor_ii_report(session)
    assert r["backtest"] is None and r["safe"] is False
    assert r["verified_hit_rate"] is None and r["verified_floor_games"] is None
    assert len(r["games"]) == 1


def test_report_no_upcoming_keeps_backtest_fields(session, monkeypatch):
    _patch_data(monkeypatch, session, _examples(range(4, 12)), [])
    r = receiving_floor_ii_report(session)
    assert r["games"] == [] and r["backtest"] is not None
    assert r["verified_floor_games"] == r["backtest"]["floor_games"]


@pytest.mark.parametrize("floor_games,safe", [(29, False), (30, True)])
def test_thin_window_is_not_verified_even_at_100_percent(
        session, monkeypatch, floor_games, safe):
    _patch_data(monkeypatch, session, _examples(range(4, 12)), _upcoming())
    monkeypatch.setattr(ii_model, "backtest_weeks",
                        lambda ex, before_week=None: _window(1.0, floor_games))
    r = receiving_floor_ii_report(session)
    assert r["safe"] is safe
    assert r["cutoff"] == 0.93 and r["cutoff_source"] == "tuned"
    assert r["verified_hit_rate"] == 1.0 and r["verified_floor_games"] == floor_games


def test_untuned_window_is_default_cutoff_and_not_safe(session, monkeypatch):
    _patch_data(monkeypatch, session, _examples(range(4, 12)), _upcoming())
    monkeypatch.setattr(ii_model, "backtest_weeks",
                        lambda ex, before_week=None: _window(1.0, 100, tuned=False))
    r = receiving_floor_ii_report(session)
    assert r["safe"] is False and r["cutoff"] is None
    assert r["cutoff_source"] == "default" and r["cutoff_used"] == 0.90


def test_report_receivers_carry_slot_and_floor_none_allowed(session, monkeypatch):
    _patch_data(monkeypatch, session, _examples(range(4, 12)), _upcoming())
    r = receiving_floor_ii_report(session)
    (game,) = r["games"]
    assert (game["week"], game["home"], game["away"]) == (12, "AAA", "BBB")
    assert [(x["team"], x["slot"]) for x in game["receivers"]] == [
        ("AAA", 1), ("AAA", 2), ("AAA", 3), ("BBB", 1), ("BBB", 2), ("BBB", 3)]
    rec = game["receivers"][0]
    assert rec["edge_bin"] in {"tough", "neutral", "soft"}
    assert list(rec["yard_probs"]) == [str(t) for t in range(10, 101, 10)]
    assert list(rec["catch_probs"]) == [str(k) for k in range(2, 9)]
    assert all(x["floor"] is None or isinstance(x["floor"], int) for x in game["receivers"])


@pytest.mark.parametrize("rate,floor_games,safe", [
    (0.8999, 30, False), (0.90, 30, True), (None, 30, False)])
def test_hit_rate_boundary_decides_safe(session, monkeypatch, rate, floor_games, safe):
    _patch_data(monkeypatch, session, _examples(range(4, 12)), _upcoming())
    monkeypatch.setattr(ii_model, "backtest_weeks",
                        lambda ex, before_week=None: _window(rate, floor_games))
    assert receiving_floor_ii_report(session)["safe"] is safe


def test_report_window_excludes_partial_week_but_live_fit_keeps_it(session, monkeypatch):
    # Week 11: one final game, rest scheduled, so the upcoming week is 11.
    ex = (_examples([4], per_week=MIN_TRAIN_EXAMPLES) + _examples(range(5, 11))
          + _examples([11], per_week=4))
    session.add_all([
        Game(id="2026_11_BBB_AAA", season=2026, phase="reg", week=11,
             home_team="AAA", away_team="BBB", status="final"),
        Game(id="2026_11_DDD_CCC", season=2026, phase="reg", week=11,
             home_team="CCC", away_team="DDD", status="scheduled"),
    ])
    session.commit()
    monkeypatch.setattr(ii_model, "build_examples_ii", lambda s, season=2026: ex)
    monkeypatch.setattr(ii_model, "build_upcoming_ii", lambda s, season=2026: [])
    seen = {}
    real_fit = ii_model.fit_model

    def spy_fit(labelled):
        seen["fit_weeks"] = {e.week for e in labelled}
        return real_fit(labelled)

    monkeypatch.setattr(ii_model, "fit_model", spy_fit)
    r = receiving_floor_ii_report(session)
    assert 11 in seen["fit_weeks"]  # live model still uses the Thursday game
    assert r["backtest"]["test_weeks"] == [8, 9, 10]
    assert 11 not in r["backtest"]["test_weeks"]
