"""Leakage-free receiving examples (receiving-floor dataset)."""
import itertools
import math

from sqlalchemy import delete, update

from app.analytics.heatmap import PASS_ZONES, _aggregate_pass_zones, calculate_favorability
from app.analytics.receiving_floor import Example, build_examples, build_upcoming
from app.db.models import Game, Play, Player, PlayerGameStat, SnapCount

W1 = "00-W1"
NAME = "Wade Receiver"

_play_ids = itertools.count(1)


def _gid(season, week, away, home):
    return f"{season}_{week:02d}_{away}_{home}"


def _game(s, season, week, home, away, status="final"):
    gid = _gid(season, week, away, home)
    s.add(Game(id=gid, season=season, phase="reg", week=week,
               home_team=home, away_team=away, status=status))
    return gid


def _stat(s, gid, pid, team, yds=40, rec=3):
    s.add(PlayerGameStat(game_id=gid, player_id=pid, team=team,
                         targets=rec + 2, receptions=rec, rec_yds=yds))


def _snap(s, gid, season, week, name, team, pct, position="WR"):
    s.add(SnapCount(game_id=gid, player_name=name, team=team, season=season, week=week,
                    position=position, offense_snaps=max(1, int(60 * pct)), offense_pct=pct))


def _pass(s, gid, off, deff, loc, depth, receiver=None, epa=0.2, complete=True):
    s.add(Play(game_id=gid, play_id=next(_play_ids), posteam=off, defteam=deff,
               play_type="pass", pass_location=loc, pass_depth=depth, receiver_id=receiver,
               complete_pass=complete, yards_gained=8.0 if complete else 0.0,
               touchdown=False, interception=False, epa=epa, success=epa > 0))


def _seed(s, *, season=2024, prior_pct=(1.0, 1.0, 1.0, 1.0), w1_weeks=(1, 2, 3, 4),
          target_pct=0.5, target_yards=40, def_prior_weeks=(1, 2, 3, 4), position="WR",
          rookie_year=None, w1_targeted=True, old_team_weeks=(), target_status="final",
          add_player=True, prior_yards=(11, 22, 33, 44), w1_zone=("left", "short"),
          zero_stat_weeks=()):
    """AAA plays O1..O4 in weeks 1-4, then hosts BBB in week 5 (the target game).

    W1 (WR on AAA) plays the weeks in ``w1_weeks`` at ``prior_pct``; weeks in
    ``old_team_weeks`` he plays for ZZZ instead. BBB's defense plays in
    ``def_prior_weeks``. Weeks in ``zero_stat_weeks`` (5 = target) get a snap row
    but no stat row. Returns the target game id.
    """
    if add_player:
        s.add(Player(id=W1, name=NAME, position=position, team="AAA", rookie_year=rookie_year))
        s.add(Player(id="00-OTHER", name="Other Guy", position="WR", team="AAA"))
    for i, week in enumerate((1, 2, 3, 4)):
        gid = _game(s, season, week, "AAA", f"O{week}")
        _pass(s, gid, "AAA", f"O{week}", *w1_zone,
              receiver=W1 if w1_targeted else "00-OTHER", epa=0.5)
        _pass(s, gid, "AAA", f"O{week}", "middle", "deep", receiver="00-OTHER", epa=-0.2,
              complete=False)
        if week in w1_weeks:
            pct = prior_pct[i]
            if week in old_team_weeks:
                zgid = _game(s, season, week, "ZZZ", f"Q{week}")
                _stat(s, zgid, W1, "ZZZ", yds=prior_yards[i])
                _snap(s, zgid, season, week, NAME, "ZZZ", pct)
                _pass(s, zgid, "ZZZ", f"Q{week}", "right", "deep", receiver=W1, epa=0.9)
            else:
                if week not in zero_stat_weeks:
                    _stat(s, gid, W1, "AAA", yds=prior_yards[i])
                _snap(s, gid, season, week, NAME, "AAA", pct)
    for week in def_prior_weeks:
        gid = _game(s, season, week, f"D{week}", "BBB")
        _pass(s, gid, f"D{week}", "BBB", "left", "short", epa=0.3)
        _pass(s, gid, f"D{week}", "BBB", "right", "deep", epa=0.8)
    target = _game(s, season, 5, "AAA", "BBB", status=target_status)
    if target_status == "final":
        if 5 not in zero_stat_weeks:
            _stat(s, target, W1, "AAA", yds=target_yards, rec=5)
        _snap(s, target, season, 5, NAME, "AAA", target_pct)
        _pass(s, target, "AAA", "BBB", "middle", "short", receiver=W1, epa=1.5)
    s.commit()
    return target


