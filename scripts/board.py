"""Assemble data/board.json from a players payload and the xP model."""
from scripts.legacy_score import DEFAULT_HORIZON, DEFAULT_WEIGHTS, build_board as legacy_board
from scripts.xp import GOAL_POINTS, GK, score_players


def missing_gameweeks(have, current):
    if not current:
        return []
    return [gw for gw in range(1, int(current) + 1) if gw not in have]


def _round(value):
    return round(float(value), 4)


def last_finished_kickoff(fixtures):
    kickoffs = [
        f.get("kickoff_time") for f in fixtures
        if f.get("finished_provisional") and f.get("kickoff_time")
    ]
    if not kickoffs:
        return None
    return max(kickoffs)


def build_board_document(payload, fixtures, history, generated_at, missing, notes):
    players = payload.get("players") or []
    matches = payload.get("team_matches_played") or {}
    scored, venue_split = score_players(players, fixtures or payload.get("fixtures") or [], history, matches)

    legacy = {}
    for position, weights in DEFAULT_WEIGHTS.items():
        for row in legacy_board(payload, position, weights, DEFAULT_HORIZON):
            legacy[row["id"]] = row["score"]

    shorts = {t["id"]: t.get("short_name") for t in payload.get("teams") or []}
    by_position = {}
    for row in scored:
        by_position.setdefault(row["position"], []).append(row)
    for rows in by_position.values():
        rows.sort(key=lambda r: (-(r["xp"] or 0), -(r["xp_next"] or 0), r["id"]))
        for index, row in enumerate(rows, start=1):
            row["rank"] = index

    out_players = []
    for row in sorted(scored, key=lambda r: (r["position"], r.get("rank") or 0, r["id"])):
        out_players.append({
            "id": row["id"],
            "name": row["name"],
            "team": row["team"],
            "team_short": shorts.get(row["team"]),
            "position": row["position"],
            "price": row["price"],
            "xp": _round(row["xp"]),
            "xp_next": _round(row["xp_next"]),
            "expected_minutes": _round(row["expected_minutes"]),
            "minutes_by_basis": {basis: _round(value) for basis, value in row.get("minutes_by_basis", {}).items()},
            "rank": row["rank"],
            "status": row.get("status"),
            "score": _round(legacy.get(row["id"], 0)),
            "projections": {
                basis: {horizon: _round(value) for horizon, value in horizons.items()}
                for basis, horizons in row["projections"].items()
            },
        })

    return {
        "schema_version": 1,
        "generated_at": generated_at,
        "current_gameweek": payload.get("current_gameweek"),
        "events_finished": payload.get("events_finished"),
        "data_checked": payload.get("data_checked"),
        "last_finished_kickoff": last_finished_kickoff(fixtures or []),
        "headline": "fixture_adjusted_xp",
        "horizon": DEFAULT_HORIZON,
        "venue_split": bool(venue_split),
        "gk_goal_points": GOAL_POINTS[GK],
        "missing_snapshots": list(missing),
        "snapshot_notes": list(notes),
        "players": out_players,
    }
