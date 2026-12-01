"""Rebuild a missing gameweek snapshot from the public event live feed.

A gap is filled only when the snapshot on either side already exists and the
live totals add up exactly: previous snapshot plus every live gameweek through
the next snapshot must match that next snapshot on minutes, points and bonus,
clubs must not have changed, and fixture match-counts must agree. Anything
short of that is left missing and explained.
"""


def _pid(value):
    return str(value)


def apply_live(players, live_elements):
    out = {pid: dict(row) for pid, row in players.items()}
    for element in live_elements:
        pid = _pid(element["id"])
        stats = element.get("stats") or {}
        row = out.get(pid)
        if row is None:
            row = {"minutes": 0, "total_points": 0, "bonus": 0, "team": None}
            out[pid] = row
        row["minutes"] = int(row["minutes"]) + int(stats.get("minutes") or 0)
        row["total_points"] = int(row["total_points"]) + int(stats.get("total_points") or 0)
        row["bonus"] = int(row["bonus"]) + int(stats.get("bonus") or 0)
    return out


def matches_played_through(fixtures, gameweek):
    counts = {}
    for fixture in fixtures:
        event = fixture.get("event")
        if event is None or event > gameweek or not fixture.get("finished_provisional"):
            continue
        for side in ("team_h", "team_a"):
            key = str(fixture[side])
            counts[key] = counts.get(key, 0) + 1
    return counts


def _same_totals(got, expected):
    """Count players in `expected` whose minutes, points or bonus differ."""
    mismatch = 0
    for pid, row in expected.items():
        other = got.get(pid)
        if other is None:
            if row["minutes"] or row["total_points"] or row["bonus"]:
                mismatch += 1
            continue
        if (int(other["minutes"]) != int(row["minutes"])
                or int(other["total_points"]) != int(row["total_points"])
                or int(other["bonus"]) != int(row["bonus"])):
            mismatch += 1
    return mismatch


def _teams_stable(left, right):
    for pid, row in left.items():
        other = right.get(pid)
        if other is None:
            continue
        if row.get("team") != other.get("team"):
            return False
    return True


def _counts_agree(snapshot, fixtures):
    expected = matches_played_through(fixtures, snapshot["gameweek"])
    actual = {str(k): int(v) for k, v in (snapshot.get("team_matches_played") or {}).items()}
    return expected == actual


def plan_backfill(snapshots, lives, fixtures):
    """Return (writes, reasons, notes).

    `writes` maps a gameweek to a snapshot dict. Nothing is read or written
    on disk. `reasons` explain gameweeks that were left missing.
    """
    if not snapshots or not lives:
        return {}, [], []
    present = sorted(int(gw) for gw in snapshots)
    writes = {}
    reasons = []
    notes = []
    anchors = present
    for left, right in zip(anchors, anchors[1:]):
        gap = list(range(left + 1, right))
        if not gap:
            continue
        needed = list(range(left + 1, right + 1))
        if any(gw not in lives and str(gw) not in lives for gw in needed):
            missing_live = [gw for gw in needed if gw not in lives and str(gw) not in lives]
            for gw in gap:
                reasons.append(
                    "GW%d: not rebuilt; event live for %s was not available to check the gap between GW%d and GW%d"
                    % (gw, ",".join("GW%d" % g for g in missing_live), left, right)
                )
            continue
        if not _counts_agree(snapshots[right], fixtures):
            for gw in gap:
                reasons.append(
                    "GW%d: not rebuilt; fixture match-counts through GW%d do not match that snapshot, so a reconstructed table would not be trustworthy"
                    % (gw, right)
                )
            continue
        if not _teams_stable(snapshots[left]["players"], snapshots[right]["players"]):
            for gw in gap:
                reasons.append(
                    "GW%d: not rebuilt; a player changed club between GW%d and GW%d, and event live does not say which week"
                    % (gw, left, right)
                )
            continue

        running = snapshots[left]["players"]
        built = {}
        for gw in needed:
            payload = lives.get(gw)
            if payload is None:
                payload = lives[str(gw)]
            running = apply_live(running, payload.get("elements") or [])
            if gw in gap:
                built[gw] = running
        mismatch = _same_totals(running, snapshots[right]["players"])
        if mismatch:
            for gw in gap:
                reasons.append(
                    "GW%d: not rebuilt; GW%d plus event live through GW%d disagreed with the GW%d snapshot on %d players"
                    % (gw, left, right, right, mismatch)
                )
            continue

        for gw, players in built.items():
            stamped = {}
            for pid, row in players.items():
                team = row.get("team")
                if team is None:
                    later = snapshots[right]["players"].get(pid)
                    team = later.get("team") if later else None
                if team is None:
                    continue
                stamped[pid] = {
                    "minutes": int(row["minutes"]),
                    "total_points": int(row["total_points"]),
                    "bonus": int(row["bonus"]),
                    "team": int(team),
                }
            checked = bool(snapshots[right].get("data_checked"))
            writes[gw] = {
                "gameweek": gw,
                "data_checked": checked,
                "events_finished": gw if checked else snapshots[left].get("events_finished"),
                "team_matches_played": matches_played_through(fixtures, gw),
                "players": stamped,
                "source": "reconstructed from event/%d/live added to the GW%d snapshot; checked against GW%d" % (gw, left, right),
            }
            notes.append(
                "GW%d reconstructed from the GW%d snapshot plus /api/event/%d/live. "
                "GW%d plus live data through GW%d matched the GW%d snapshot on minutes, points and bonus, "
                "and no club changes were recorded between those snapshots."
                % (gw, left, gw, left, right, right)
            )
    return writes, reasons, notes
