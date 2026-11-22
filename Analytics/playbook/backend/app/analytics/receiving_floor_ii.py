"""Receiving-yards floor II: top-3 receivers per team, 2026 only.

Every example describes one of a team's top-3 receivers in one regular-season
game. The top 3 are ranked by targets over the team's previous 4 completed
games, as of that game, so nothing from the game itself or later moves a
player's slot. Snap counts are used only to record played games (0-yard ones) and to resolve
name ambiguity, never as a qualification rule.

Ranking comes first and filters second. All eligible WR/TE (not rookies) with a
row for the team in those games are ranked and the top 3 take slots 1 to 3;
a ranked player without 3 earlier games, without a row in the game (or, for
upcoming games, in the team's latest completed game), or with an ambiguous row
is then dropped. His slot is not handed to the 4th player.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict

from sqlalchemy.orm import Session

from app.analytics.receiving_floor import (
    TEAM_WINDOW, Example, _Index, _next_week, _Played)
from app.db.models import Game

SEASON = 2026
TOP_N = 3                  # receivers per team per game
RANK_GAMES = 4             # team games whose targets decide the slots
MIN_PLAYER_GAMES = 3       # earlier games a receiver needs

assert RANK_GAMES <= TEAM_WINDOW, (
    "RANK_GAMES slices the index's TEAM_WINDOW games; raising it past TEAM_WINDOW does nothing")


class _Top3:
    """Per-player played games and the top-3 ranking on top of an ``_Index``."""

    def __init__(self, idx: _Index):
        self.idx = idx
        played: dict[str, list[_Played]] = defaultdict(list)
        by_game: dict[str, list[str]] = defaultdict(list)
        for (game_id, pid), row in idx.stats.items():
            g = idx.games[game_id]
            by_game[game_id].append(pid)
            played[pid].append(_Played((g.season, g.week), game_id, 0.0, row.yards))
        for lst in played.values():
            lst.sort(key=lambda p: p.order)
        self.played = dict(played)
        self._orders = {pid: [p.order for p in lst] for pid, lst in self.played.items()}
        self._by_game = dict(by_game)

    def earlier(self, pid: str, season: int, week: int) -> list[_Played]:
        """His games strictly before (season, week)."""
        lst = self.played.get(pid, [])
        return lst[:bisect_left(self._orders.get(pid, []), (season, week))]

    def ranked(self, season: int, team: str, week: int) -> list[str]:
        """Top-``TOP_N`` eligible receivers by targets for ``team`` before ``week``."""
        games = self.idx._prior_team_games(season, team, week)[-RANK_GAMES:]
        targets: dict[str, int] = defaultdict(int)
        yards: dict[str, int] = defaultdict(int)
        for g in games:
            for pid in self._by_game.get(g.id, ()):
                row = self.idx.stats[(g.id, pid)]
                if row.team != team or not self.idx.is_receiver(pid, season):
                    continue
                targets[pid] += self.idx.targets.get((g.id, pid), 0)
                yards[pid] += row.yards
        order = sorted(targets, key=lambda pid: (-targets[pid], -yards[pid], pid))
        return order[:TOP_N]

    def examples_for(self, game: Game, team: str, week: int, row_game_id: str,
                     labelled: bool) -> list[Example]:
        """Examples for ``team``'s top 3 in ``game``.

        Each ranked player needs a row for ``team`` in ``row_game_id`` (the game
        itself when labelled, else the team's latest completed game).
        """
        out: list[Example] = []
        for slot, pid in enumerate(self.ranked(game.season, team, week), start=1):
            key = (row_game_id, pid)
            row = self.idx.stats.get(key)
            if row is None or row.team != team or key in self.idx.ambiguous:
                continue
            prev = self.earlier(pid, game.season, week)
            if len(prev) < MIN_PLAYER_GAMES:
                continue
            ex = self.idx.example_from(
                pid, game, team,
                row.yards if labelled else None, row.catches if labelled else None,
                prev, slot=slot)
            if ex is not None:
                out.append(ex)
        return out


def _sort(examples: list[Example]) -> list[Example]:
    return sorted(examples, key=lambda e: (e.week, e.game_id, e.team, e.slot))


def build_examples_ii(session: Session, season: int = SEASON) -> list[Example]:
    """One example per top-3 receiver per team in each completed regular-season game."""
    idx = _Index(session, season, season)
    top = _Top3(idx)
    out: list[Example] = []
    for g in idx.games.values():
        if g.season != season or g.status != "final":
            continue
        for team in (g.home_team, g.away_team):
            out.extend(top.examples_for(g, team, g.week, g.id, labelled=True))
    return _sort(out)


def build_upcoming_ii(session: Session, season: int = SEASON) -> list[Example]:
    """Top-3 receivers of both teams in the earliest week with scheduled games."""
    next_week = _next_week(session, season)
    if next_week is None:
        return []
    idx = _Index(session, season, season)
    top = _Top3(idx)
    out: list[Example] = []
    for g in idx.games.values():
        if g.season != season or g.week != next_week or g.status != "scheduled":
            continue
        for team in (g.home_team, g.away_team):
            prior = idx._prior_team_games(season, team, next_week)
            if not prior:
                continue
            out.extend(top.examples_for(g, team, next_week, prior[-1].id, labelled=False))
    return _sort(out)


__all__ = ["MIN_PLAYER_GAMES", "RANK_GAMES", "SEASON", "TOP_N",
           "build_examples_ii", "build_upcoming_ii"]
