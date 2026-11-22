"""Rookie year is derived from nflverse rosters and stored on players."""
from contextlib import contextmanager

import polars as pl

from app.data import nflverse_source as nv
from app.db.models import Player


def test_rookie_year_is_derived_and_stored(session, monkeypatch):
    session.add_all([
        Player(id="00-0000001", name="Has Rookie Year"),
        Player(id="00-0000002", name="Entry Year Only"),
        Player(id="00-0000003", name="Years Exp Only"),
    ])
    session.commit()

    roster = pl.DataFrame({
        "gsis_id": ["00-0000001", "00-0000002", "00-0000003", "00-9999999"],
        "rookie_year": [2024, None, None, 2020],
        "entry_year": [2023, 2023, None, 2020],
        "years_exp": [1, 2, 0, 5],
        "season": [2025, 2025, 2025, 2025],
    }, schema_overrides={"rookie_year": pl.Int64, "entry_year": pl.Int64})
    monkeypatch.setattr(nv.nflreadpy, "load_rosters", lambda seasons: roster)

    @contextmanager
    def fake_session():
        yield session
        session.commit()

    monkeypatch.setattr(nv, "db_session", fake_session)

    assert nv.sync_rookie_years(2025) == 3

    session.expire_all()
    got = {p.id: p.rookie_year for p in session.query(Player).all()}
    assert got == {"00-0000001": 2024, "00-0000002": 2023, "00-0000003": 2025}
    assert session.get(Player, "00-9999999") is None


def _patch(monkeypatch, session, roster):
    monkeypatch.setattr(nv.nflreadpy, "load_rosters", lambda seasons: roster)

    @contextmanager
    def fake_session():
        yield session
        session.commit()

    monkeypatch.setattr(nv, "db_session", fake_session)


def test_nan_and_non_numeric_cells_are_skipped(session, monkeypatch):
    session.add_all([Player(id="00-0000001", name="A"),
                     Player(id="00-0000002", name="B"),
                     Player(id="00-0000003", name="C")])
    session.commit()
    roster = pl.DataFrame({
        "gsis_id": ["00-0000001", "00-0000002", "00-0000003"],
        "rookie_year": [float("nan"), None, 2022.0],
        "entry_year": [None, None, None],
        "years_exp": ["n/a", "abc", "3"],
        "season": [2025, 2025, 2025],
    }, schema_overrides={"entry_year": pl.Float64})
    _patch(monkeypatch, session, roster)

    assert nv.sync_rookie_years(2025) == 1

    session.expire_all()
    got = {p.id: p.rookie_year for p in session.query(Player).all()}
    assert got == {"00-0000001": None, "00-0000002": None, "00-0000003": 2022}


def test_sync_rookies_cli_exits_nonzero_when_nothing_updated(session, monkeypatch):
    from app import cli
    _patch(monkeypatch, session, pl.DataFrame())
    assert cli._cmd_sync_rookies(2024, 2025) == 1
