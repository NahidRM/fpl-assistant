"""Fixture-adjusted expected points, summed over the next N gameweeks.

This is the headline ranking. A player's own shrunk xG/xA is scaled by how
leaky the opponent is at the venue they are playing, and clean-sheet / goals
conceded use the opponent's attacking xG at that venue. Home advantage comes
from the home/away split when per-match totals are available, and from a fixed
factor only when they are not.

Blanks contribute nothing. A double gameweek contributes both matches and still
counts as one gameweek of the horizon.
"""
import math

from scripts.stats import median, neg_binom_at_least, shrink

GK, DEF, MID, FWD = 1, 2, 3, 4

SHRINK_K = 400
CS_CALIBRATION = 0.93
GOAL_POINTS = {GK: 10, DEF: 6, MID: 5, FWD: 4}
CS_POINTS = {GK: 4, DEF: 4, MID: 1, FWD: 0}
DEFCON_THRESHOLD = {GK: None, DEF: 10, MID: 12, FWD: 12}
DEFCON_DISPERSION = {GK: float("inf"), DEF: 5.79, MID: 10.21, FWD: float("inf")}

HORIZONS = (1, 3, 5, 8)
DEFAULT_HORIZON = 5
RATE_BASES = ("season", "last4", "last2")
# Season xP keeps a 10% blend of recent xG/xA. The last-2 / last-4 views
# rescore from that window instead of nudging the season rate.
RECENT_BLEND = 0.10
MINUTES_WINDOW = {"season": 6, "last4": 4, "last2": 2}
TEAM_SHRINK_MATCHES = 4
# Used only when home/away match totals are unavailable.
FALLBACK_HOME_FACTOR = 1.10
AVAIL_DECAY = 0.55
SET_PIECE_CAP = 0.05
RATE_KEYS = ("xg90", "xa90", "xgc90", "dc90", "saves90", "yellows90", "pen_saves90", "bonus90")


def availability_path(player, n):
    """Chance of being available in each of the next n gameweeks.

    A flag scales the next gameweek and then eases back toward fit. It does not
    zero the whole horizon. Players who have left, and injuries with no return
    date, stay at 0. A suspension costs the next gameweek only.
    """
    status = player.get("status") or "a"
    news = (player.get("news") or "").lower()
    if status == "u" or "departed" in news or "left the club" in news or "joined " in news:
        return [0.0] * n
    chance = player.get("chance_of_playing")
    if chance is None:
        p0 = 1.0 if status == "a" else 0.0
    else:
        p0 = max(0.0, min(1.0, float(chance) / 100.0))
    if p0 <= 0 and ("unknown" in news or "rest of the season" in news):
        return [0.0] * n
    if status == "s" and p0 <= 0:
        return [0.0] + [1.0] * max(n - 1, 0)
    if p0 >= 1:
        return [1.0] * n
    return [1 - (1 - p0) * (AVAIL_DECAY ** i) for i in range(n)]


def _is_flagged(player):
    status = player.get("status") or "a"
    chance = player.get("chance_of_playing")
    if status != "a":
        return True
    return chance is not None and chance < 100


def minutes_when_available(gw_rows, window, flagged):
    """Weighted minutes and P(60+) from the last `window` team gameweeks.

    `gw_rows` is chronological, one entry per team gameweek the player could
    have played: minutes, and matches (1, or 2 in a double). Trailing zeros are
    dropped for a currently flagged player so the absence is handled by the
    availability ramp instead of permanently cutting their minutes.
    """
    rows = list(gw_rows)
    if flagged:
        while rows and rows[-1]["minutes"] <= 0:
            rows.pop()
    rows = rows[-window:]
    if not rows:
        return 0.0, 0.0
    weights = list(range(1, len(rows) + 1))
    weight_sum = float(sum(weights))
    mins = 0.0
    p60 = 0.0
    for row, weight in zip(rows, weights):
        matches = max(int(row.get("matches") or 1), 1)
        per_match = row["minutes"] / matches
        mins += weight * per_match
        if per_match >= 60:
            p60 += weight
    return mins / weight_sum, p60 / weight_sum


