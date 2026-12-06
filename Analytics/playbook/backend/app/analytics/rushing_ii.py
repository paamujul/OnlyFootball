"""Rushing II: top-2 running backs per team, 2026 only.

Mirrors ``receiving_floor_ii`` for rushers. Every example describes one of a
team's top-2 RBs in one regular-season game. The top 2 are ranked by carries
over the team's previous 4 completed games, as of that game (ties: rush yards,
then player id), so nothing from the game itself or later moves a slot.

Ranking comes first and filters second: all eligible RBs (not rookies) with a
row for the team in those games are ranked; a ranked player without 3 earlier
games, without a row in the game (or, for upcoming games, in the team's latest
completed game), or with an ambiguous row is dropped and his slot stays empty.

This has its own small index rather than widening ``receiving_floor._Index``,
so the receiving tabs cannot change behavior. Matchup edge uses run gaps only;
the form (recency weighting) lives in ``rushing_ii_model``.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from app.analytics.heatmap import (
    RUN_GAPS, _aggregate_run_gaps, calculate_favorability, normalize_run_gap)
from app.analytics.receiving_floor import (
    MIN_TEAM_GAMES, SHARE_GAMES, TEAM_WINDOW, _next_week, _Played, _safe_espn_to_gsis)
from app.analytics.usage import _norm_name
from app.db.models import Game, Play, Player, PlayerGameStat

SEASON = 2026
TOP_N = 2                  # rushers per team per game
RANK_GAMES = 4             # team games whose carries decide the slots
MIN_PLAYER_GAMES = 3       # earlier games a rusher needs
RUSHER_POSITION = "RB"

assert RANK_GAMES <= TEAM_WINDOW, (
    "RANK_GAMES slices the TEAM_WINDOW games; raising it past TEAM_WINDOW does nothing")

_GAP_KEYS = [k for k, _, _, _ in RUN_GAPS]


@dataclass(frozen=True)
class RushExample:
    player_id: str
    name: str
    team: str
    opponent: str
    game_id: str
    season: int
    week: int
    edge: float
    recent_yards: tuple[int, ...]   # every earlier game of the season, oldest first
    yards: int | None
    carries: int | None
    slot: int | None = None


@dataclass(frozen=True)
class _RushRow:
    team: str
    yards: int
    carries: int   # rush_att is NULL on some ESPN-sourced rows: counted as 0


class _RushIndex:
    """In-memory view of one season's final games, RB stat rows and run plays."""

    def __init__(self, session: Session, season: int):
        self.season = season
        self.games: dict[str, Game] = {
            g.id: g for g in session.scalars(
                select(Game).where(Game.season == season, Game.phase == "reg"))
        }
        self.team_games: dict[str, list[Game]] = defaultdict(list)
        for g in self.games.values():
            if g.status == "final":
                self.team_games[g.home_team].append(g)
                self.team_games[g.away_team].append(g)
        for lst in self.team_games.values():
            lst.sort(key=lambda g: g.week)

        rows = session.execute(
            select(PlayerGameStat.game_id, PlayerGameStat.player_id, PlayerGameStat.team,
                   PlayerGameStat.rush_yds, PlayerGameStat.rush_att, Player)
            .join(Player, Player.id == PlayerGameStat.player_id)
            .join(Game, Game.id == PlayerGameStat.game_id)
            .where(Game.season == season, Game.phase == "reg", Game.status == "final")
        ).all()

        self.run_plays: dict[str, list[Play]] = defaultdict(list)
        plays = session.scalars(
            select(Play)
            .options(load_only(Play.game_id, Play.play_id, Play.posteam, Play.defteam,
                               Play.play_type, Play.run_location, Play.run_gap,
                               Play.rusher_id, Play.yards_gained, Play.touchdown,
                               Play.epa, Play.success, raiseload=True))
            .join(Game, Game.id == Play.game_id)
            .where(Game.season == season, Game.phase == "reg", Game.status == "final",
                   Play.play_type == "run")
        )
        for p in plays:
            self.run_plays[p.game_id].append(p)

        # Same espn: -> gsis folding as the receiving index; unresolved ids stay as is.
        espn_ids = {row[1] for row in rows if row[1].startswith("espn:")}
        espn_ids.update(p.rusher_id for plist in self.run_plays.values() for p in plist
                        if p.rusher_id and p.rusher_id.startswith("espn:"))
        self.canon: dict[str, str] = _safe_espn_to_gsis(session, espn_ids)
        player_rows: dict[str, Player] = {row[5].id: row[5] for row in rows}
        missing = set(self.canon.values()) - set(player_rows)
        if missing:
            player_rows.update(
                (pl.id, pl) for pl in session.scalars(select(Player).where(Player.id.in_(missing))))

        self.players: dict[str, Player] = {}
        self.stats: dict[tuple[str, str], _RushRow] = {}
        by_name: dict[tuple[str, str, str], set[str]] = defaultdict(set)
        from_alias: set[tuple[str, str]] = set()
        for game_id, raw_pid, team, yds, att, _ in rows:
            pid = self.canon.get(raw_pid, raw_pid)
            skey = (game_id, pid)
            if skey in self.stats:
                if pid != raw_pid or skey not in from_alias:
                    continue  # keep the gsis row; never sum an espn: duplicate into it
            elif pid != raw_pid:
                from_alias.add(skey)
            if pid == raw_pid:
                from_alias.discard(skey)
            player = player_rows[pid]
            self.players[pid] = player
            self.stats[skey] = _RushRow(team, int(yds or 0), int(att or 0))
            by_name[(game_id, team, _norm_name(player.name))].add(pid)

        # A name shared by two players on one team in one game cannot be joined.
        self.ambiguous: set[tuple[str, str]] = {
            (gid, pid) for (gid, _, _), pids in by_name.items() if len(pids) > 1 for pid in pids
        }

        played: dict[str, list[_Played]] = defaultdict(list)
        self.by_game: dict[str, list[str]] = defaultdict(list)
        for (game_id, pid), row in self.stats.items():
            g = self.games[game_id]
            self.by_game[game_id].append(pid)
            played[pid].append(_Played((g.season, g.week), game_id, 0.0, row.yards))
        for lst in played.values():
            lst.sort(key=lambda p: p.order)
        self.played = dict(played)
        self._orders = {pid: [p.order for p in lst] for pid, lst in self.played.items()}

        # (game_id, canonical rusher id) -> carries per run gap; each play once.
        self.gap_carries: dict[tuple[str, str], Counter] = defaultdict(Counter)
        for gid, plist in self.run_plays.items():
            for p in plist:
                if p.rusher_id:
                    rid = self.canon.get(p.rusher_id, p.rusher_id)
                    self.gap_carries[(gid, rid)][normalize_run_gap(p.run_location, p.run_gap)] += 1

        self._gap_cache: dict[tuple[int, str, str], list[float] | None] = {}

    # -- player side ---------------------------------------------------------
    def is_rusher(self, pid: str, season: int) -> bool:
        player = self.players.get(pid)
        return (player is not None and player.position == RUSHER_POSITION
                and player.rookie_year != season)

    def earlier(self, pid: str, season: int, week: int) -> list[_Played]:
        """His games strictly before (season, week)."""
        lst = self.played.get(pid, [])
        return lst[:bisect_left(self._orders.get(pid, []), (season, week))]

    def gap_weights(self, pid: str, prev: list[_Played]) -> list[float]:
        """His share of carries per run gap over his last SHARE_GAMES games, even if none."""
        counts: Counter = Counter()
        for p in prev[-SHARE_GAMES:]:
            counts.update(self.gap_carries.get((p.game_id, pid), {}))
        total = sum(counts.values())
        if total == 0:
            return [1.0 / len(_GAP_KEYS)] * len(_GAP_KEYS)
        return [counts[k] / total for k in _GAP_KEYS]

    # -- matchup side --------------------------------------------------------
    def _prior_team_games(self, team: str, week: int) -> list[Game]:
        games = [g for g in self.team_games.get(team, []) if g.week < week]
        return games[-TEAM_WINDOW:]

    def gap_scores(self, week: int, team: str, opp: str) -> list[float] | None:
        """Per-gap favorability for team's run offense vs opp's run defense, or None."""
        key = (week, team, opp)
        if key in self._gap_cache:
            return self._gap_cache[key]
        off_games = self._prior_team_games(team, week)
        def_games = self._prior_team_games(opp, week)
        if len(off_games) < MIN_TEAM_GAMES or len(def_games) < MIN_TEAM_GAMES:
            self._gap_cache[key] = None
            return None
        off_plays = [p for g in off_games for p in self.run_plays.get(g.id, ()) if p.posteam == team]
        def_plays = [p for g in def_games for p in self.run_plays.get(g.id, ()) if p.defteam == opp]
        off_gaps = _aggregate_run_gaps(off_plays, is_defense=False, with_leaders=False)
        def_gaps = _aggregate_run_gaps(def_plays, is_defense=True, with_leaders=False)
        # Like the receiving edge: a gap either side has no sample in scores 0.
        scores = [
            float(calculate_favorability(og["epa_avg"], og["success_rate"], dg["epa_avg"],
                                         dg["success_rate"], og["carries"],
                                         dg["carries"])["score"])
            if og["carries"] and dg["carries"] else 0.0
            for og, dg in zip(off_gaps, def_gaps)
        ]
        self._gap_cache[key] = scores
        return scores

    # -- ranking and examples ------------------------------------------------
    def ranked(self, team: str, week: int) -> list[str]:
        """Top-``TOP_N`` eligible RBs by carries for ``team`` before ``week``."""
        games = self._prior_team_games(team, week)[-RANK_GAMES:]
        carries: dict[str, int] = defaultdict(int)
        yards: dict[str, int] = defaultdict(int)
        for g in games:
            for pid in self.by_game.get(g.id, ()):
                row = self.stats[(g.id, pid)]
                if row.team != team or not self.is_rusher(pid, g.season):
                    continue
                carries[pid] += row.carries
                yards[pid] += row.yards
        order = sorted(carries, key=lambda pid: (-carries[pid], -yards[pid], pid))
        return order[:TOP_N]

    def examples_for(self, game: Game, team: str, row_game_id: str,
                     labelled: bool) -> list[RushExample]:
        """Examples for ``team``'s top 2 in ``game``.

        Each ranked player needs a row for ``team`` in ``row_game_id`` (the game
        itself when labelled, else the team's latest completed game).
        """
        out: list[RushExample] = []
        opp = game.away_team if game.home_team == team else game.home_team
        for slot, pid in enumerate(self.ranked(team, game.week), start=1):
            key = (row_game_id, pid)
            row = self.stats.get(key)
            if row is None or row.team != team or key in self.ambiguous:
                continue
            prev = self.earlier(pid, game.season, game.week)
            if len(prev) < MIN_PLAYER_GAMES:
                continue
            scores = self.gap_scores(game.week, team, opp)
            if scores is None:
                continue
            edge = sum(w * s for w, s in zip(self.gap_weights(pid, prev), scores))
            out.append(RushExample(
                player_id=pid, name=self.players[pid].name, team=team, opponent=opp,
                game_id=game.id, season=game.season, week=game.week, edge=edge,
                recent_yards=tuple(p.yards for p in prev),
                yards=row.yards if labelled else None,
                carries=row.carries if labelled else None, slot=slot))
        return out


