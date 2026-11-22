"""Receiving-yards floor: leakage-free dataset.

Every example describes one receiver in one regular-season game using only
what was known before that game: his snap share and yards in earlier games,
and the pass-zone matchup edge from each side's earlier games.

Data is loaded with a handful of bulk queries and indexed in memory; nothing
here queries per example.
"""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only

from app.analytics.heatmap import PASS_ZONES, _aggregate_pass_zones, calculate_favorability
from app.analytics.usage import _espn_to_gsis, _norm_name
from app.db.models import Game, Play, Player, PlayerGameStat, SnapCount

RECEIVER_POSITIONS = ("WR", "TE")
QUALIFY_GAMES = 4          # prior played games needed, and the snap-share window
QUALIFY_PCT = 0.85         # mean offense_pct over those games
FORM_GAMES = 5             # recent_yards length
SHARE_GAMES = 8            # target-share window for zone weights
TEAM_WINDOW = 4            # team games feeding the matchup edge
MIN_TEAM_GAMES = 3         # both sides need this many prior games this season

_ZONE_KEYS = [(loc, depth) for loc, depth, _ in PASS_ZONES]


@dataclass(frozen=True)
class Example:
    player_id: str
    name: str
    team: str
    opponent: str
    game_id: str
    season: int
    week: int
    edge: float
    recent_yards: tuple[int, ...]
    yards: int | None
    catches: int | None
    slot: int | None = None


@dataclass(frozen=True)
class _Played:
    order: tuple[int, int]   # (season, week)
    game_id: str
    pct: float
    yards: int


@dataclass(frozen=True)
class _StatRow:
    game_id: str
    player_id: str
    team: str
    yards: int
    catches: int


