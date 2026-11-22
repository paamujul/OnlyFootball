"""Endpoint smoke tests: every route must execute its SQL on both backends.

The point is dialect coverage, not analytics correctness. Nothing previously
exercised the API layer, which is how func.iif() -- SQLite-only, in the one
endpoint every page load hits -- sat in /api/seasons undetected.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.routes import router
from app.db.session import get_db
from tests.conftest import load_fixture_game


@pytest.fixture()
def client(engine, session):
    game = load_fixture_game(session)
    # plain TestClient (not a context manager) so the app lifespan -- and with
    # it the self-seed and the live ingester -- never starts
    from app.main import app

    Testing = sessionmaker(bind=engine)

    def override_get_db():
        # must be a generator like the real dependency: a plain factory leaves
        # every request's session open, which deadlocks the Postgres teardown
        s = Testing()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db
    c = TestClient(app)
    c.game = game
    yield c
    app.dependency_overrides.clear()


def test_seasons(client):
    """Regression: this endpoint used SQLite-only iif() and 500'd on Postgres."""
    body = client.get("/api/seasons").json()
    assert body and body[0]["phases"]
    assert all(isinstance(p["played"], int) for s in body for p in s["phases"])


def test_teams_and_team_detail(client):
    g = client.game
    q = {"season": g["season"], "phase": g["phase"]}
    assert client.get("/api/teams", params=q).status_code == 200

    for team in (g["home_team"], g["away_team"]):
        assert client.get(f"/api/teams/{team}", params=q).status_code == 200
        assert client.get(f"/api/teams/{team}/defense", params=q).status_code == 200
        r = client.get(f"/api/teams/{team}/roster", params={**q, "side": "offense"})
        assert r.status_code == 200


def test_teams_carry_a_win_loss_record(client):
    g = client.game
    rows = client.get("/api/teams", params={"season": g["season"], "phase": g["phase"]}).json()
    assert all({"wins", "losses", "ties"} <= set(t) for t in rows)
    # every final game gives one team a win and the other a loss (or both a tie)
    assert sum(t["wins"] for t in rows) == sum(t["losses"] for t in rows)


def test_lineup_impact(client):
    g = client.game
    q = {"season": g["season"], "phase": g["phase"], "side": "defense"}
    roster = client.get(f"/api/teams/{g['home_team']}/roster", params=q).json()
    ids = [p["player_id"] for p in roster][:2] or ["espn:0"]
    r = client.get(f"/api/teams/{g['home_team']}/lineup-impact",
                   params={**q, "players": ",".join(ids)})
    assert r.status_code == 200


def test_player_endpoints(client):
    g = client.game
    roster = client.get(f"/api/teams/{g['home_team']}/roster",
                        params={"season": g["season"], "phase": g["phase"],
                                "side": "offense"}).json()
    pid = roster[0]["player_id"] if roster else "espn:0"
    r = client.get(f"/api/players/{pid}/quarters",
                   params={"season": g["season"], "phase": g["phase"]})
    assert r.status_code == 200
    assert client.get(f"/api/players/{pid}/routes",
                      params={"game": g["id"]}).status_code == 200


def test_compare(client):
    g = client.game
    r = client.get("/api/compare", params={
        "teamA": g["home_team"], "teamB": g["away_team"],
        "season": g["season"], "phase": g["phase"]})
    assert r.status_code == 200


def test_live_and_status(client):
    assert client.get("/api/live").status_code == 200
    body = client.get("/api/status").json()
    assert body["games_in_db"] == 1
    assert "recent" in body


def test_health_reports_stale_when_nothing_has_synced(client):
    """No successful sync yet -> 503, so UptimeRobot catches a wedged ingester."""
    r = client.get("/api/health")
    assert r.status_code == 503
    assert r.json()["status"] == "stale"


