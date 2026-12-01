import json

from scripts.refresh import run


def test_run_writes_a_board_with_the_fields_pitch_reads(tmp_path, bootstrap, fixtures):
    run(bootstrap, fixtures, data_dir=str(tmp_path), min_players=1, generated_at="2026-12-01T03:00:00+00:00")
    board = json.loads((tmp_path / "board.json").read_text())
    assert board["generated_at"] == "2026-12-01T03:00:00+00:00"
    assert "current_gameweek" in board
    assert "events_finished" in board
    assert isinstance(board["missing_snapshots"], list)
    assert board["headline"] == "fixture_adjusted_xp"
    assert board["horizon"] == 5
    assert board["gk_goal_points"] == 10
    player = board["players"][0]
    for key in ("id", "name", "team", "position", "price", "xp", "xp_next", "expected_minutes", "rank", "score"):
        assert key in player
    ranks = {}
    for row in board["players"]:
        ranks.setdefault(row["position"], []).append(row["rank"])
    for position, values in ranks.items():
        assert values == list(range(1, len(values) + 1)), position
