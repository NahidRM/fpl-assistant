"""Pipeline entrypoint. The only script the GitHub Action runs."""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.backfill import plan_backfill
from scripts.board import build_board_document, missing_gameweeks
from scripts.fetch import fetch_bootstrap, fetch_event_live, fetch_entry_bundle, fetch_fixtures
from scripts.fpl_config import team_id
from scripts.history import build_match_history
from scripts.snapshot import build_snapshot, compute_window
from scripts.team import build_team_document
from scripts.transform import build_payload, last_complete_gameweek
from scripts.validate import validate_payload

WINDOWS = {"last2": 2, "last4": 4}


def load_snapshots(snapshots_dir):
    """Maps gameweek number to snapshot payload, for files named gw{N}.json."""
    out = {}
    if not os.path.isdir(snapshots_dir):
        return out
    for name in os.listdir(snapshots_dir):
        if not (name.startswith("gw") and name.endswith(".json")):
            continue
        try:
            gameweek = int(name[2:-5])
        except ValueError:
            continue
        with open(os.path.join(snapshots_dir, name)) as fh:
            out[gameweek] = json.load(fh)
    return out


def _write_json(path, payload):
    """Write JSON atomically: serialise to a temp file, then rename into place.

    A plain open()+write() leaves a truncated, unparseable file if the process
    dies mid-write (disk-full, SIGKILL, etc.).  os.replace() is atomic on POSIX
    and on Windows (Python 3.3+), so the destination is always either the
    previous complete version or the new complete version.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(payload, fh, separators=(",", ":"))
    os.replace(tmp, path)


def run(bootstrap, fixtures, *, data_dir="data", min_players=300, generated_at=None,
        lives=None, entry_bundle=None, entry_id=None):
    generated_at = generated_at or datetime.datetime.now(datetime.timezone.utc).isoformat()
    snapshots_dir = os.path.join(data_dir, "snapshots")

    payload = build_payload(bootstrap, fixtures, generated_at=generated_at)
    snapshot = build_snapshot(bootstrap, fixtures)
    on_disk = load_snapshots(snapshots_dir)
    writes, reasons, notes = plan_backfill(on_disk, lives or {}, fixtures)
    history = dict(on_disk)
    history.update(writes)

    for key, gameweeks in WINDOWS.items():
        window = compute_window(snapshot, history, gameweeks)
        for player in payload["players"]:
            player[key] = window.get(str(player["id"]))

    # Validate before touching anything on disk.
    validate_payload(payload, min_players=min_players)

    have = set(history)
    if snapshot["gameweek"] is not None:
        have.add(snapshot["gameweek"])
    missing = missing_gameweeks(have, snapshot["gameweek"])
    # Reasons from the planner cover gaps it refused. A gap with no neighbours
    # never reaches the planner, so name those too.
    explained = {int(part.split(":")[0][2:]) for part in reasons if part.startswith("GW")}
    for gw in missing:
        if gw not in explained and gw not in writes:
            reasons.append(
                "GW%d: not rebuilt; a neighbouring snapshot was not available to check event live against"
                % gw
            )

    match_history = None
    if lives:
        match_history = build_match_history(lives, fixtures, history, payload["players"])
    board = build_board_document(
        payload, fixtures, match_history, generated_at, missing, notes + reasons,
    )

    for gameweek, rebuilt in sorted(writes.items()):
        _write_json(os.path.join(snapshots_dir, "gw%d.json" % gameweek), rebuilt)
    if snapshot["gameweek"] is not None:
        _write_json(os.path.join(snapshots_dir, "gw%d.json" % snapshot["gameweek"]), snapshot)
    _write_json(os.path.join(data_dir, "players.json"), payload)
    _write_json(os.path.join(data_dir, "board.json"), board)
    if entry_bundle is not None:
        team = build_team_document(
            board, entry_bundle, generated_at, entry_id if entry_id is not None else team_id(),
        )
        _write_json(os.path.join(data_dir, "team.json"), team)
    return payload


def _fetch_lives(gameweek):
    lives = {}
    if not gameweek:
        return lives
    for gw in range(1, int(gameweek) + 1):
        lives[gw] = fetch_event_live(gw)
    return lives


def main():
    bootstrap = fetch_bootstrap()
    fixtures = fetch_fixtures()
    gameweek = last_complete_gameweek(fixtures)
    lives = _fetch_lives(gameweek)
    bundle = fetch_entry_bundle(team_id())
    payload = run(
        bootstrap, fixtures, lives=lives, entry_bundle=bundle, entry_id=team_id(),
    )
    print("wrote %d players, gameweek %s, data_checked=%s" % (
        len(payload["players"]), payload["current_gameweek"], payload["data_checked"]))


if __name__ == "__main__":
    main()
