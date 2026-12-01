"""Percentile-blend Score from src/board.js, src/model.js and src/score.js.

Kept as a secondary column. The headline ranking is fixture-adjusted xP in
scripts/xp.py. Constants here must stay in step with src/config.js — the parity
test scores a shared fixture with node and with this module.
"""
import math

from scripts.stats import median, neg_binom_at_least, percentile_ranks, shrink

GK, DEF, MID, FWD = 1, 2, 3, 4

SHRINK_K = 400
SHRINK_K_MATCHES = 1
STARTER_MINUTES = 85
CS_CALIBRATION = 0.93

# FPL awards 10 for a goalkeeper goal, not 6. config.js matches this.
GOAL_POINTS = {GK: 10, DEF: 6, MID: 5, FWD: 4}
CS_POINTS = {GK: 4, DEF: 4, MID: 1, FWD: 0}
DEFCON_THRESHOLD = {GK: None, DEF: 10, MID: 12, FWD: 12}
DEFCON_DISPERSION = {GK: float("inf"), DEF: 5.79, MID: 10.21, FWD: float("inf")}

COMPONENTS = ["attack", "defence", "minutes", "fixture", "form", "setPieces"]
SET_PIECE_WEIGHTS = (
    ("penalties_order", 1.0),
    ("direct_freekicks_order", 0.5),
    ("corners_order", 0.3),
)
DEFAULT_HORIZON = 5
DEFAULT_WEIGHTS = {
    GK:  {"attack": 0,  "defence": 45, "minutes": 20, "fixture": 10, "form": 25, "setPieces": 0},
    DEF: {"attack": 10, "defence": 30, "minutes": 20, "fixture": 10, "form": 15, "setPieces": 15},
    MID: {"attack": 35, "defence": 5,  "minutes": 20, "fixture": 15, "form": 15, "setPieces": 10},
    FWD: {"attack": 40, "defence": 0,  "minutes": 20, "fixture": 15, "form": 15, "setPieces": 10},
}
RATE_KEYS = ["xg90", "xa90", "xgc90", "dc90", "saves90"]


def fixture_factor(fixtures, team_id, horizon_gameweeks):
    upcoming = [
        f for f in fixtures
        if not f.get("finished_provisional") and f.get("event") is not None
        and (f.get("team_h") == team_id or f.get("team_a") == team_id)
    ]
    upcoming.sort(key=lambda f: f["event"])
    gameweeks = set()
    total = 0.0
    for fixture in upcoming:
        if len(gameweeks) >= horizon_gameweeks and fixture["event"] not in gameweeks:
            break
        gameweeks.add(fixture["event"])
        difficulty = fixture["team_h_difficulty"] if fixture["team_h"] == team_id else fixture["team_a_difficulty"]
        total += (6 - difficulty) / 3
    return total


def qualified_pool(players, team_available_minutes, min_pool=10, fallback_size=30):
    threshold = max(90, 0.25 * team_available_minutes)
    qualified = [p for p in players if p["minutes"] >= threshold]
    if len(qualified) >= min_pool:
        return qualified
    return sorted(players, key=lambda p: p["minutes"], reverse=True)[:fallback_size]


def weighted_score(components, weights):
    keys = list(weights.keys())
    total = sum(weights[key] for key in keys)
    if total <= 0:
        return sum(components.get(key, 0) for key in keys) / len(keys)
    return sum(weights[key] * components.get(key, 0) for key in keys) / total


def _availability(player):
    chance = player.get("chance_of_playing")
    if chance is not None:
        return chance / 100
    return 1 if player.get("status") == "a" else 0


def _expected_minutes(player, team_matches, median_minutes):
    matches = max(team_matches, 0)
    per_match = player["minutes"] / matches if matches > 0 else 0
    shrunk = (matches * per_match + SHRINK_K_MATCHES * median_minutes) / (matches + SHRINK_K_MATCHES)
    return shrunk * _availability(player)


