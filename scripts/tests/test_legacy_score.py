"""Python percentile Score must match the browser on the shared fixture."""
import json
import os
import subprocess

from scripts.legacy_score import DEFAULT_HORIZON, DEFAULT_WEIGHTS, build_board

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SAMPLE = os.path.join(ROOT, "tests", "fixtures", "players.sample.json")


def test_python_scores_match_javascript_on_the_sample_fixture():
    completed = subprocess.run(
        ["node", "scripts/tests/dump_js_scores.mjs"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    )
    javascript = json.loads(completed.stdout)
    payload = json.loads(open(SAMPLE).read())
    for position, weights in DEFAULT_WEIGHTS.items():
        python_rows = build_board(payload, position, weights, DEFAULT_HORIZON)
        js_rows = javascript[str(position)]
        assert [row["id"] for row in python_rows] == [row["id"] for row in js_rows]
        for got, expected in zip(python_rows, js_rows):
            assert abs(got["score"] - expected["score"]) < 1e-6, (position, got["id"], got["score"], expected["score"])
            assert abs(got["xp"] - expected["xp"]) < 1e-6, (position, got["id"], got["xp"], expected["xp"])
            assert abs(got["expectedMinutes"] - expected["expectedMinutes"]) < 1e-6