def match_xp(position, rates, exp_mins, p60, attack_scale, lam, player, season_xg90, season_minutes):
    """Expected points for one match. P(60+) gates appearance and clean sheets."""
    f = exp_mins / 90.0 if exp_mins else 0.0
    p60 = max(0.0, min(1.0, p60))
    xg = rates["xg90"] * attack_scale * f
    xa = rates["xa90"] * attack_scale * f
    points = 2 * p60
    points += xg * GOAL_POINTS[position] + xa * 3
    if lam < 0:
        lam = 0.0
    p_cs = math.exp(-lam * CS_CALIBRATION)
    points += p_cs * p60 * CS_POINTS[position]
    if position in (GK, DEF):
        points += -(lam * f) / 2
    if position == GK:
        points += rates["saves90"] * f / 3
        points += rates["pen_saves90"] * f * 5
    threshold = DEFCON_THRESHOLD[position]
    if threshold is not None:
        points += neg_binom_at_least(threshold, rates["dc90"] * f, DEFCON_DISPERSION[position]) * 2
    points += -(rates["yellows90"] * f)
    points += rates["bonus90"] * f
    points += _set_piece_bump(player, season_xg90, season_minutes, exp_mins, position, points)
    return points


def _set_piece_bump(player, season_xg90, season_minutes, exp_mins, position, base_points):
    """Small bump only for a new penalty taker whose xG does not yet contain pens.

    Established takers already have the penalties inside xG. The bump is capped
    at 5% of the rest of the match projection.
    """
    order = player.get("penalties_order")
    if order not in (1, 2):
        return 0.0
    minutes = season_minutes or 0
    if minutes >= 450 and season_xg90 >= 0.08:
        return 0.0
    fade = 1 - minutes / (minutes + SHRINK_K)
    extra_xg = (0.12 if order == 1 else 0.06) * fade * (exp_mins / 90.0)
    bump = extra_xg * GOAL_POINTS[position]
    cap = SET_PIECE_CAP * max(base_points, 0)
    if bump > cap:
        return cap
    return bump


class TeamModel:
    """Opponent scaling. `venue_split` false applies FALLBACK_HOME_FACTOR."""

    def __init__(self, attack, defence, league_attack, league_defence, venue_split, home_attack=None, away_attack=None):
        self.attack = attack
        self.defence = defence
        self.league_attack = league_attack or 1.35
        self.league_defence = league_defence or self.league_attack
        self.venue_split = venue_split
        self.home_attack = home_attack or {}
        self.away_attack = away_attack or {}
        self.home_defence = {}
        self.away_defence = {}

    def attack_scale(self, opponent, player_home):
        if self.venue_split:
            leak = self._venue_defence(opponent, was_home=not player_home)
            return leak / self.league_attack
        leak = self._overall(self.defence, opponent, self.league_defence)
        factor = FALLBACK_HOME_FACTOR if player_home else 1 / FALLBACK_HOME_FACTOR
        return (leak / self.league_defence) * factor

    def lambda_concede(self, own, opponent, player_home):
        if self.venue_split:
            own_xgc = self._venue_defence(own, was_home=player_home)
            opp_xg = self._venue_attack(opponent, was_home=not player_home)
            prior = self._league_for(not player_home)
            if prior <= 0:
                return own_xgc
            return own_xgc * opp_xg / prior
        own_xgc = self._overall(self.defence, own, self.league_defence)
        opp_xg = self._overall(self.attack, opponent, self.league_attack)
        lam = own_xgc * opp_xg / self.league_attack
        if player_home:
            return lam / FALLBACK_HOME_FACTOR
        return lam * FALLBACK_HOME_FACTOR

    def _overall(self, table, team, prior):
        total, n = table.get(team, (0.0, 0))
        return (total + TEAM_SHRINK_MATCHES * prior) / (n + TEAM_SHRINK_MATCHES)

    def _venue_attack(self, team, was_home):
        table = self.home_attack if was_home else self.away_attack
        prior = self._league_for(was_home)
        total, n = table.get(team, (0.0, 0))
        return (total + TEAM_SHRINK_MATCHES * prior) / (n + TEAM_SHRINK_MATCHES)

    def _venue_defence(self, team, was_home):
        table = self.home_defence if was_home else self.away_defence
        # Goals an average team concedes at this venue equal the other venue's attack.
        prior = self._league_for(not was_home)
        total, n = table.get(team, (0.0, 0))
        return (total + TEAM_SHRINK_MATCHES * prior) / (n + TEAM_SHRINK_MATCHES)

    def _league_for(self, was_home):
        return self.league_home_for if was_home else self.league_away_for