def _set_piece_score(player):
    best = 0
    for field, weight in SET_PIECE_WEIGHTS:
        order = player.get(field)
        if order == 1:
            best = max(best, weight)
        elif order == 2:
            best = max(best, weight / 2)
    return best


def _shrunk_rates(player, medians, k):
    out = {}
    for key in RATE_KEYS:
        prior = medians.get(key)
        if prior is None or prior != prior or prior in (float("inf"), float("-inf")):
            raise ValueError('shrunkRates: missing median for "%s"' % key)
        out[key] = shrink(player[key], player["minutes"], prior, k)
    return out


def _attack(rates, position):
    return rates["xg90"] * GOAL_POINTS[position] + rates["xa90"] * 3


def _defence(rates, position):
    keeper_or_def = position in (GK, DEF)
    clean_sheet = math.exp(-rates["xgc90"] * CS_CALIBRATION) * CS_POINTS[position]
    conceded = -(rates["xgc90"] / 2) if keeper_or_def else 0
    saves = rates["saves90"] / 3 if position == GK else 0
    threshold = DEFCON_THRESHOLD[position]
    if threshold is None:
        defcon = 0
    else:
        defcon = neg_binom_at_least(threshold, rates["dc90"], DEFCON_DISPERSION[position]) * 2
    return clean_sheet + conceded + saves + defcon


def _expected_points(quality, exp_minutes, bonus_per_match):
    p60 = min(1, exp_minutes / STARTER_MINUTES)
    minutes_factor = exp_minutes / 90
    return 2 * p60 + quality * minutes_factor + bonus_per_match


def build_board(payload, position, weights, horizon, k=SHRINK_K):
    players = [p for p in payload["players"] if p["position"] == position]
    if not players:
        return []

    matches_by_team = payload.get("team_matches_played") or {}
    match_values = [float(v) for v in matches_by_team.values()]
    max_matches = max([0.0, *match_values])
    pool = qualified_pool(players, max_matches * 90)

    def team_matches_of(player):
        raw = matches_by_team.get(str(player["team"]))
        if raw is None:
            raw = matches_by_team.get(player["team"])
        return float(raw or 0)

    medians = {key: median([p[key] for p in pool]) for key in RATE_KEYS}
    medians["minutes"] = median([
        p["minutes"] / max(team_matches_of(p) if team_matches_of(p) else 1, 1)
        for p in pool
    ])

    rows = []
    for player in players:
        team_matches = team_matches_of(player)
        rates = _shrunk_rates(player, medians, k)
        exp_minutes = _expected_minutes(player, team_matches, medians["minutes"])
        components = {
            "attack": _attack(rates, player["position"]),
            "defence": _defence(rates, player["position"]),
            "minutes": exp_minutes,
            "fixture": fixture_factor(payload.get("fixtures") or [], player["team"], horizon),
            "form": player["form"],
            "setPieces": _set_piece_score(player),
        }
        quality = _attack(rates, position) + _defence(rates, position)
        bonus_per_match = player["bonus"] / team_matches if team_matches > 0 else 0
        rows.append({
            "id": player["id"],
            "components": components,
            "expectedMinutes": exp_minutes,
            "xp": _expected_points(quality, exp_minutes, bonus_per_match),
        })

    pool_ids = {p["id"] for p in pool}
    pool_rows = [r for r in rows if r["id"] in pool_ids]
    component_values = {key: [r["components"][key] for r in pool_rows] for key in COMPONENTS}
    ranked = {key: percentile_ranks(component_values[key]) for key in COMPONENTS}
    by_id = {}
    for i, row in enumerate(pool_rows):
        by_id[row["id"]] = {key: ranked[key][i] for key in COMPONENTS}

    fallback = {key: 0 for key in COMPONENTS}
    for row in rows:
        row["percentiles"] = by_id.get(row["id"], fallback)
        row["score"] = weighted_score(row["percentiles"], weights)

    rows.sort(key=lambda r: r["score"], reverse=True)
    return rows