class _Index:
    """In-memory view of games, receivers and pass plays for a season range."""

    def __init__(self, session: Session, first_season: int, last_season: int):
        self.games: dict[str, Game] = {
            g.id: g for g in session.scalars(
                select(Game).where(Game.season >= first_season, Game.season <= last_season,
                                   Game.phase == "reg"))
        }
        final = {gid for gid, g in self.games.items() if g.status == "final"}

        # Completed games per (season, team), sorted by week.
        self.team_games: dict[tuple[int, str], list[Game]] = defaultdict(list)
        for gid in final:
            g = self.games[gid]
            self.team_games[(g.season, g.home_team)].append(g)
            self.team_games[(g.season, g.away_team)].append(g)
        for lst in self.team_games.values():
            lst.sort(key=lambda g: g.week)

        self.players: dict[str, Player] = {}
        self.stats: dict[tuple[str, str], _StatRow] = {}
        self.targets: dict[tuple[str, str], int] = {}
        # (game_id, team, normalized name) -> player ids with a stat row there
        by_name: dict[tuple[str, str, str], set[str]] = defaultdict(set)
        # (season, team, normalized name) -> player ids with any stat row there
        by_season_name: dict[tuple[int, str, str], set[str]] = defaultdict(set)
        rows = session.execute(
            select(PlayerGameStat.game_id, PlayerGameStat.player_id, PlayerGameStat.team,
                   PlayerGameStat.rec_yds, PlayerGameStat.receptions,
                   PlayerGameStat.targets, Player)
            .join(Player, Player.id == PlayerGameStat.player_id)
            .join(Game, Game.id == PlayerGameStat.game_id)
            .where(Game.season >= first_season, Game.season <= last_season,
                   Game.phase == "reg", Game.status == "final")
        ).all()

        # Pass plays, only the columns _aggregate_pass_zones reads.
        self.plays_by_game: dict[str, list[Play]] = defaultdict(list)
        plays = session.scalars(
            select(Play)
            .options(load_only(Play.game_id, Play.play_id, Play.posteam, Play.defteam,
                               Play.play_type, Play.pass_location, Play.pass_depth,
                               Play.receiver_id, Play.complete_pass, Play.yards_gained,
                               Play.touchdown, Play.interception, Play.epa, Play.success,
                               raiseload=True))
            .join(Game, Game.id == Play.game_id)
            .where(Game.season >= first_season, Game.season <= last_season,
                   Game.phase == "reg", Game.status == "final", Play.play_type == "pass")
        )
        for p in plays:
            self.plays_by_game[p.game_id].append(p)

        # ESPN-ingested players (espn:XXXX) are the same people as their gsis rows:
        # fold them onto the gsis id. Ids that do not resolve stay as they are.
        espn_ids = {row[1] for row in rows if row[1].startswith("espn:")}
        espn_ids.update(p.receiver_id for plist in self.plays_by_game.values() for p in plist
                        if p.receiver_id and p.receiver_id.startswith("espn:"))
        self.canon: dict[str, str] = _safe_espn_to_gsis(session, espn_ids)
        player_rows: dict[str, Player] = {row[6].id: row[6] for row in rows}
        missing = set(self.canon.values()) - set(player_rows)
        if missing:
            player_rows.update(
                (pl.id, pl) for pl in session.scalars(select(Player).where(Player.id.in_(missing))))

        from_alias: set[tuple[str, str]] = set()
        for game_id, raw_pid, team, yds, rec, tgt, _ in rows:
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
            key = _norm_name(player.name)
            self.players[pid] = player
            self.stats[skey] = _StatRow(game_id, pid, team, int(yds or 0), int(rec or 0))
            self.targets[skey] = int(tgt or 0)
            by_name[(game_id, team, key)].add(pid)
            by_season_name[(self.games[game_id].season, team, key)].add(pid)

        # A name shared by two players on one team in one game cannot be joined.
        self.ambiguous: set[tuple[str, str]] = {
            (gid, pid) for (gid, _, _), pids in by_name.items() if len(pids) > 1 for pid in pids
        }

        snaps = session.execute(
            select(SnapCount.game_id, SnapCount.player_name, SnapCount.team,
                   SnapCount.position, SnapCount.offense_pct)
            .join(Game, Game.id == SnapCount.game_id)
            .where(Game.season >= first_season, Game.season <= last_season,
                   Game.phase == "reg", Game.status == "final", SnapCount.offense_snaps > 0)
        ).all()
        # Two snap rows that normalize to one name on one team cannot be told apart.
        snap_keys = Counter((gid, team, _norm_name(name)) for gid, name, team, _, _ in snaps)

        played_by_key: dict[tuple[str, str], _Played] = {}
        dup_played: set[tuple[str, str]] = set()
        self.synthesized = 0
        for game_id, name, team, position, pct in snaps:
            key = (game_id, team, _norm_name(name))
            if snap_keys[key] > 1:
                self.ambiguous.update((game_id, pid) for pid in by_name.get(key, ()))
                continue
            g = self.games[game_id]
            pids = by_name.get(key)
            if pids:
                if len(pids) != 1:
                    continue
                (pid,) = pids
            else:
                # Played but no stat row: a zero-stat game for a known receiver.
                if position not in RECEIVER_POSITIONS:
                    continue
                season_pids = by_season_name.get((g.season, team, key[2]))
                if not season_pids or len(season_pids) != 1:
                    continue
                (pid,) = season_pids
                if (game_id, pid) in self.stats:
                    continue
                self.stats[(game_id, pid)] = _StatRow(game_id, pid, team, 0, 0)
                self.targets[(game_id, pid)] = 0
                self.synthesized += 1
            pkey = (pid, game_id)
            if pkey in played_by_key:
                dup_played.add(pkey)
                continue
            played_by_key[pkey] = _Played((g.season, g.week), game_id, float(pct or 0.0),
                                          self.stats[(game_id, pid)].yards)
        for pkey in dup_played:
            del played_by_key[pkey]
            self.ambiguous.add((pkey[1], pkey[0]))

        played: dict[str, list[_Played]] = defaultdict(list)
        # (game_id, team) pairs with at least one played entry: games whose rows are loaded.
        self.covered: set[tuple[str, str]] = set()
        for (pid, game_id), entry in played_by_key.items():
            played[pid].append(entry)
            self.covered.add((game_id, self.stats[(game_id, pid)].team))
        for lst in played.values():
            lst.sort(key=lambda p: p.order)
        self.played = dict(played)
        self._played_orders = {pid: [p.order for p in lst] for pid, lst in self.played.items()}

        # (game_id, canonical receiver id) -> located targets per zone; each play once.
        self.zone_targets: dict[tuple[str, str], Counter] = defaultdict(Counter)
        for gid, plist in self.plays_by_game.items():
            for p in plist:
                if p.receiver_id and (p.pass_location, p.pass_depth) in _ZONE_KEYS_SET:
                    rid = self.canon.get(p.receiver_id, p.receiver_id)
                    self.zone_targets[(gid, rid)][(p.pass_location, p.pass_depth)] += 1

        self._zone_cache: dict[tuple[int, int, str, str], list[float] | None] = {}

    # -- receiver side -------------------------------------------------------
    def previous_played(self, pid: str, season: int, week: int) -> list[_Played]:
        """Games he played strictly before (season, week), this season or last."""
        lst = self.played.get(pid)
        if not lst:
            return []
        orders = self._played_orders[pid]
        end = bisect_left(orders, (season, week))
        start = bisect_left(orders, (season - 1, -1))
        return lst[start:end]

    def qualifies(self, prev: list[_Played]) -> bool:
        if len(prev) < QUALIFY_GAMES:
            return False
        window = prev[-QUALIFY_GAMES:]
        return sum(p.pct for p in window) / len(window) >= QUALIFY_PCT

    def zone_weights(self, pid: str, prev: list[_Played]) -> list[float]:
        counts: Counter = Counter()
        for p in prev[-SHARE_GAMES:]:
            counts.update(self.zone_targets.get((p.game_id, pid), {}))
        total = sum(counts.values())
        if total == 0:
            return [1.0 / len(_ZONE_KEYS)] * len(_ZONE_KEYS)
        return [counts[z] / total for z in _ZONE_KEYS]

    # -- matchup side --------------------------------------------------------
    def _prior_team_games(self, season: int, team: str, week: int) -> list[Game]:
        games = [g for g in self.team_games.get((season, team), []) if g.week < week]
        return games[-TEAM_WINDOW:]

    def zone_scores(self, season: int, week: int, team: str, opp: str) -> list[float] | None:
        """Per-zone favorability for team's offense vs opp's defense, or None if withheld."""
        key = (season, week, team, opp)
        if key in self._zone_cache:
            return self._zone_cache[key]
        off_games = self._prior_team_games(season, team, week)
        def_games = self._prior_team_games(season, opp, week)
        if len(off_games) < MIN_TEAM_GAMES or len(def_games) < MIN_TEAM_GAMES:
            self._zone_cache[key] = None
            return None
        off_plays = [p for g in off_games for p in self.plays_by_game.get(g.id, ())
                     if p.posteam == team]
        def_plays = [p for g in def_games for p in self.plays_by_game.get(g.id, ())
                     if p.defteam == opp]
        off_zones = _aggregate_pass_zones(off_plays, is_defense=False, player_names={})
        def_zones = _aggregate_pass_zones(def_plays, is_defense=True, player_names={})
        # Stricter than the Heat map: a zone either side has no sample in scores 0.
        scores = [
            float(calculate_favorability(oz["epa_avg"], oz["success_rate"], dz["epa_avg"],
                                         dz["success_rate"], oz["attempts"],
                                         dz["attempts"])["score"])
            if oz["attempts"] and dz["attempts"] else 0.0
            for oz, dz in zip(off_zones, def_zones)
        ]
        self._zone_cache[key] = scores
        return scores

    def example(self, pid: str, game: Game, team: str, yards: int | None,
                catches: int | None) -> Example | None:
        prev = self.previous_played(pid, game.season, game.week)
        if not self.qualifies(prev):
            return None
        return self.example_from(pid, game, team, yards, catches, prev)

    def example_from(self, pid: str, game: Game, team: str, yards: int | None,
                     catches: int | None, prev: list[_Played],
                     slot: int | None = None) -> Example | None:
        opp = game.away_team if game.home_team == team else game.home_team
        scores = self.zone_scores(game.season, game.week, team, opp)
        if scores is None:
            return None
        weights = self.zone_weights(pid, prev)
        edge = sum(w * s for w, s in zip(weights, scores))
        return Example(
            player_id=pid, name=self.players[pid].name, team=team, opponent=opp,
            game_id=game.id, season=game.season, week=game.week, edge=edge,
            recent_yards=tuple(p.yards for p in prev[-FORM_GAMES:]),
            yards=yards, catches=catches, slot=slot,
        )

    def is_receiver(self, pid: str, season: int) -> bool:
        player = self.players.get(pid)
        return (player is not None and player.position in RECEIVER_POSITIONS
                and player.rookie_year != season)


