"""Per-gameweek player totals and team xG/xGC from the public event live feed.

Event live is one request per gameweek. It is enough to split team strength
home and away, because this season has no double gameweeks yet and each live
payload lines up with a single fixture. A double is left out of the venue
sample rather than guessed.
"""
from collections import defaultdict


def _stats(element):
    stats = element.get("stats") or {}
    return {
        "minutes": int(stats.get("minutes") or 0),
        "xg": float(stats.get("expected_goals") or 0),
        "xa": float(stats.get("expected_assists") or 0),
        "xgc": float(stats.get("expected_goals_conceded") or 0),
        "dc": float(stats.get("defensive_contribution") or 0),
        "saves": float(stats.get("saves") or 0),
        "yellows": float(stats.get("yellow_cards") or 0),
        "pen_saves": float(stats.get("penalties_saved") or 0),
        "bonus": float(stats.get("bonus") or 0),
        "points": int(stats.get("total_points") or 0),
    }


def _team_lookup(snapshots, players):
    """(player id, gameweek) -> club, preferring the snapshot taken that week."""
    known = {}
    for gw, snap in snapshots.items():
        for pid, row in (snap.get("players") or {}).items():
            try:
                known[(int(pid), int(gw))] = row.get("team")
            except (TypeError, ValueError):
                continue
    current = {}
    for player in players:
        current[int(player["id"])] = player.get("team")
    gws = sorted({gw for _, gw in known})

    def team_of(pid, gw):
        if (pid, gw) in known and known[(pid, gw)] is not None:
            return known[(pid, gw)]
        earlier = [g for g in gws if g <= gw and (pid, g) in known and known[(pid, g)] is not None]
        if earlier:
            return known[(pid, max(earlier))]
        later = [g for g in gws if g >= gw and (pid, g) in known and known[(pid, g)] is not None]
        if later:
            return known[(pid, min(later))]
        return current.get(pid)

    return team_of


def build_match_history(lives, fixtures, snapshots, players):
    """Collapse live payloads into player gameweeks and single-match team xG.

    `lives` maps gameweek number to an event-live payload. Fixtures need event,
    team_h, team_a and finished_provisional. Players need id, position and team.
    """
    positions = {int(p["id"]): p.get("position") for p in players}
    team_of = _team_lookup(snapshots, players)

    fixtures_by_team_gw = defaultdict(list)
    for fixture in fixtures:
        event = fixture.get("event")
        if event is None:
            continue
        if not fixture.get("finished_provisional"):
            continue
        fixtures_by_team_gw[(fixture["team_h"], event)].append(True)
        fixtures_by_team_gw[(fixture["team_a"], event)].append(False)

    gw_match_counts = defaultdict(dict)
    team_finished = defaultdict(set)
    for (team, event), sides in fixtures_by_team_gw.items():
        gw_match_counts[team][event] = len(sides)
        team_finished[team].add(event)

    player_gws = defaultdict(list)
    team_xg = defaultdict(float)
    gk_xgc = defaultdict(float)
    gk_minutes = defaultdict(int)
    max_xgc = defaultdict(float)

    for gw, payload in sorted(lives.items()):
        gw = int(gw)
        for element in payload.get("elements") or []:
            pid = int(element["id"])
            stats = _stats(element)
            team = team_of(pid, gw)
            if team is None:
                continue
            row = dict(stats)
            row["gw"] = gw
            player_gws[pid].append(row)
            team_xg[(team, gw)] += stats["xg"]
            if stats["xgc"] > max_xgc[(team, gw)]:
                max_xgc[(team, gw)] = stats["xgc"]
            if positions.get(pid) == 1 and stats["minutes"] > 0:
                gk_xgc[(team, gw)] += stats["xgc"]
                gk_minutes[(team, gw)] += stats["minutes"]

    team_matches = defaultdict(list)
    for (team, gw), xg in team_xg.items():
        sides = fixtures_by_team_gw.get((team, gw)) or []
        if len(sides) != 1:
            continue
        if gk_minutes[(team, gw)] > 0:
            xgc = gk_xgc[(team, gw)]
        else:
            xgc = max_xgc[(team, gw)]
        team_matches[team].append({
            "gw": gw,
            "was_home": sides[0],
            "xg": xg,
            "xgc": xgc,
        })

    return {
        "player_gws": dict(player_gws),
        "team_matches": dict(team_matches),
        "team_finished_gws": {team: sorted(gws) for team, gws in team_finished.items()},
        "gw_match_counts": {team: dict(gws) for team, gws in gw_match_counts.items()},
    }