def _zone_scores(s, season, team, opp, weeks=(1, 2, 3, 4)):
    plays = s.query(Play).join(Game, Game.id == Play.game_id).filter(
        Game.season == season, Game.week.in_(weeks)).all()
    off = _aggregate_pass_zones([p for p in plays if p.posteam == team], is_defense=False)
    dfn = _aggregate_pass_zones([p for p in plays if p.defteam == opp], is_defense=True)
    scores = []
    for oz, dz in zip(off, dfn):
        if not (oz["attempts"] and dz["attempts"]):
            scores.append(0.0)  # either side without a sample scores 0
            continue
        scores.append(calculate_favorability(oz["epa_avg"], oz["success_rate"], dz["epa_avg"],
                                             dz["success_rate"], oz["attempts"],
                                             dz["attempts"])["score"])
    return scores


def test_qualification_uses_only_previous_games(session):
    target = _seed(session, prior_pct=(1.0, 1.0, 1.0, 1.0), target_pct=0.5)
    examples = build_examples(session, [2024])
    assert [(e.game_id, e.player_id) for e in examples] == [(target, W1)]
    ex = examples[0]
    assert isinstance(ex, Example)
    assert (ex.team, ex.opponent, ex.season, ex.week) == ("AAA", "BBB", 2024, 5)
    assert ex.recent_yards == (11, 22, 33, 44)
    assert (ex.yards, ex.catches) == (40, 5)


def test_qualification_prior_average_below_bar(session):
    _seed(session, prior_pct=(0.8, 0.8, 0.8, 0.8), target_pct=1.0)
    assert build_examples(session, [2024]) == []


def test_needs_four_prior_games(session):
    _seed(session, w1_weeks=(2, 3, 4), prior_pct=(1.0, 1.0, 1.0, 1.0))
    assert build_examples(session, [2024]) == []


def test_rookie_excluded_only_in_rookie_season(session):
    _seed(session, season=2024, rookie_year=2024, target_yards=45)
    _seed(session, season=2025, add_player=False, prior_yards=(51, 52, 53, 54))
    examples = build_examples(session, [2024, 2025])
    assert [(e.season, e.week) for e in examples] == [(2025, 5)]
    # Rookie-season games still feed the next season's window.
    assert examples[0].recent_yards == (45, 51, 52, 53, 54)


def test_recent_yards_window_carries_over_and_caps_at_five(session):
    _seed(session, season=2024, target_yards=45)
    _seed(session, season=2025, add_player=False, prior_yards=(51, 52, 53, 54), target_yards=60)
    examples = build_examples(session, [2024, 2025])
    got = {(e.season, e.week): e.recent_yards for e in examples}
    assert got == {(2024, 5): (11, 22, 33, 44), (2025, 5): (45, 51, 52, 53, 54)}
    assert [e.yards for e in examples] == [45, 60]


def test_wr_te_only(session):
    _seed(session, position="RB")
    assert build_examples(session, [2024]) == []


def test_edge_ignores_later_games(session):
    _seed(session)
    later = _game(session, 2024, 6, "AAA", "BBB")
    _pass(session, later, "AAA", "BBB", "left", "short", receiver=W1, epa=0.1)
    session.commit()
    before = {e.game_id: e.edge for e in build_examples(session, [2024])}

    session.execute(update(Play).where(Play.game_id == later).values(epa=9.0, success=True))
    _pass(session, later, "AAA", "BBB", "right", "deep", receiver=W1, epa=7.0)
    session.commit()
    after = {e.game_id: e.edge for e in build_examples(session, [2024])}
    target = _gid(2024, 5, "BBB", "AAA")
    assert after[target] == before[target]


def test_edge_weights_by_receiver_zone_share(session):
    _seed(session)
    ex = build_examples(session, [2024])[0]
    scores = _zone_scores(session, 2024, "AAA", "BBB")
    left_short = [z[:2] for z in PASS_ZONES].index(("left", "short"))
    assert math.isclose(ex.edge, scores[left_short])


def test_defense_with_two_prior_games_is_withheld(session):
    _seed(session, def_prior_weeks=(3, 4))
    assert build_examples(session, [2024]) == []


def test_defense_with_three_prior_games_is_kept(session):
    _seed(session, def_prior_weeks=(2, 3, 4))
    assert len(build_examples(session, [2024])) == 1


