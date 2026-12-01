import math

from scripts.xp import (
    RATE_KEYS, _set_piece_bump, availability_path, match_xp, minutes_when_available,
    model_from_matches, score_players,
)


def _rates(**overrides):
    rates = {key: 0.0 for key in RATE_KEYS}
    rates.update(overrides)
    return rates


def _player(pid, team, position, **overrides):
    player = {
        "id": pid, "name": "P%d" % pid, "team": team, "position": position,
        "price": 5.0, "status": "a", "chance_of_playing": None, "news": "",
        "minutes": 900, "bonus": 0, "xg90": 0.0, "xa90": 0.0, "xgc90": 1.0,
        "dc90": 0.0, "saves90": 0.0, "yellow_cards": 0, "penalties_saved": 0,
        "penalties_order": None, "form": 0.0,
    }
    player.update(overrides)
    return player


def test_a_goalkeeper_goal_is_worth_ten_points():
    points = match_xp(
        1, _rates(xg90=1), exp_mins=90, p60=0, attack_scale=1, lam=0,
        player={"penalties_order": None}, season_xg90=1, season_minutes=900,
    )
    assert points == 10


def test_appearance_and_clean_sheet_need_a_sixty_minute_appearance():
    quiet = _rates()
    player = {"penalties_order": None}
    benched = match_xp(2, quiet, 90, 0, 1, 0, player, 0, 900)
    played = match_xp(2, quiet, 90, 1, 1, 0, player, 0, 900)
    assert benched == 0
    # 2 appearance + 4 clean sheet. DefCon mean is 0, so it adds nothing.
    assert played == 6


def test_yellow_cards_cost_a_point_and_bonus_scales_with_minutes():
    card = match_xp(3, _rates(yellows90=1), 90, 0, 1, 0, {"penalties_order": None}, 0, 900)
    assert card == -1
    full = match_xp(4, _rates(bonus90=2), 90, 0, 1, 0, {"penalties_order": None}, 0, 900)
    half = match_xp(4, _rates(bonus90=2), 45, 0, 1, 0, {"penalties_order": None}, 0, 900)
    assert full == 2
    assert half == 1


def test_new_penalty_takers_get_a_bump_capped_at_five_percent():
    capped = _set_piece_bump({"penalties_order": 1}, 0.0, 0, 90, 4, 2)
    assert capped == 0.05 * 2
    established = _set_piece_bump({"penalties_order": 1}, 0.4, 900, 90, 4, 10)
    assert established == 0


def test_a_flag_ramps_availability_instead_of_zeroing_the_horizon():
    path = availability_path({"status": "d", "chance_of_playing": 50, "news": "Knock - 50% chance of playing"}, 5)
    assert path[0] == 0.5
    assert all(path[i] < path[i + 1] <= 1 for i in range(4))
    unknown = availability_path({"status": "i", "chance_of_playing": 0, "news": "Hamstring - unknown return"}, 5)
    assert unknown == [0, 0, 0, 0, 0]
    gone = availability_path({"status": "u", "chance_of_playing": 0, "news": "Has left the club"}, 5)
    assert gone == [0, 0, 0, 0, 0]


def test_flagged_absence_does_not_define_minutes_once_they_are_back():
    rows = [{"minutes": 90, "matches": 1}] * 3 + [{"minutes": 0, "matches": 1}] * 3
    fit, p60 = minutes_when_available(rows, 6, flagged=True)
    rotated, _ = minutes_when_available(rows, 6, flagged=False)
    assert fit == 90
    assert p60 == 1
    assert rotated < 60


def test_blank_scores_nothing_and_a_double_scores_both_matches():
    players = [
        _player(1, 1, 4, xg90=0.5),
        _player(2, 2, 1, xgc90=1.2),
        _player(3, 3, 1, xgc90=1.2),
        _player(4, 4, 4, xg90=0.5),
    ]
    played = {"event": 1, "team_h": 1, "team_a": 2, "finished_provisional": True,
              "team_h_difficulty": 3, "team_a_difficulty": 3}
    home = {"event": 2, "team_h": 1, "team_a": 2, "finished_provisional": False,
            "team_h_difficulty": 3, "team_a_difficulty": 3}
    other_home = {"event": 2, "team_h": 1, "team_a": 3, "finished_provisional": False,
                  "team_h_difficulty": 3, "team_a_difficulty": 3}
    matches = {1: 10, 2: 10, 3: 10, 4: 10}
    single, _ = score_players(players, [played, home], None, matches)
    double, _ = score_players(players, [played, home, other_home], None, matches)
    single_xp = next(row["xp_next"] for row in single if row["id"] == 1)
    double_xp = next(row["xp_next"] for row in double if row["id"] == 1)
    blank_xp = next(row["xp_next"] for row in single if row["id"] == 4)
    assert blank_xp == 0
    assert single_xp > 0
    assert math.isclose(double_xp, single_xp * 2, rel_tol=1e-9)


def test_a_leaky_away_defence_raises_the_home_players_attack_scale():
    def block(home_xg, home_xgc, away_xg, away_xgc):
        return (
            [{"was_home": True, "xg": home_xg, "xgc": home_xgc}] * 8
            + [{"was_home": False, "xg": away_xg, "xgc": away_xgc}] * 8
        )
    model = model_from_matches({
        1: block(1.4, 1.0, 1.1, 1.2),
        2: block(1.4, 1.0, 1.1, 2.4),
    })
    assert model is not None and model.venue_split
    assert model.attack_scale(2, player_home=True) > model.attack_scale(1, player_home=True)
