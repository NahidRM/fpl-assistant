"""Which public FPL entry the team view is built for.

The id is public (it is already in the entry URL). Override it with the
FPL_TEAM_ID environment variable or with fpl.config.json. It is not a secret.
"""
import json
import os

DEFAULT_TEAM_ID = 8234967
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def team_id():
    raw = os.environ.get("FPL_TEAM_ID", "").strip()
    if raw:
        return int(raw)
    path = os.path.join(_ROOT, "fpl.config.json")
    if os.path.isfile(path):
        with open(path) as fh:
            data = json.load(fh)
        if data.get("team_id"):
            return int(data["team_id"])
    return DEFAULT_TEAM_ID