def test_health_ok_after_a_successful_sync(client, session):
    from app.db.models import SyncLog
    session.add(SyncLog(source="espn", scope="tick", status="ok"))
    session.commit()
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_heatmap_redzone_matchup(client):
    g = client.game
    q = {"teamA": g["home_team"], "teamB": g["away_team"],
         "season": g["season"], "phase": g["phase"]}
    r = client.get("/api/heatmap/redzone/matchup", params=q)
    assert r.status_code == 200
    assert "Cache-Control" in r.headers
    body = r.json()
    assert body["sample_games_window"] == 16
    assert "map_a_vs_b" in body and "map_b_vs_a" in body
    r2 = client.get("/api/heatmap/redzone/matchup", params={**q, "games": 3})
    assert r2.json()["sample_games_window"] == 3


def test_heatmap_redzone_matchup_excludes_plays_outside_red_zone(client, session):
    """The route must pass red_zone=True: a 60-yard-line play is in /matchup only."""
    from app.db.models import Play

    g = client.game
    for pid, yl in ((900001, 8), (900002, 60)):
        session.add(Play(
            game_id=g["id"], play_id=pid, posteam=g["home_team"], defteam=g["away_team"],
            play_type="pass", pass_location="left", pass_depth="deep",
            air_yards=30.0, yards_gained=30.0, complete_pass=True, touchdown=False,
            epa=0.1, success=True, yardline_100=yl))
    session.commit()
    q = {"teamA": g["home_team"], "teamB": g["away_team"],
         "season": g["season"], "phase": g["phase"]}

    def left_deep_attempts(resp):
        zones = resp.json()["map_a_vs_b"]["passing_zones"]
        z = next(z for z in zones if z["location"] == "left" and z["depth_band"] == "deep")
        return z["offense"]["attempts"]

    red = client.get("/api/heatmap/redzone/matchup", params=q)
    full = client.get("/api/heatmap/matchup", params=q)
    assert red.headers["Cache-Control"] == "public, max-age=300"
    # the red-zone response keeps the yl=8 play and drops the yl=60 play
    assert left_deep_attempts(full) - left_deep_attempts(red) >= 1
    assert left_deep_attempts(red) >= 1


# --- receiving floor ---------------------------------------------------------

def _seed_floor(session):
    """2024 history with one labelled example (week 5) and AAA/BBB scheduled in week 6."""
    from tests.test_receiving_floor import _game, _history_2023, _seed, NAME, W1
    _history_2023(session, "AAA", [(W1, NAME)])
    _seed(session)
    _game(session, 2024, 6, "AAA", "BBB", status="scheduled")
    session.commit()


def test_receiving_floor_endpoint_empty_when_nothing_scheduled(client):
    r = client.get("/api/modeling/receiving-floor", params={"season": 2025, "phase": "reg"})
    assert r.status_code == 200
    body = r.json()
    assert body["games"] == [] and body["note"]
    assert body["safe"] is False and body["verified_season"] is None
    assert body["cutoff_used"] == 0.90


def test_receiving_floor_endpoint_shape(client, session):
    _seed_floor(session)
    r = client.get("/api/modeling/receiving-floor", params={"season": 2024, "phase": "reg"})
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "public, max-age=300"
    body = r.json()
    assert set(body) == {"season", "phase", "cutoff", "safe", "verified_season",
                         "verified_hit_rate", "games", "note",
                         "cutoff_source", "verified_floor_games", "cutoff_used"}
    assert body["cutoff"] is None and body["cutoff_source"] == "default"
    from app.analytics.receiving_floor_model import CUTOFF_LADDER as _L
    assert body["cutoff_used"] == _L[0]
    (game,) = body["games"]
    assert (game["week"], game["home"], game["away"]) == (6, "AAA", "BBB")
    (rec,) = game["receivers"]
    assert rec["edge_bin"] in {"tough", "neutral", "soft"}
    assert list(rec["yard_probs"]) == [str(t) for t in range(10, 101, 10)]
    assert list(rec["catch_probs"]) == [str(k) for k in range(2, 9)]
    for probs in (rec["yard_probs"], rec["catch_probs"]):
        vals = list(probs.values())
        assert vals == sorted(vals, reverse=True)
    # untuned: floors still come from the first ladder value
    from app.analytics.receiving_floor_model import CUTOFF_LADDER
    expected = [int(t) for t, p in rec["yard_probs"].items() if p >= CUTOFF_LADDER[0]]
    assert rec["floor"] == (max(expected) if expected else None)


