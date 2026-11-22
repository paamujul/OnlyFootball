# Design: "Data modeling" tab, receiving-yards floor (Naive Bayes)

Date: 2026-11-21. Status: draft for approval. All paths are under `Analytics/playbook/`.

## Intent and why
The user builds parlays. For each receiver in an upcoming game they want the **chance of clearing each yardage number** (and each catch count), and a **"safe floor"**: the yardage the receiver reaches in at least 90% of comparable games. They want that 90% to be real, meaning it holds up when the model is tested on games it has not seen.

The model learns from past receptions and receiving yards, split by how weak or strong the opposing defense's **pass-zone edge** was (the same edge the Heat map shows).

## Goals
1. A new nav tab **Data modeling** (next to Heat map) listing, for each upcoming game, every qualifying receiver on both teams.
2. Per receiver: P(yards >= T) for T = 10, 20, ... 100, and P(catches >= k) for k = 2 ... 8, plus the **safe floor**: the largest T whose probability is at least 90%.
3. A **backtest panel**: for held-out seasons, a calibration table (predicted chance vs how often it really happened) and the **realized hit rate of the 90% floor**. The tab shows the realized rate next to every floor. If the backtest shows less than 90%, the floor is tightened until the backtest meets 90% (see Validation and calibration).
4. Approach C (chosen by the user): one pooled model across all qualifying receivers, with the receiver's own recent form as an input.

## Non-goals
- No sportsbook odds, no line comparison, no bet or stake advice, no parlay builder.
- No running backs. Receivers are WR and TE only (my call: RBs who reach 85% snaps are rare and their receiving profile differs).
- No per-receiver models (too few games).

## Anti-goals (would make this a failure even if it runs)
- Showing a "90% safe" number that the backtest does not support.
- Leakage: using the predicted game's own snaps, yards or edge, or any later game, anywhere in the features or the qualification test.
- Silently including rookies.

## Who counts as a receiver (the user's rules, plus my calls)
- **85% of snaps:** the user's rule. My call: a receiver qualifies for a game if his **average offensive snap share over his previous 4 games** (games he played) is at least 85%, and he has at least 4 such prior games within the current or previous season. Using the game's own snap share would leak the outcome.
- **Not a rookie:** the user's rule. Today the data has no rookie or experience field. My call: ingest nflverse rosters (`rookie_year`) into a new nullable `rookie_year` column on `players` (Alembic migration + ingest in the seed and refresh jobs). A player is a rookie in season S when `rookie_year == S`. Rookies are excluded from training rows and predictions in their rookie season only.
- Snap counts are keyed by player name, not id. My call: join to a player by name + team within the game; skip ambiguous matches.

## Data and features (all computed only from games before the target game)
Outcome per player-game: receiving yards and receptions (`player_game_stats`).

Inputs (two, categorical):
1. **Matchup edge bin** (tough / neutral / soft). The opposing defense's pass-zone edge (the same favorability score as the Heat map, from the defense's previous 4 games) in each of the six zones, weighted by the receiver's share of targets in each zone over his previous 8 games, then binned into three groups (tertiles from the training data).
2. **Form tier**: the receiver's trailing 4-game receiving-yards figure, grouped into four tiers.

## Outliers (the user's request, my reading, needs confirmation)
The user asked to normalize the data so one-off outliers like a 90-yard catch **"more impact"** the classifier. I read this as **less** impact, since that is the safe direction for a floor. If the user meant the opposite (more weight on big games), say so and this section changes.
- Per-game yards used for the **form tier** are capped (winsorized) at the 95th percentile of the training data, and the form tier uses the **median** of the last 4 games when 5 or more are available, otherwise the capped mean.
- The yardage classes are **top-coded**: 100+ is one class, so a 170-yard game does not stretch the classes.

## Model
- Two categorical Naive Bayes classifiers with Laplace smoothing: one over yardage classes (0-9, 10-19, ..., 90-99, 100+), one over catch classes (0, 1, ..., 8+).
- P(yards >= T) is the sum of the posterior over the classes at or above T. The safe floor is the largest T with P >= 0.90.
- Hand-written in plain Python/numpy (about 60 lines); no new dependency (my call).
- Trained on demand from the database (about 3,000 rows) and cached in process with a short TTL, like the existing league cache.

## Validation and calibration
Three-way split so the reported hit rate is never tuned on its own data (my call, from the design review):
- **Train** on seasons before V, **tune** the floor's probability cutoff on season V (validation), **report** on season V+1 (test). Two windows are available: train 2021-2022, tune 2023, test 2024; and train 2021-2023, tune 2024, test 2025.
- **Cutoff:** start at 0.90 and raise it (0.93, 0.95, ...) until the validation season's floors hit at least 90%. The test season's realized hit rate is then reported as is, with no further tuning.
- **Live model:** trained on all completed seasons plus the current season's finished games, using the cutoff tuned on the most recent validation season (2024 tuned, 2025 tested; the live cutoff is re-tuned on 2025).
- Report per test season: number of games, a calibration table in probability buckets (for yards and for catches), and the realized hit rate of the 90% floor.
- **Honesty rule:** a floor is labeled "safe" only if the most recent test season's realized hit rate is at least 90%. If no cutoff reaches 90% on validation, the tab still shows the probabilities and a floor, labeled "not verified", with the realized rate next to it.
- The 90% floor and its "safe" label apply to **yards only**. Catches get probabilities and a calibration table, but no floor.

## Approaches considered
- **A. One pooled model** (edge + typical-yards tier): steady, least tailored.
- **B. One model per receiver:** about 15 games a season, too thin for 90% claims.
- **C. Pooled model plus the receiver's recent form** (chosen): keeps the steady data and tells a 90-yard receiver from a 40-yard one.

## Surfaces
- Backend: new `app/analytics/receiving_floor.py` (features, model, backtest); endpoints `GET /api/modeling/receiving-floor?season&phase` (upcoming games with per-receiver probabilities) and `GET /api/modeling/receiving-floor/backtest`.
- Frontend: new `pages/DataModelingPage.tsx`, route `data-modeling`, nav link "Data modeling". Reuse the upcoming-games chips from the Heat map page.
- Data: Alembic migration for `players.rookie_year`; roster ingest added to `app/cli.py` seed and refresh.

## Constraints and risks
- Small sample: only about 35-45 players a season clear the 85% bar, so the 90% claim leans on the pooled data and the backtest.
- Naive Bayes assumes the two inputs are independent; matchup edge and form are probably correlated, which can make the chances overconfident. The calibration step is the guard.
- The pass-zone edge needs the defense's previous games; early-season weeks (week 1-3) have little history, so predictions are withheld until 3 prior games exist (my call). The existing `get_recent_games` in `app/analytics/heatmap.py` returns the latest completed games with no "as of week" limit, so it gets a small `before_week` parameter (default off, so the Heat map is unchanged) to compute the edge as of any past game.
- **No injury or inactive data.** The tab lists receivers who qualify by past snap share and played in their team's latest game; it cannot know who is out. The tab shows a plain note: confirm the player is active before using a number (my call: no injury feed in this version).
- A receiver who changed teams mid-window keeps his previous games (the window follows the player, not the team); snap rows are joined by name and team within each game.
- The deployed service must re-run the migration and roster ingest before the tab shows data.

## Left to the builder
Bin edges, smoothing constant, exact threshold ladders, table and layout details, caching TTL, and test fixtures.
