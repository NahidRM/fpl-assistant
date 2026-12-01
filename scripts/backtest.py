"""Walk-forward check: predict each gameweek from earlier public data only.

Spearman correlation of next-gameweek xP against the points actually scored,
beside points per team game up to that week. Historical injury flags are not
in the public snapshots, so everyone is treated as available. That favours
neither model on purpose; it just means injured players are over-predicted.

Run from the repo root after data/snapshots includes the rebuilt gameweeks:

    python3 scripts/backtest.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.fetch import fetch_event_live
from scripts.history import build_match_history
from scripts.stats import spearman
from scripts.xp import score_players

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}


def _load(path):
    with open(path) as fh:
        return json.load(fh)


def _snapshots():
    folder = os.path.join(ROOT, "data", "snapshots")
    out = {}
    for name in os.listdir(folder):
        if name.startswith("gw") and name.endswith(".json"):
            out[int(name[2:-5])] = _load(os.path.join(folder, name))
    return out


def _team_played(fixtures, team, gameweek):
    for fixture in fixtures:
        if fixture.get("event") != gameweek:
            continue
        if fixture.get("team_h") == team or fixture.get("team_a") == team:
            return True
    return False


def evaluate(lives=None):
    payload = _load(os.path.join(ROOT, "data", "players.json"))
    fixtures = payload["fixtures"]
    snapshots = _snapshots()
    current = max(snapshots)
    if lives is None:
        lives = {gw: fetch_event_live(gw) for gw in range(1, current + 1)}

    per_gw = []
    pooled_model, pooled_ppg, pooled_actual, pooled_pos = [], [], [], []
    played_model, played_ppg, played_actual = [], [], []

    for target in range(6, current + 1):
        if target not in snapshots or (target - 1) not in snapshots:
            continue
        prior_lives = {gw: lives[gw] for gw in range(1, target) if gw in lives}
        prior_snaps = {gw: snap for gw, snap in snapshots.items() if gw < target}
        view = []
        for fixture in fixtures:
            event = fixture.get("event")
            if event is None or event > target:
                continue
            row = dict(fixture)
            row["finished_provisional"] = event < target
            view.append(row)

        template = []
        previous = snapshots[target - 1]
        current_snap = snapshots[target]
        matches = previous.get("team_matches_played") or {}
        for player in payload["players"]:
            pid = str(player["id"])
            before = (previous.get("players") or {}).get(pid)
            after = (current_snap.get("players") or {}).get(pid)
            if not before or not after:
                continue
            if before["minutes"] < 180:
                continue
            team = before.get("team") or player["team"]
            if not _team_played(view, team, target):
                continue
            cloned = dict(player)
            cloned["team"] = team
            cloned["minutes"] = before["minutes"]
            cloned["bonus"] = before["bonus"]
            cloned["status"] = "a"
            cloned["chance_of_playing"] = None
            cloned["news"] = ""
            template.append(cloned)

        history = build_match_history(prior_lives, view, prior_snaps, template)
        scored = {row["id"]: row for row in score_players(template, view, history, matches)[0]}
        model, ppg, actual, positions = [], [], [], []
        played_m, played_b, played_a = [], [], []
        for player in template:
            pid = str(player["id"])
            before = previous["players"][pid]
            after = current_snap["players"][pid]
            team_matches = int(matches.get(str(before.get("team")), 0))
            prediction = scored[player["id"]]["xp_next"]
            baseline = before["total_points"] / team_matches if team_matches else 0
            points = after["total_points"] - before["total_points"]
            model.append(prediction)
            ppg.append(baseline)
            actual.append(points)
            positions.append(player["position"])
            if after["minutes"] - before["minutes"] >= 1:
                played_m.append(prediction)
                played_b.append(baseline)
                played_a.append(points)
        per_gw.append({
            "gw": target,
            "n": len(actual),
            "model": spearman(model, actual),
            "ppg": spearman(ppg, actual),
        })
        pooled_model.extend(model)
        pooled_ppg.extend(ppg)
        pooled_actual.extend(actual)
        pooled_pos.extend(positions)
        played_model.extend(played_m)
        played_ppg.extend(played_b)
        played_actual.extend(played_a)

    by_position = {}
    for position in POSITIONS:
        idx = [i for i, pos in enumerate(pooled_pos) if pos == position]
        by_position[POSITIONS[position]] = {
            "n": len(idx),
            "model": spearman([pooled_model[i] for i in idx], [pooled_actual[i] for i in idx]),
            "ppg": spearman([pooled_ppg[i] for i in idx], [pooled_actual[i] for i in idx]),
        }
    return {
        "per_gw": per_gw,
        "pooled": {
            "n": len(pooled_actual),
            "model": spearman(pooled_model, pooled_actual),
            "ppg": spearman(pooled_ppg, pooled_actual),
        },
        "played": {
            "n": len(played_actual),
            "model": spearman(played_model, played_actual),
            "ppg": spearman(played_ppg, played_actual),
        },
        "by_position": by_position,
    }


def main():
    report = evaluate()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