def _sort(examples: list[RushExample]) -> list[RushExample]:
    return sorted(examples, key=lambda e: (e.week, e.game_id, e.team, e.slot))


def build_examples_rush(session: Session, season: int = SEASON) -> list[RushExample]:
    """One example per top-2 RB per team in each completed regular-season game."""
    idx = _RushIndex(session, season)
    out: list[RushExample] = []
    for g in idx.games.values():
        if g.status != "final":
            continue
        for team in (g.home_team, g.away_team):
            out.extend(idx.examples_for(g, team, g.id, labelled=True))
    return _sort(out)


def build_upcoming_rush(session: Session, season: int = SEASON) -> list[RushExample]:
    """Top-2 RBs of both teams in the earliest week with scheduled games."""
    next_week = _next_week(session, season)
    if next_week is None:
        return []
    idx = _RushIndex(session, season)
    out: list[RushExample] = []
    for g in idx.games.values():
        if g.week != next_week or g.status != "scheduled":
            continue
        for team in (g.home_team, g.away_team):
            prior = idx._prior_team_games(team, next_week)
            if not prior:
                continue
            out.extend(idx.examples_for(g, team, prior[-1].id, labelled=False))
    return _sort(out)


__all__ = ["MIN_PLAYER_GAMES", "RANK_GAMES", "SEASON", "TOP_N", "RushExample",
           "build_examples_rush", "build_upcoming_rush"]
