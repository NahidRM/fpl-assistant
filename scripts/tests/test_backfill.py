from scripts.backfill import plan_backfill


def _live(pid, minutes, points, bonus):
    return {"elements": [{"id": pid, "stats": {"minutes": minutes, "total_points": points, "bonus": bonus}}]}


def _fixtures(through):
    rows = []
    for gw in range(1, through + 1):
        rows.append({
            "event": gw, "team_h": 1, "team_a": 2, "finished_provisional": True,
            "team_h_difficulty": 2, "team_a_difficulty": 3,
        })
    return rows


def _snap(gw, minutes, points, bonus, team=1):
    return {
        "gameweek": gw,
        "data_checked": True,
        "events_finished": gw,
        "team_matches_played": {"1": gw, "2": gw},
        "players": {
            "1": {"minutes": minutes, "total_points": points, "bonus": bonus, "team": team},
            "2": {"minutes": 0, "total_points": 0, "bonus": 0, "team": 2},
        },
    }


def test_a_gap_is_rebuilt_when_live_data_adds_up_exactly():
    snapshots = {
        4: _snap(4, 300, 20, 1),
        6: _snap(6, 480, 32, 2),
    }
    lives = {5: _live(1, 90, 8, 1), 6: _live(1, 90, 4, 0)}
    # Player 2 is in both snapshots with zeros; live payloads omit them, so they stay 0.
    writes, reasons, notes = plan_backfill(snapshots, lives, _fixtures(6))
    assert reasons == []
    assert 5 in writes
    assert writes[5]["players"]["1"] == {"minutes": 390, "total_points": 28, "bonus": 2, "team": 1}
    assert writes[5]["source"].startswith("reconstructed")
    assert notes and "GW5" in notes[0]


def test_a_gap_is_left_missing_when_the_totals_do_not_match():
    snapshots = {4: _snap(4, 300, 20, 1), 6: _snap(6, 480, 99, 2)}
    lives = {5: _live(1, 90, 8, 1), 6: _live(1, 90, 4, 0)}
    writes, reasons, _notes = plan_backfill(snapshots, lives, _fixtures(6))
    assert writes == {}
    assert reasons and "disagreed" in reasons[0]


def test_a_club_change_between_the_anchors_is_not_guessed():
    snapshots = {4: _snap(4, 300, 20, 1, team=1), 6: _snap(6, 480, 32, 2, team=9)}
    lives = {5: _live(1, 90, 8, 1), 6: _live(1, 90, 4, 0)}
    writes, reasons, _notes = plan_backfill(snapshots, lives, _fixtures(6))
    assert writes == {}
    assert any("changed club" in reason for reason in reasons)