def test_receiving_floor_non_reg_phase_returns_no_games(client, session):
    _seed_floor(session)
    r = client.get("/api/modeling/receiving-floor", params={"season": 2024, "phase": "post"})
    assert r.status_code == 200 and r.json()["games"] == []


def test_backtest_endpoint_returns_windows_list(client):
    r = client.get("/api/modeling/receiving-floor/backtest")
    assert r.status_code == 200
    assert r.json() == {"windows": []}
    assert r.headers["Cache-Control"] == "public, max-age=300"


def _window(rate, floor_games=100, test_season=2025, tuned=True):
    return {"windows": [{"train_seasons": [], "tune_season": test_season - 1,
                         "test_season": test_season, "games": 1, "tuned": tuned,
                         "cutoff": 0.9, "floor_cutoff_used": 0.9, "floor_games": floor_games,
                         "floor_hit_rate": rate, "calibration": {}}]}


@pytest.mark.parametrize("rate,floor_games,safe", [
    (0.85, 100, False), (0.90, 100, True), (None, 100, False),
    (0.95, 5, False), (0.90, 30, True), (0.90, 29, False)])
def test_safe_label_needs_rate_and_sample(client, session, monkeypatch, rate, floor_games, safe):
    from app.analytics import receiving_floor_model as m
    _seed_floor(session)
    monkeypatch.setattr(m, "backtest", lambda examples: _window(rate, floor_games))
    monkeypatch.setattr(m, "_live_cutoff", lambda labelled, season: 0.90)
    body = client.get("/api/modeling/receiving-floor",
                      params={"season": 2024, "phase": "reg"}).json()
    assert body["safe"] is safe
    assert body["verified_season"] == 2025 and body["verified_hit_rate"] == rate
    assert body["verified_floor_games"] == floor_games


def test_safe_false_when_latest_window_not_tuned(client, session, monkeypatch):
    from app.analytics import receiving_floor_model as m
    _seed_floor(session)
    monkeypatch.setattr(m, "backtest", lambda examples: _window(0.95, 250, tuned=False))
    monkeypatch.setattr(m, "_live_cutoff", lambda labelled, season: 0.90)
    body = client.get("/api/modeling/receiving-floor", params={"season": 2024}).json()
    assert body["safe"] is False and body["verified_hit_rate"] == 0.95


def test_safe_false_when_live_cutoff_is_default(client, session, monkeypatch):
    from app.analytics import receiving_floor_model as m
    _seed_floor(session)
    monkeypatch.setattr(m, "backtest", lambda examples: _window(0.95, 250))
    monkeypatch.setattr(m, "_live_cutoff", lambda labelled, season: None)
    body = client.get("/api/modeling/receiving-floor", params={"season": 2024}).json()
    assert body["safe"] is False and body["cutoff_source"] == "default"
    assert body["cutoff_used"] == m.CUTOFF_LADDER[0]


def test_cutoff_used_reports_tuned_value(client, session, monkeypatch):
    from app.analytics import receiving_floor_model as m
    _seed_floor(session)
    monkeypatch.setattr(m, "_live_cutoff", lambda labelled, season: 0.95)
    body = client.get("/api/modeling/receiving-floor", params={"season": 2024}).json()
    assert body["cutoff"] == 0.95 and body["cutoff_used"] == 0.95