def test_empty_zone_scores_zero(session):
    _seed(session)
    ex = build_examples(session, [2024])[0]
    assert math.isfinite(ex.edge)
    scores = _zone_scores(session, 2024, "AAA", "BBB")
    # Zones nobody threw to on either side score exactly 0.
    for (loc, depth, _), score in zip(PASS_ZONES, scores):
        if (loc, depth) in {("middle", "short"), ("left", "deep"), ("right", "short")}:
            assert score == 0.0


def test_receiver_without_zone_targets_uses_uniform_weights(session):
    _seed(session, w1_targeted=False)
    ex = build_examples(session, [2024])[0]
    scores = _zone_scores(session, 2024, "AAA", "BBB")
    assert math.isclose(ex.edge, sum(scores) / 6)


def test_ambiguous_name_skipped(session):
    target = _seed(session)
    session.add(Player(id="00-TWIN", name=NAME, position="WR", team="AAA"))
    _stat(session, target, "00-TWIN", "AAA", yds=12, rec=1)
    session.commit()
    assert [e for e in build_examples(session, [2024]) if e.game_id == target] == []


def test_traded_player_window_follows_player(session):
    target = _seed(session, old_team_weeks=(1, 2))
    examples = build_examples(session, [2024])
    assert [(e.game_id, e.team, e.opponent) for e in examples] == [(target, "AAA", "BBB")]
    assert examples[0].recent_yards == (11, 22, 33, 44)
    # Target share includes his old-team targets (right deep) as well.
    scores = _zone_scores(session, 2024, "AAA", "BBB")
    zones = [z[:2] for z in PASS_ZONES]
    expected = 0.5 * scores[zones.index(("left", "short"))] + 0.5 * scores[zones.index(("right", "deep"))]
    assert math.isclose(examples[0].edge, expected)


def test_huge_games_are_kept_raw(session):
    _seed(session, target_yards=170)
    assert build_examples(session, [2024])[0].yards == 170


def test_build_upcoming_returns_no_outcomes_and_empty_when_none_scheduled(session):
    target = _seed(session, target_status="scheduled")
    upcoming = build_upcoming(session, 2024)
    assert len(upcoming) == 1
    ex = upcoming[0]
    assert (ex.player_id, ex.game_id, ex.week, ex.team, ex.opponent) == (W1, target, 5, "AAA", "BBB")
    assert ex.yards is None and ex.catches is None
    assert ex.recent_yards == (11, 22, 33, 44)
    assert build_upcoming(session, 2030) == []

    session.execute(update(Game).where(Game.id == target).values(status="final"))
    session.commit()
    assert build_upcoming(session, 2024) == []


def test_one_sided_zone_scores_zero(session):
    # AAA throws middle-deep every week; BBB's defense never faced a middle-deep throw.
    _seed(session, w1_zone=("middle", "deep"))
    ex = build_examples(session, [2024])[0]
    assert ex.edge == 0.0


def test_zero_stat_game_is_a_played_game(session):
    target = _seed(session, zero_stat_weeks=(3, 5))
    week6 = _game(session, 2024, 6, "AAA", "BBB")
    _stat(session, week6, W1, "AAA", yds=66, rec=6)
    _snap(session, week6, 2024, 6, NAME, "AAA", 1.0)
    session.commit()
    examples = {e.game_id: e for e in build_examples(session, [2024])}
    assert (examples[target].yards, examples[target].catches) == (0, 0)
    assert examples[target].recent_yards == (11, 22, 0, 44)
    assert examples[week6].recent_yards == (11, 22, 0, 44, 0)
    assert examples[week6].yards == 66


def test_snap_name_collision_is_ambiguous(session):
    target = _seed(session)
    # A second snap row whose name normalizes to W1's, with no stat row of its own.
    _snap(session, _gid(2024, 2, "O2", "AAA"), 2024, 2, NAME + " Jr.", "AAA", 1.0)
    session.commit()
    # Week 2 cannot be joined, so W1 has only 3 prior played games.
    assert [e for e in build_examples(session, [2024]) if e.game_id == target] == []


def test_rb_snap_with_same_name_is_not_credited_to_wr(session):
    _seed(session, w1_weeks=(1, 2, 4))
    session.add(Player(id="00-RB", name=NAME + " Jr.", position="RB", team="BBB"))
    _snap(session, _gid(2024, 3, "O3", "AAA"), 2024, 3, NAME + " Jr.", "AAA", 1.0, position="RB")
    session.commit()
    # The RB's snap row must not become a zero-stat game for the WR.
    assert build_examples(session, [2024]) == []