_ZONE_KEYS_SET = frozenset(_ZONE_KEYS)


def _safe_espn_to_gsis(session: Session, espn_ids: set[str]) -> dict[str, str]:
    """``usage._espn_to_gsis`` minus the mappings that could merge two people.

    Dropped: a gsis id claimed by more than one espn id, and a gsis id whose
    normalized name is shared by another gsis player on the same team. Dropped
    espn ids stay unresolved.
    """
    if not espn_ids:
        return {}
    mapping = _espn_to_gsis(session, espn_ids)
    if not mapping:
        return {}
    claims = Counter(mapping.values())
    mapping = {e: g for e, g in mapping.items() if claims[g] == 1}
    targets = {
        pl.id: pl for pl in session.scalars(select(Player).where(Player.id.in_(set(mapping.values()))))
    }
    teams = {pl.team for pl in targets.values() if pl.team}
    names_on_team: Counter = Counter()
    if teams:
        for pid, name, team in session.execute(
            select(Player.id, Player.name, Player.team)
            .where(Player.team.in_(teams), ~Player.id.startswith("espn:"))
        ):
            names_on_team[(team, _norm_name(name))] += 1
    safe = {}
    for espn_id, gsis_id in mapping.items():
        pl = targets.get(gsis_id)
        if pl is not None and pl.team and names_on_team[(pl.team, _norm_name(pl.name))] > 1:
            continue
        safe[espn_id] = gsis_id
    return safe


