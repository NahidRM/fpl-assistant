# FPL Assistant

**Live:** https://nahidrm.github.io/fpl-assistant/

A personal Fantasy Premier League board. Static site on GitHub Pages, refreshed by a
GitHub Action. No backend, no database, no paid APIs.

The headline number is **fixture-adjusted expected points (xP)** over the next 5
gameweeks (and, separately, the next gameweek). The old percentile Score is still
on the board as a secondary column. The weight sliders move Score only.

## How it works

1. **Refresh** — the *Refresh FPL data* workflow runs every day at **03:00 UTC**
   (06:00 Bahrain) and can still be started by hand from the Actions tab. It
   fetches `bootstrap-static`, `fixtures`, and one `event/{gw}/live` file per
   finished gameweek, writes `data/players.json`, `data/board.json`, `data/team.json`,
   and commits them to `main`. A second run waits, and the push retries with
   `git pull --rebase` so two runs don't fail on a race. After a commit it asks
   GitHub Pages for a rebuild (this site is the legacy branch deploy, which does
   not rebuild on a bot push by itself).
2. **Rank** — the browser reads `data/board.json` for xP. Score is still computed
   in the browser so the sliders stay live.

`fpl.config.json` sets the public entry id (`8234967` by default). Override it
with the `FPL_TEAM_ID` environment variable. It is not a secret.

## For Pitch

Read these raw files on `main`. Do not use the GitHub Pages CDN; it caches.

- https://raw.githubusercontent.com/NahidRM/fpl-assistant/main/data/board.json
- https://raw.githubusercontent.com/NahidRM/fpl-assistant/main/data/team.json

Use the file only when `generated_at` is **after** `last_finished_kickoff`. That
kickoff is the latest match already marked finished. If `generated_at` is earlier,
the refresh has not run since that gameweek and the brief would be stale.
`events_finished` is how many gameweeks FPL has closed; `data_checked` is false
while bonus points can still move.

`board.json` ranks each player by summed xP over the next 5 gameweeks
(`xp`), with `xp_next` for the next gameweek, `expected_minutes`, and `rank`
inside the position. `score` is the old percentile blend. `missing_snapshots`
lists gameweeks that could not be rebuilt. It is empty after the GW5 and GW7
reconstruction described below.

`team.json` is entry **8234967** (Marassi FC). It has the current 15, bank,
team value, an **estimated** free-transfer count, a suggested XI and captain,
and Out → In moves that gain xP inside the estimated budget and the 3-per-club
rule. **Selling prices are estimates.** The public API does not return them.
Where a past transfer-in price is public, the file applies FPL's half-profit
rule and says so; otherwise it uses the current price, which is too high after
a rise. There is no login and no secret.

Captain is the highest next-gameweek xP in the suggested XI. Score is not used
for the XI or the captain, because a percentile is not comparable across positions.

## What the xP model does

For each of the next N gameweeks (a blank adds nothing, a double adds both matches):

- Team attack and defence come from player xG and xGC in the public live feed,
  split home and away, shrunk toward the league average (4 matches of prior).
- A player's xG and xA are scaled by how many goals the opponent concedes at the
  venue they are playing. Clean sheets and goals conceded use the opponent's
  attacking xG at their venue. Home advantage is that split.
- Expected minutes are a weighted average of the last 4–6 team gameweeks.
  A current flag does not zero the whole horizon: the chance applies to the next
  gameweek and then eases back toward fit. Matches missed during the current
  absence are left out of the minutes average. Appearance points and clean-sheet
  points need P(60+ minutes).
- Goalkeeper goals are 10 points. Bonus is shrunk and scaled by expected minutes.
  Set pieces are only a bump for a new penalty taker, capped at 5% of the match,
  because xG already contains penalties. Recent xG/xA can move the season rate
  by at most 10%. The Rates control (last 2 / last 4) actually rescores.
- DefCon stays a negative binomial. Yellow cards are −1 at the player's shrunk
  rate. Goalkeeper penalty saves are +5, shrunk the same way.

## Honest limitations

A walk-forward from gameweek 6 through 12 (2023 player-gameweeks, everyone with
at least 180 minutes beforehand, injury flags ignored because the public
snapshots don't store them):

| predictor | Spearman vs points that gameweek |
|---|---|
| fixture-adjusted xP | 0.386 |
| points per team game so far | 0.306 |

The model was ahead in each of those seven gameweeks. By position the pooled
figures are defenders 0.412 vs 0.350, midfielders 0.332 vs 0.230, forwards
0.439 vs 0.309, and goalkeepers 0.317 vs 0.384 (points per game still wins for
keepers). Among players who actually played, the gap shrinks to 0.235 vs 0.197.

This is not the old cross-season test (0.322 vs 0.326). It is one season, the
rows are not independent, and it is not a claim that the board beats every
simple rule. Treat it as a ranking aid.

## Snapshots

GW5 and GW7 were missing. They were rebuilt from the public `event/{gw}/live`
feed. GW4 plus the GW5 and GW6 live files matches the GW6 snapshot exactly on
minutes, points and bonus. GW6 plus the GW7 and GW8 live files matches the GW8
snapshot the same way. No club changes sat between those snapshots, and one
request per gameweek is enough. Both files are marked `source: reconstructed…`.
`missing_snapshots` is empty. A gap that fails that check is left missing and
named in `snapshot_notes`.

## Development

```bash
python3 -m pytest            # pipeline tests, including the JS score parity check
node --test                  # browser model tests
python3 scripts/refresh.py   # refresh data locally (needs network)
python3 scripts/backtest.py  # walk-forward Spearman vs points per game
```

## Design

`docs/superpowers/specs/2026-08-29-fpl-assistant-design.md` is the original
model. `docs/NOTES-next-session.md` records the December 2026 walk-forward.
The live ranking no longer uses the percentile blend as the headline.