def model_from_matches(team_matches):
    """team_matches: {team: [{was_home, xg, xgc}, ...]} from single-match gameweeks."""
    home_for = {}
    away_for = {}
    home_against = {}
    away_against = {}

    def add(table, team, value):
        total, n = table.get(team, (0.0, 0))
        table[team] = (total + value, n + 1)

    n_home = 0
    n_away = 0
    sum_home = 0.0
    sum_away = 0.0
    for team, matches in team_matches.items():
        for match in matches:
            if match["was_home"]:
                add(home_for, team, match["xg"])
                add(home_against, team, match["xgc"])
                n_home += 1
                sum_home += match["xg"]
            else:
                add(away_for, team, match["xg"])
                add(away_against, team, match["xgc"])
                n_away += 1
                sum_away += match["xg"]
    if n_home == 0 or n_away == 0:
        return None
    league_home = sum_home / n_home
    league_away = sum_away / n_away
    model = TeamModel(
        attack={},
        defence={},
        league_attack=(league_home + league_away) / 2,
        league_defence=(league_home + league_away) / 2,
        venue_split=True,
        home_attack=home_for,
        away_attack=away_for,
    )
    model.home_defence = home_against
    model.away_defence = away_against
    model.league_home_for = league_home
    model.league_away_for = league_away
    return model


def model_from_players(players, matches_by_team):
    """Season aggregates, no venue split. Home advantage is the fallback factor."""
    attack = {}
    defence = {}
    xg_sum = 0.0
    xgc_weighted = 0.0
    minutes_sum = 0.0
    match_sum = 0
    by_team_xg = {}
    by_team_xgc_w = {}
    by_team_min = {}
    for player in players:
        team = player["team"]
        minutes = player.get("minutes") or 0
        by_team_xg[team] = by_team_xg.get(team, 0.0) + player.get("xg90", 0) * minutes / 90
        by_team_xgc_w[team] = by_team_xgc_w.get(team, 0.0) + player.get("xgc90", 0) * minutes
        by_team_min[team] = by_team_min.get(team, 0.0) + minutes
        xg_sum += player.get("xg90", 0) * minutes / 90
        xgc_weighted += player.get("xgc90", 0) * minutes
        minutes_sum += minutes
    for team in set(list(by_team_xg) + list(_team_keys(matches_by_team))):
        n = _matches(matches_by_team, team)
        attack[team] = (by_team_xg.get(team, 0.0), n)
        per90 = (by_team_xgc_w.get(team, 0.0) / by_team_min[team]) if by_team_min.get(team) else 0.0
        defence[team] = (per90 * n, n)
        match_sum += n
    league_attack = (xg_sum / match_sum) if match_sum else 1.35
    league_defence = (xgc_weighted / minutes_sum) if minutes_sum else league_attack
    return TeamModel(attack, defence, league_attack, league_defence, venue_split=False)


def _team_keys(matches_by_team):
    out = []
    for key in matches_by_team:
        try:
            out.append(int(key))
        except (TypeError, ValueError):
            continue
    return out


def _matches(matches_by_team, team):
    if team in matches_by_team:
        return int(matches_by_team[team])
    key = str(team)
    if key in matches_by_team:
        return int(matches_by_team[key])
    return 0


def upcoming_events(fixtures, horizon):
    events = sorted({
        f["event"] for f in fixtures
        if f.get("event") is not None and not f.get("finished_provisional")
    })
    return events[:horizon]


