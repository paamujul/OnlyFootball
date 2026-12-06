"""Settle parlay legs: the realized stat for (game, player, market).

Read-only. A leg is only 'final' once the game is final; a final game with no stat
row for the player (inactive, or never ingested) gives value None, which the
frontend treats as a void leg.
"""
from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Game, PlayerGameStat

MARKET_COLUMNS = {
    "rec_yds": PlayerGameStat.rec_yds,
    "receptions": PlayerGameStat.receptions,
    "rush_yds": PlayerGameStat.rush_yds,
    "rush_att": PlayerGameStat.rush_att,
}


def leg_results(db: Session, legs: Sequence[dict]) -> list[dict]:
    """``legs``: dicts with game_id, player_id, market. Returns one result per leg, same order."""
    game_ids = {leg["game_id"] for leg in legs}
    status = dict(db.execute(select(Game.id, Game.status).where(Game.id.in_(game_ids))).all()) if game_ids else {}
    final_games = {g for g, s in status.items() if s == "final"}

    stats: dict[tuple[str, str], PlayerGameStat] = {}
    if final_games:
        for row in db.scalars(select(PlayerGameStat).where(PlayerGameStat.game_id.in_(final_games))):
            stats[(row.game_id, row.player_id)] = row
        # Legs carry the canonical gsis id the datasets fold ESPN rows onto, but a
        # live-ingested game may still hold the stats under 'espn:XXXX'. Resolve those
        # with the same name-safe mapping the datasets use; a gsis row always wins.
        espn_ids = {pid for (_, pid) in stats if pid.startswith("espn:")}
        if espn_ids:
            from app.analytics.receiving_floor import _safe_espn_to_gsis
            canon = _safe_espn_to_gsis(db, espn_ids)
            for (gid, pid), row in list(stats.items()):
                gsis = canon.get(pid)
                if gsis and (gid, gsis) not in stats:
                    stats[(gid, gsis)] = row

    out = []
    for leg in legs:
        gid, pid, market = leg["game_id"], leg["player_id"], leg["market"]
        base = {"game_id": gid, "player_id": pid, "market": market}
        if gid not in final_games:
            out.append({**base, "status": "pending", "value": None})
            continue
        row = stats.get((gid, pid))
        value = None if row is None else int(getattr(row, MARKET_COLUMNS[market].key) or 0)
        out.append({**base, "status": "final", "value": value})
    return out