def build_examples(session: Session, seasons: Sequence[int]) -> list[Example]:
    """One example per qualifying receiver in each completed regular-season game."""
    seasons = sorted(set(seasons))
    if not seasons:
        return []
    idx = _Index(session, seasons[0] - 1, seasons[-1])
    wanted = set(seasons)
    out: list[Example] = []
    for (game_id, pid), row in idx.stats.items():
        game = idx.games[game_id]
        if game.season not in wanted or (game_id, pid) in idx.ambiguous:
            continue
        if not idx.is_receiver(pid, game.season):
            continue
        ex = idx.example(pid, game, row.team, row.yards, row.catches)
        if ex is not None:
            out.append(ex)
    out.sort(key=lambda e: (e.season, e.week, e.game_id, e.player_id))
    return out


def _next_week(session: Session, season: int) -> int | None:
    """Earliest scheduled regular-season week at or after the latest final week."""
    latest_final = session.scalar(
        select(func.max(Game.week)).where(Game.season == season, Game.phase == "reg",
                                          Game.status == "final"))
    cond = [Game.season == season, Game.phase == "reg", Game.status == "scheduled"]
    if latest_final is not None:
        # A game stuck as scheduled in a week before the latest final week (postponed) must
        # not pin the tab; the latest final week itself stays eligible (Thursday games).
        cond.append(Game.week >= latest_final)
    return session.scalar(select(Game.week).where(*cond).order_by(Game.week).limit(1))


def build_upcoming(session: Session, season: int) -> list[Example]:
    """Qualifying receivers in the earliest week that still has scheduled games."""
    next_week = _next_week(session, season)
    if next_week is None:
        return []
    idx = _Index(session, season - 1, season)
    scheduled = {}
    for g in idx.games.values():
        if g.season == season and g.week == next_week and g.status == "scheduled":
            scheduled[g.home_team] = g
            scheduled[g.away_team] = g

    out: list[Example] = []
    for pid, games in idx.played.items():
        if not idx.is_receiver(pid, season):
            continue
        latest = games[-1]
        if latest.order >= (season, next_week):
            continue
        team = idx.stats[(latest.game_id, pid)].team
        # He must have played in his team's latest completed game that has rows loaded.
        covered = [g for g in idx.team_games.get((season, team), ())
                   if (g.id, team) in idx.covered]
        if not covered or covered[-1].id != latest.game_id:
            continue
        game = scheduled.get(team)
        if game is None:
            continue
        ex = idx.example(pid, game, team, None, None)
        if ex is not None:
            out.append(ex)
    out.sort(key=lambda e: (e.game_id, e.team, e.name))
    return out


__all__ = ["Example", "build_examples", "build_upcoming"]