def test_wr_and_rb_sharing_a_name_in_one_game_are_skipped(session):
    target = _seed(session)
    session.add(Player(id="00-RB", name="Wade Receiver Sr.", position="RB", team="AAA"))
    _stat(session, target, "00-RB", "AAA", yds=5, rec=1)
    _snap(session, target, 2024, 5, "Wade Receiver Sr.", "AAA", 0.4, position="RB")
    session.commit()
    assert [e for e in build_examples(session, [2024]) if e.game_id == target] == []


def test_build_upcoming_requires_playing_in_teams_latest_game(session):
    for week in (1, 2, 3, 4):
        gid = _game(session, 2023, week, "AAA", f"O{week}")
        for pid, name in (("00-HURT", "Hurt Guy"), ("00-MOVED", "Moved Guy")):
            _stat(session, gid, pid, "AAA", yds=30)
            _snap(session, gid, 2023, week, name, "AAA", 1.0)
    session.add_all([Player(id="00-HURT", name="Hurt Guy", position="WR", team="AAA"),
                     Player(id="00-MOVED", name="Moved Guy", position="WR", team="AAA")])
    _seed(session, target_status="scheduled")
    # Hurt Guy played AAA weeks 1-2 and missed 3-4.
    for week in (1, 2):
        gid = _gid(2024, week, f"O{week}", "AAA")
        _stat(session, gid, "00-HURT", "AAA", yds=30)
        _snap(session, gid, 2024, week, "Hurt Guy", "AAA", 1.0)
    # Moved Guy played ZZZ weeks 1-3, then was traded and has not played since;
    # ZZZ played week 4 without him and has a scheduled week-5 game.
    for week in (1, 2, 3, 4):
        gid = _game(session, 2024, week, "ZZZ", f"Q{week}")
        _pass(session, gid, "ZZZ", f"Q{week}", "left", "short", receiver="00-MOVED", epa=0.4)
        if week < 4:
            _stat(session, gid, "00-MOVED", "ZZZ", yds=30)
            _snap(session, gid, 2024, week, "Moved Guy", "ZZZ", 1.0)
        else:
            # A teammate's rows make ZZZ's week-4 game a covered (loaded) game.
            _stat(session, gid, "00-ZMATE", "ZZZ", yds=5)
            _snap(session, gid, 2024, week, "Zed Mate", "ZZZ", 0.3)
        ygid = _game(session, 2024, week, f"Y{week}", "YYY")
        _pass(session, ygid, f"Y{week}", "YYY", "left", "short", epa=0.3)
    session.add(Player(id="00-ZMATE", name="Zed Mate", position="WR", team="ZZZ"))
    _game(session, 2024, 5, "ZZZ", "YYY", status="scheduled")
    session.commit()
    assert [e.player_id for e in build_upcoming(session, 2024)] == [W1]


ESPN_W1 = "espn:111"


def _espn_twin(s):
    s.add(Player(id=ESPN_W1, name=NAME, team="AAA"))  # ESPN ingest: no position


def test_espn_only_latest_game_resolves_to_gsis_player(session):
    target = _seed(session, target_status="scheduled")
    _espn_twin(session)
    week4 = _gid(2024, 4, "O4", "AAA")
    session.execute(delete(PlayerGameStat).where(PlayerGameStat.game_id == week4,
                                                 PlayerGameStat.player_id == W1))
    _stat(session, week4, ESPN_W1, "AAA", yds=44)
    session.commit()
    upcoming = build_upcoming(session, 2024)
    assert [(e.player_id, e.recent_yards) for e in upcoming] == [(W1, (11, 22, 33, 44))]

    session.execute(update(Game).where(Game.id == target).values(status="final"))
    _stat(session, target, ESPN_W1, "AAA", yds=77, rec=7)
    _snap(session, target, 2024, 5, NAME, "AAA", 1.0)
    session.commit()
    examples = build_examples(session, [2024])
    assert [(e.player_id, e.name, e.yards, e.catches) for e in examples] == [(W1, NAME, 77, 7)]


def test_espn_and_gsis_duplicate_rows_are_one_game(session):
    target = _seed(session)
    _espn_twin(session)
    _stat(session, _gid(2024, 2, "O2", "AAA"), ESPN_W1, "AAA", yds=999)
    _stat(session, target, ESPN_W1, "AAA", yds=999)
    session.commit()
    examples = build_examples(session, [2024])
    assert [(e.player_id, e.yards) for e in examples] == [(W1, 40)]
    assert examples[0].recent_yards == (11, 22, 33, 44)


def test_unresolvable_espn_id_is_ignored(session):
    target = _seed(session)
    session.add(Player(id="espn:999", name="Nobody Known", team="QQQ"))
    _stat(session, target, "espn:999", "AAA", yds=12)
    _pass(session, target, "AAA", "BBB", "left", "short", receiver="espn:888")
    session.commit()
    assert [e.player_id for e in build_examples(session, [2024])] == [W1]