def fixtures_for(fixtures, team, event):
    found = []
    for fixture in fixtures:
        if fixture.get("event") != event or fixture.get("finished_provisional"):
            continue
        if fixture.get("team_h") == team:
            found.append({"was_home": True, "opponent": fixture["team_a"]})
        elif fixture.get("team_a") == team:
            found.append({"was_home": False, "opponent": fixture["team_h"]})
    return found


def _per90(rows, key):
    minutes = sum(row["minutes"] for row in rows)
    if minutes <= 0:
        return 0.0, 0
    total = sum(row[key] for row in rows)
    return total / (minutes / 90.0), minutes


def _rates_from_rows(rows):
    rates = {}
    minutes = 0
    for key, source in (
        ("xg90", "xg"), ("xa90", "xa"), ("xgc90", "xgc"), ("dc90", "dc"),
        ("saves90", "saves"), ("yellows90", "yellows"), ("pen_saves90", "pen_saves"),
        ("bonus90", "bonus"),
    ):
        value, minutes = _per90(rows, source)
        rates[key] = value
    return rates, minutes


def _fallback_rates(player):
    minutes = player.get("minutes") or 0
    def per90(total):
        return total / (minutes / 90.0) if minutes else 0.0
    return {
        "xg90": player.get("xg90") or 0.0,
        "xa90": player.get("xa90") or 0.0,
        "xgc90": player.get("xgc90") or 0.0,
        "dc90": player.get("dc90") or 0.0,
        "saves90": player.get("saves90") or 0.0,
        "yellows90": per90(player.get("yellow_cards") or 0),
        "pen_saves90": per90(player.get("penalties_saved") or 0),
        "bonus90": per90(player.get("bonus") or 0),
    }, minutes


def _qualified(players_rates, matches_by_team):
    values = [_matches(matches_by_team, p["team"]) for p in players_rates]
    max_matches = max(values) if values else 0
    threshold = max(90, 0.25 * max_matches * 90)
    qualified = [p for p in players_rates if p["minutes"] >= threshold]
    if len(qualified) >= 10:
        return qualified
    return sorted(players_rates, key=lambda p: p["minutes"], reverse=True)[:30]


def _shrink_rates(rates, minutes, medians):
    shrunk = {}
    for key in RATE_KEYS:
        prior = medians.get(key)
        if prior is None:
            shrunk[key] = rates.get(key, 0.0)
        else:
            shrunk[key] = shrink(rates.get(key, 0.0), minutes, prior, SHRINK_K)
    return shrunk


def _blend_recent_attack(season_rates, season_minutes, recent_rows):
    """Replace at most 10% of shrunk xG/xA with recent xG/xA."""
    out = dict(season_rates)
    recent_rates, recent_minutes = _rates_from_rows(recent_rows)
    if recent_minutes <= 0:
        return out
    for key in ("xg90", "xa90"):
        recent = shrink(recent_rates[key], recent_minutes, season_rates[key], SHRINK_K)
        out[key] = (1 - RECENT_BLEND) * season_rates[key] + RECENT_BLEND * recent
    return out


def project_player(player, rates, season_xg90, season_minutes, minute_rows, fixtures, model, events, avail, window):
    flagged = _is_flagged(player)
    mins_fit, p60_fit = minutes_when_available(minute_rows, window, flagged)
    total = 0.0
    per_event = []
    for index, event in enumerate(events):
        avail_i = avail[index] if index < len(avail) else avail[-1]
        exp_mins = mins_fit * avail_i
        p60 = p60_fit * avail_i
        event_points = 0.0
        for fixture in fixtures_for(fixtures, player["team"], event):
            scale = model.attack_scale(fixture["opponent"], fixture["was_home"])
            lam = model.lambda_concede(player["team"], fixture["opponent"], fixture["was_home"])
            event_points += match_xp(
                player["position"], rates, exp_mins, p60, scale, lam,
                player, season_xg90, season_minutes,
            )
        total += event_points
        per_event.append(total)
    next_minutes = mins_fit * (avail[0] if avail else 1)
    return per_event, next_minutes