def test_safe_label_false_when_no_windows(client, session, monkeypatch):
    from app.analytics import receiving_floor_model as m
    _seed_floor(session)
    monkeypatch.setattr(m, "backtest", lambda examples: {"windows": []})
    body = client.get("/api/modeling/receiving-floor", params={"season": 2024}).json()
    assert body["safe"] is False
    assert body["verified_season"] is None and body["verified_hit_rate"] is None
    assert body["verified_floor_games"] is None


# --- input bounds and example reuse ------------------------------------------

def _counting_build(monkeypatch, rows=()):
    from app.analytics import receiving_floor_model as m
    calls = []

    def fake(session, seasons):
        calls.append(list(seasons))
        return list(rows)
    monkeypatch.setattr(m, "build_examples", fake)
    return calls


def test_junk_inputs_never_build_examples(client, session, monkeypatch):
    _seed_floor(session)
    calls = _counting_build(monkeypatch)
    for season in (99999, 1900):
        r = client.get("/api/modeling/receiving-floor", params={"season": season})
        assert r.status_code == 200
        body = r.json()
        assert body["games"] == [] and body["safe"] is False and body["cutoff"] is None
        assert body["verified_season"] is None and body["cutoff_source"] == "default"
        assert client.get("/api/modeling/receiving-floor/backtest",
                          params={"season": season}).json() == {"windows": []}
    assert client.get("/api/modeling/receiving-floor",
                      params={"season": 2024, "phase": "bogus"}).status_code == 422
    assert calls == []


def test_two_valid_seasons_share_one_examples_build(client, session, monkeypatch):
    from tests.test_receiving_floor import _season_examples
    _seed_games(session, range(2021, 2026))
    rows = [e for y in range(2021, 2026) for e in _season_examples(y, n=40)]
    calls = _counting_build(monkeypatch, rows)
    for season in (2024, 2025):
        assert client.get("/api/modeling/receiving-floor",
                          params={"season": season}).status_code == 200
    client.get("/api/modeling/receiving-floor/backtest", params={"season": 2023})
    assert len(calls) == 1 and calls[0] == list(range(2021, 2026))


def _seed_games(session, seasons, extra=()):
    from app.db.models import Game
    for y in seasons:
        session.merge(Game(id=f"S{y}", season=y, phase="reg", week=1, home_team="HHH",
                           away_team="VVV", status="final"))
    for gid, week in extra:
        session.merge(Game(id=gid, season=2025, phase="reg", week=week, home_team=f"H{gid}",
                           away_team=f"V{gid}", status="scheduled"))
    session.commit()


def test_backtest_explicit_season_with_real_windows(client, session, monkeypatch):
    from tests.test_receiving_floor import _season_examples
    _seed_games(session, range(2021, 2026))
    _counting_build(monkeypatch, [e for y in range(2021, 2026)
                                  for e in _season_examples(y, n=120)])
    full = client.get("/api/modeling/receiving-floor/backtest", params={"season": 2025}).json()
    assert [w["test_season"] for w in full["windows"]] == [2024, 2025]
    early = client.get("/api/modeling/receiving-floor/backtest", params={"season": 2024}).json()
    assert [w["test_season"] for w in early["windows"]] == [2024]
    default = client.get("/api/modeling/receiving-floor/backtest").json()
    assert default == full


# --- report ordering, rounding, tuning ----------------------------------------

def _live_setup(session, monkeypatch, upcoming_spec, probs_by_name=None, history=range(2021, 2025)):
    """Synthetic history 2021-2024, scheduled games in 2025, patched upcoming list."""
    import dataclasses
    from app.analytics import receiving_floor_model as m
    from app.analytics.receiving_floor import Example
    from tests.test_receiving_floor import _ex, _season_examples
    games = sorted({(gid, wk) for gid, wk, _ in upcoming_spec})
    _seed_games(session, range(2021, 2026), extra=games)
    hist = [e for y in history for e in _season_examples(y, n=120)]
    up = [dataclasses.replace(_ex(season=2025, week=wk), game_id=gid, name=name,
                              player_id=f"U-{gid}-{name}", yards=None, catches=None)
          for gid, wk, name in upcoming_spec]
    monkeypatch.setattr(m, "build_examples", lambda s, seasons: list(hist))
    monkeypatch.setattr(m, "build_upcoming", lambda s, season: list(up))
    if probs_by_name:
        real = m.predict
        monkeypatch.setattr(m, "predict", lambda model, ex: m.Prediction(
            yard_probs=probs_by_name[ex.name], catch_probs={k: 0.5 for k in range(2, 9)})
            if ex.name in probs_by_name else real(model, ex))
    return hist, up


