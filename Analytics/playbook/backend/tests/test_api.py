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
    r = client.get("/api/modeling/receiving-floor", params={"season": 2030, "phase": "reg"})
    assert r.status_code == 200
    body = r.json()
    assert body["games"] == [] and body["note"]
    assert body["safe"] is False and body["verified_season"] is None


def test_receiving_floor_endpoint_shape(client, session):
    _seed_floor(session)
    r = client.get("/api/modeling/receiving-floor", params={"season": 2024, "phase": "reg"})
    assert r.status_code == 200
    assert r.headers["Cache-Control"] == "public, max-age=300"
    body = r.json()
    assert set(body) == {"season", "phase", "cutoff", "safe", "verified_season",
                         "verified_hit_rate", "games", "note"}
    assert body["cutoff"] is None  # nothing earlier than 2024 to tune on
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


def _window(rate, test_season=2025):
    return {"windows": [{"train_seasons": [], "tune_season": test_season - 1,
                         "test_season": test_season, "games": 1, "tuned": True,
                         "cutoff": 0.9, "floor_cutoff_used": 0.9, "floor_games": 1,
                         "floor_hit_rate": rate, "calibration": {}}]}


@pytest.mark.parametrize("rate,safe", [(0.85, False), (0.90, True), (None, False)])
def test_safe_label_follows_latest_test_hit_rate(client, monkeypatch, rate, safe):
    from app.analytics import receiving_floor_model as m
    monkeypatch.setattr(m, "backtest", lambda examples: _window(rate))
    body = client.get("/api/modeling/receiving-floor",
                      params={"season": 2030, "phase": "reg"}).json()
    assert body["safe"] is safe
    assert body["verified_season"] == 2025 and body["verified_hit_rate"] == rate


def test_safe_label_false_when_no_windows(client, monkeypatch):
    from app.analytics import receiving_floor_model as m
    monkeypatch.setattr(m, "backtest", lambda examples: {"windows": []})
    body = client.get("/api/modeling/receiving-floor", params={"season": 2030}).json()
    assert body["safe"] is False
    assert body["verified_season"] is None and body["verified_hit_rate"] is None