def score_players(players, fixtures, history=None, matches_by_team=None):
    """Score every player. `history` is the output of scripts.history.build_match_history."""
    matches_by_team = matches_by_team or {}
    player_gws = (history or {}).get("player_gws") or {}
    team_gws = (history or {}).get("team_finished_gws") or {}
    gw_matches = (history or {}).get("gw_match_counts") or {}
    team_matches = (history or {}).get("team_matches") or {}

    model = model_from_matches(team_matches) if team_matches else None
    if model is None:
        model = model_from_players(players, matches_by_team)

    prepared = []
    for player in players:
        gws = player_gws.get(player["id"]) or []
        if gws:
            season_rates, season_minutes = _rates_from_rows(gws)
        else:
            season_rates, season_minutes = _fallback_rates(player)
        prepared.append({
            "player": player,
            "gws": gws,
            "season_rates": season_rates,
            "season_minutes": season_minutes,
            "minutes": season_minutes or player.get("minutes") or 0,
            "team": player["team"],
        })

    medians = {}
    for position in (GK, DEF, MID, FWD):
        pool = _qualified([p for p in prepared if p["player"]["position"] == position], matches_by_team)
        medians[position] = {
            key: median([p["season_rates"][key] for p in pool]) if pool else 0
            for key in RATE_KEYS
        }

    events = upcoming_events(fixtures, max(HORIZONS))
    results = []
    for item in prepared:
        player = item["player"]
        position = player["position"]
        season_shrunk = _shrink_rates(item["season_rates"], item["season_minutes"], medians[position])
        team_finished = team_gws.get(player["team"]) or sorted({row["gw"] for row in item["gws"]})
        avail = availability_path(player, max(len(events), 1))
        projections = {}
        minutes_by_basis = {}
        expected_minutes = 0.0
        minute_rows = _minute_rows(item["gws"], team_finished, gw_matches, player["team"])
        if not minute_rows and item["minutes"]:
            played = max(_matches(matches_by_team, player["team"]), 1)
            per_match = item["minutes"] / played
            minute_rows = [
                {"minutes": per_match, "matches": 1}
                for _ in range(min(played, MINUTES_WINDOW["season"]))
            ]
        for basis in RATE_BASES:
            window = MINUTES_WINDOW[basis]
            if basis == "season":
                recent_cut = team_finished[-MINUTES_WINDOW["season"]:]
                recent_rows = [row for row in item["gws"] if row["gw"] in set(recent_cut)]
                rates = _blend_recent_attack(season_shrunk, item["season_minutes"], recent_rows)
            else:
                cut = team_finished[-window:]
                rows = [row for row in item["gws"] if row["gw"] in set(cut)]
                if rows and sum(row["minutes"] for row in rows) > 0:
                    window_rates, window_minutes = _rates_from_rows(rows)
                    rates = _shrink_rates(window_rates, window_minutes, medians[position])
                else:
                    rates = season_shrunk
            cumulative, next_minutes = project_player(
                player, rates, item["season_rates"]["xg90"], item["season_minutes"],
                minute_rows, fixtures, model, events, avail, window,
            )
            projections[basis] = {
                str(h): (cumulative[h - 1] if h <= len(cumulative) else (cumulative[-1] if cumulative else 0.0))
                for h in HORIZONS
            }
            minutes_by_basis[basis] = next_minutes
            if basis == "season":
                expected_minutes = next_minutes
        season_5 = projections["season"].get(str(DEFAULT_HORIZON), 0.0)
        season_1 = projections["season"].get("1", 0.0)
        results.append({
            "id": player["id"],
            "name": player.get("name"),
            "team": player["team"],
            "position": position,
            "price": player.get("price"),
            "xp": season_5,
            "xp_next": season_1,
            "expected_minutes": expected_minutes,
            "minutes_by_basis": minutes_by_basis,
            "projections": projections,
            "status": player.get("status"),
        })
    return results, model.venue_split


def _minute_rows(gws, team_finished, gw_matches, team):
    by_gw = {row["gw"]: row for row in gws}
    rows = []
    for gw in team_finished:
        row = by_gw.get(gw)
        matches = gw_matches.get(team, {}).get(gw, 1)
        rows.append({
            "gw": gw,
            "minutes": 0 if row is None else row["minutes"],
            "matches": matches,
        })
    return rows