def _probs(floor, p=0.99):
    """Yard probs that pass any cutoff up to ``floor`` and nothing above (None -> none)."""
    return {t: (p if floor is not None and t <= floor else 0.05) for t in range(10, 101, 10)}


def test_receiver_and_game_sort_order(client, session, monkeypatch):
    spec = [("g_a", 11, "Zed"), ("g_z", 10, "Cy"), ("g_b", 10, "Bob"), ("g_z", 10, "Di"),
            ("g_z", 10, "Al"), ("g_z", 10, "Bob"), ("g_b", 10, "Eve")]
    probs = {"Zed": _probs(30), "Cy": _probs(None), "Bob": _probs(50), "Di": _probs(80),
             "Al": _probs(50), "Eve": _probs(20)}
    _live_setup(session, monkeypatch, spec, probs)
    body = client.get("/api/modeling/receiving-floor", params={"season": 2025}).json()
    assert [g["game_id"] for g in body["games"]] == ["g_b", "g_z", "g_a"]
    order = {g["game_id"]: [(r["name"], r["floor"]) for r in g["receivers"]]
             for g in body["games"]}
    assert order["g_z"] == [("Di", 80), ("Al", 50), ("Bob", 50), ("Cy", None)]
    assert order["g_b"] == [("Bob", 50), ("Eve", 20)]
    assert order["g_a"] == [("Zed", 30)]


def test_probabilities_rounded_to_four_decimals(client, session, monkeypatch):
    probs = {"Al": {t: 0.123456789 for t in range(10, 101, 10)}}
    _live_setup(session, monkeypatch, [("g_a", 10, "Al")], probs)
    from app.analytics import receiving_floor_model as m
    real = m.predict
    monkeypatch.setattr(m, "predict", lambda model, ex: m.Prediction(
        yard_probs=probs["Al"], catch_probs={k: 0.987654321 for k in range(2, 9)})
        if ex.name == "Al" else real(model, ex))
    rec = client.get("/api/modeling/receiving-floor",
                     params={"season": 2025}).json()["games"][0]["receivers"][0]
    assert set(rec["yard_probs"].values()) == {0.1235}
    assert set(rec["catch_probs"].values()) == {0.9877}


def test_tuned_cutoff_used_for_floors_and_reported(client, session, monkeypatch):
    from app.analytics import receiving_floor_model as m
    probs = {"Al": {t: 0.96 if t <= 40 else 0.2 for t in range(10, 101, 10)}}
    _live_setup(session, monkeypatch, [("g_a", 10, "Al")], probs)
    seen = []
    monkeypatch.setattr(m, "tune_cutoff", lambda scored, *a, **k: (seen.append(scored), 0.95)[1])
    body = client.get("/api/modeling/receiving-floor", params={"season": 2025}).json()
    assert body["cutoff"] == 0.95 and body["cutoff_source"] == "tuned"
    assert body["games"][0]["receivers"][0]["floor"] == 40
    assert seen  # live tuning ran


