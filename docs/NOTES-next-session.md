# Notes

## 2026-12-01 — fixture-adjusted xP replaced the percentile headline

The percentile Score (the blend in spec §6.9) stays on the board as a secondary
column. Ranks, the team XI, transfers and the captain now use fixture-adjusted
expected points summed over the next 5 gameweeks, plus a next-gameweek figure.

Walk-forward, gameweeks 6–12, using only earlier public live data. Population:
players with at least 180 minutes before the gameweek, whose team played.
Historical flags are not in the snapshots, so availability was left at 1.
Spearman against points scored that gameweek:

| gameweek | n | xP model | points per team game |
|---|---|---|---|
| 6 | 243 | 0.330 | 0.281 |
| 7 | 267 | 0.343 | 0.183 |
| 8 | 269 | 0.235 | 0.176 |
| 9 | 289 | 0.448 | 0.357 |
| 10 | 305 | 0.491 | 0.396 |
| 11 | 317 | 0.374 | 0.318 |
| 12 | 333 | 0.438 | 0.377 |
| pooled | 2023 | **0.386** | **0.306** |

By position, pooled: GK 0.317 vs 0.384, DEF 0.412 vs 0.350, MID 0.332 vs 0.230,
FWD 0.439 vs 0.309. Players who actually played (n = 1645): 0.235 vs 0.197.

This is not §13.4. That test was a 2025/26 model against 2026/27 season points
(0.322 vs 0.326, n = 240) and is not re-run here — the per-player 2025/26
history was not in the repo. The new result beats this season's points-per-game
baseline on the weeks we can see. It does not beat it for goalkeepers. Rows
share matches, so 2023 is not 2023 independent samples. No parameter was moved
after seeing these numbers.

GW5 and GW7 were rebuilt from `event/{gw}/live` because GW4+live5+live6 matched
the GW6 snapshot exactly, and GW6+live7+live8 matched GW8. `scripts/backtest.py`
repeats the table above.

## Original notes — picked up 2026-08-31

## Where things stand

Spec is complete and validated at `docs/superpowers/specs/2026-08-29-fpl-assistant-design.md`
(602 lines). **Nothing has been built. Nothing committed. No GitHub repo created.**

Confirmed: repo will be **public**, named **`NahidRM/fpl-assistant`**. Creating it is the only
remaining item in §11 and needs an explicit go-ahead.

## Answered overnight: how to test DefCon

I said this couldn't be tested until snapshots accumulate. **That was wrong** — the current
season's `element-summary` → `history` rows carry `defensive_contribution` per gameweek, so
the structural half is testable today. Ran it on 398 player-matches of 60+ minutes:

| position | n | mean | variance | var/mean | observed P(hit threshold) | Poisson predicts |
|---|---|---|---|---|---|---|
| DEF | 160 | 7.17 | 16.09 | **2.24** | 22.5% | 18.7% |
| MID | 164 | 7.30 | 12.62 | **1.73** | 12.8% | 6.8% |
| FWD | 36 | 3.86 | 3.61 | 0.93 | 0.0% | 0.1% |

**Poisson assumes variance equals mean. Defensive actions are roughly twice that.** The
consequence is measured, not theoretical: the model **understates** DefCon probability by
about a fifth for defenders and **by nearly half for midfielders**.

Cause is almost certainly game state — a team pinned back racks up clearances in clusters,
so actions arrive in bursts rather than at a steady rate. That is textbook overdispersion.

**Recommended fix: replace Poisson with a negative binomial** for the DefCon term only.
It has a second parameter for exactly this, fitted from the observed variance-to-mean ratio.
Clean sheets should **stay Poisson** — §13.3 showed that half is well behaved.

Caveat: 398 player-matches from 2 gameweeks. The dispersion ratio is solid; the exact
threshold probabilities are not. Refit at GW10.

### Still needs the GW10 data
Bucket-by-bucket calibration — group players by predicted P(threshold), check the observed
hit rate in each bucket. Needs many more matches for the buckets to have enough events.

## GW10 retest plan (confirmed wanted)

Re-run, in this order:
1. **Backtest across all gameweeks** (§13.1 method, but many prediction rounds instead of one).
   This is the first point a genuine edge over baselines could actually be detected.
2. **DefCon bucket calibration** and refit the negative binomial parameter.
3. **Refit the clean-sheet constant `c_cs`** (§13.3 measured −9% bias).
4. **Re-run parameter sensitivity** — expect K to still not matter.

Success criterion, set in advance so it can't be moved later: **beat "last season's points per
game" and "minutes played" by more than the margin of error.** §13.4 currently shows a tie.

## Open questions from last session

- Does §13.4 (model ties with simple baselines) change the appetite — build as designed, or
  simplify? Not yet answered.
- Agreed regardless: show the simple baseline as a visible column in the app, and keep any
  claim of predictive superiority out of the README until it is demonstrated.

## Two things NOT to forget

- **Do not tune the model on small samples.** §13.1 tested three variants; the spread was a
  third of the noise threshold. The change that was made was justified on information content,
  not on those numbers.
- The `starts` field is fine, but **`events[].finished` lags the played fixtures by days** —
  the snapshot logic must key on `finished_provisional` (D19). This was a proven bug, not a
  hypothetical one.