def test_espn_receiver_id_targets_count_for_canonical_player(session):
    _seed(session, w1_targeted=False)
    _espn_twin(session)
    for week in (1, 2, 3, 4):
        _pass(session, _gid(2024, week, f"O{week}", "AAA"), "AAA", f"O{week}", "right", "deep",
              receiver=ESPN_W1, epa=0.6)
    session.commit()
    ex = build_examples(session, [2024])[0]
    scores = _zone_scores(session, 2024, "AAA", "BBB")
    right_deep = [z[:2] for z in PASS_ZONES].index(("right", "deep"))
    assert scores[right_deep] != 0.0
    assert math.isclose(ex.edge, scores[right_deep])


def _history_2023(s, team, players, weeks=(1, 2, 3, 4)):
    """Prior-season games so a receiver qualifies early in 2024."""
    for week in weeks:
        gid = _game(s, 2023, week, team, f"P{week}")
        for pid, name in players:
            _stat(s, gid, pid, team, yds=30)
            _snap(s, gid, 2023, week, name, team, 1.0)


def test_build_upcoming_uses_latest_covered_team_game(session):
    _history_2023(session, "AAA", [(W1, NAME)])
    target = _seed(session, target_status="scheduled")
    # AAA's week-4 game is final but its stat and snap rows are not loaded yet.
    week4 = _gid(2024, 4, "O4", "AAA")
    session.execute(delete(PlayerGameStat).where(PlayerGameStat.game_id == week4))
    session.execute(delete(SnapCount).where(SnapCount.game_id == week4))
    # ZZZ has no covered 2024 game at all; its 2023 receiver must just drop out.
    session.add(Player(id="00-OLD", name="Old Guy", position="WR", team="ZZZ"))
    _history_2023(session, "ZZZ", [("00-OLD", "Old Guy")])
    for week in (1, 2, 3, 4):
        gid = _game(session, 2024, week, "ZZZ", f"Q{week}")
        _pass(session, gid, "ZZZ", f"Q{week}", "left", "short", epa=0.4)
        ygid = _game(session, 2024, week, f"Y{week}", "YYY")
        _pass(session, ygid, f"Y{week}", "YYY", "left", "short", epa=0.3)
    _game(session, 2024, 5, "ZZZ", "YYY", status="scheduled")
    session.commit()
    upcoming = build_upcoming(session, 2024)
    assert [(e.player_id, e.game_id, e.recent_yards) for e in upcoming] == [
        (W1, target, (30, 30, 11, 22, 33))]


def test_build_upcoming_week_one_is_empty(session):
    session.add(Player(id=W1, name=NAME, position="WR", team="AAA"))
    _history_2023(session, "AAA", [(W1, NAME)], weeks=(1, 2, 3, 4, 5, 6))
    _game(session, 2024, 1, "AAA", "BBB", status="scheduled")
    session.commit()
    assert build_upcoming(session, 2024) == []


def test_two_espn_ids_claiming_one_gsis_id_are_not_merged(session):
    from app.analytics.receiving_floor import _Index
    from app.analytics.usage import _espn_to_gsis
    _seed(session)
    session.add_all([Player(id="espn:111", name=NAME, team="AAA"),
                     Player(id="espn:222", name=NAME, team="AAA")])
    _stat(session, _gid(2024, 4, "O4", "AAA"), "espn:111", "AAA", yds=999)
    _pass(session, _gid(2024, 3, "O3", "AAA"), "AAA", "O3", "left", "short", receiver="espn:222")
    session.commit()
    assert _espn_to_gsis(session, {"espn:111", "espn:222"}) == {"espn:111": W1, "espn:222": W1}
    assert _Index(session, 2023, 2024).canon == {}
    build_examples(session, [2024])  # no error


def test_espn_jr_is_not_merged_into_gsis_sr_teammate(session):
    from app.analytics.receiving_floor import _Index
    from app.analytics.usage import _espn_to_gsis
    _seed(session)
    session.add_all([Player(id="00-SR", name=NAME + " Sr.", position="WR", team="AAA"),
                     Player(id="espn:333", name=NAME + " Jr.", team="AAA")])
    _stat(session, _gid(2024, 2, "O2", "AAA"), "espn:333", "AAA", yds=999)
    session.commit()
    assert _espn_to_gsis(session, {"espn:333"})  # the raw helper would merge it
    assert _Index(session, 2023, 2024).canon == {}
    build_examples(session, [2024])  # no error