def test_tuned_cutoff_beats_default_floor(client, session, monkeypatch):
    """0.93 and 0.90 give different floors: the floor must come from the tuned value."""
    from app.analytics import receiving_floor_model as m
    probs = {"Al": {t: 0.92 if t <= 40 else (0.94 if t == 60 else 0.1)
                    for t in range(10, 101, 10)}}
    _live_setup(session, monkeypatch, [("g_a", 10, "Al")], probs)
    monkeypatch.setattr(m, "tune_cutoff", lambda scored, *a, **k: 0.93)
    body = client.get("/api/modeling/receiving-floor", params={"season": 2025}).json()
    assert body["games"][0]["receivers"][0]["floor"] == 60  # only 60 clears 0.93


def test_untuned_live_cutoff_is_default_source(client, session, monkeypatch):
    from app.analytics import receiving_floor_model as m
    probs = {"Al": {t: 0.92 if t <= 40 else 0.1 for t in range(10, 101, 10)}}
    _live_setup(session, monkeypatch, [("g_a", 10, "Al")], probs)
    monkeypatch.setattr(m, "tune_cutoff", lambda scored, *a, **k: None)
    body = client.get("/api/modeling/receiving-floor", params={"season": 2025}).json()
    assert body["cutoff"] is None and body["cutoff_source"] == "default"
    assert body["games"][0]["receivers"][0]["floor"] == 40  # 0.92 >= ladder[0]=0.90


def test_live_tuning_never_sees_tune_season_or_later(session, monkeypatch):
    from app.analytics import receiving_floor_model as m
    hist, _ = _live_setup(session, monkeypatch, [("g_a", 10, "Al")])
    fits, scored_seasons = [], []
    real_fit = m.fit_model
    monkeypatch.setattr(m, "fit_model", lambda train: (fits.append({e.season for e in train}),
                                                      real_fit(train))[1])
    real_tune = m.tune_cutoff
    monkeypatch.setattr(m, "tune_cutoff", lambda scored, *a, **k: (
        scored_seasons.append(len(scored)), real_tune(scored, *a, **k))[1])
    labelled = [e for e in hist if e.yards is not None]
    m._live_cutoff(labelled, 2025)
    assert fits == [{2021, 2022, 2023}]          # trained strictly before tune season 2024
    assert scored_seasons == [sum(e.season == 2024 for e in labelled)]


def test_repeated_requests_return_equal_payloads(client, session, monkeypatch):
    from app.analytics import receiving_floor_model as m
    _live_setup(session, monkeypatch, [("g_a", 10, "Al"), ("g_a", 10, "Bob")])
    first = client.get("/api/modeling/receiving-floor", params={"season": 2025}).json()
    again = client.get("/api/modeling/receiving-floor", params={"season": 2025}).json()
    m.clear_floor_cache()
    fresh = client.get("/api/modeling/receiving-floor", params={"season": 2025}).json()
    assert first == again == fresh and first["games"]


def test_junk_requests_cannot_evict_examples_cache(client, session, monkeypatch):
    from tests.test_receiving_floor import _season_examples
    _seed_games(session, range(2021, 2026))
    calls = _counting_build(monkeypatch, [e for y in range(2021, 2026)
                                          for e in _season_examples(y, n=40)])
    assert client.get("/api/modeling/receiving-floor", params={"season": 2025}).status_code == 200
    for season in [*range(1, 41), 99999, 1900]:
        client.get("/api/modeling/receiving-floor", params={"season": season})
        client.get("/api/modeling/receiving-floor/backtest", params={"season": season})
    for season in (2024, 2025, 2030):
        for phase in ("post", "pre"):
            body = client.get("/api/modeling/receiving-floor",
                              params={"season": season, "phase": phase}).json()
            assert body["games"] == [] and body["phase"] == phase
    for season in range(2021, 2026):
        client.get("/api/modeling/receiving-floor", params={"season": season})
        client.get("/api/modeling/receiving-floor/backtest", params={"season": season})
    assert len(calls) == 1


def test_receiving_floor_ii_endpoint(client):
    r = client.get("/api/modeling/receiving-floor-ii")
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "public, max-age=300"
    body = r.json()
    assert body["season"] == 2026 and body["games"] == [] and body["safe"] is False
