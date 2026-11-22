# Receiving-Floor ("Data modeling" tab) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Data modeling" tab that shows, for each receiver in the upcoming week's games, the chance of clearing each yardage and catch number plus a backtest-verified 90% "safe floor" for yards.

**Architecture:** A `rookie_year` column plus roster ingest supplies the rookie rule. A leakage-free dataset builder turns past games into examples (receiver, as-of matchup edge, recent form, outcome). A hand-written categorical Naive Bayes model, trained on those examples, gives class probabilities that become "P(yards >= T)". Walk-forward backtesting tunes and verifies the floor. Two read-only endpoints feed one new React page.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, nflreadpy, pytest (backend); React 19, TypeScript, Vite (frontend). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-21-receiving-floor-design.md`

**Spec deviation (decided here, tell the user at the end):** the spec says to add a `before_week` parameter to `get_recent_games` in `app/analytics/heatmap.py`. This plan does not touch `heatmap.py`. Training needs the edge as of every past game (about 2,700 team-pairs), so `receiving_floor.py` builds one in-memory index of pass plays and calls the existing `_aggregate_pass_zones` and `calculate_favorability` directly. Reason: speed (seconds, not minutes) and the Heat map stays untouched.

## Global Constraints
All paths are under `Analytics/playbook/`. Branch `data-modeling`. Commits are authored by the user alone, no co-author trailers.
- Receivers: position WR or TE only; regular season (`phase="reg"`) only; not a rookie in that season (`players.rookie_year != season`).
- Qualification for a game: average `offense_pct` (a 0-1 fraction) over the player's **previous 4 played games** (offense_snaps > 0, within the current or previous season) is **>= 0.85**, with **>= 4** such prior games.
- Edge: opposing defense and the receiver's offense, each over their **previous 4 games** before the target game in the same season and phase; the six pass zones weighted by the receiver's target share in each zone over his **previous 8 games**; binned into **3** tertile groups from training data. Predictions are withheld unless both teams have **>= 3** prior games that season.
- Form: last-5-games yards, each game capped at the **95th percentile** of training yards; value is the median of the capped last 4 games when 5 are available, otherwise the capped mean; binned into **4** quantile tiers.
- Classes: yards `0-9, 10-19, ..., 90-99, 100+` (11 classes); catches `0, 1, ..., 8+` (9 classes). Laplace smoothing (alpha 1.0). Thresholds shown: yards 10, 20, ..., 100; catches 2, 3, ..., 8.
- Safe floor: largest yards threshold T with P(yards >= T) >= cutoff. Cutoff starts at **0.90**, ladder `(0.90, 0.93, 0.95, 0.97)`, target realized hit rate **0.90**.
- Backtest windows: train 2021-2022 / tune 2023 / test 2024, and train 2021-2023 / tune 2024 / test 2025. Live model: all completed seasons plus the current season's finished games, cutoff tuned on 2025 (training before 2025).
- "Safe" label only if the most recent test season's realized hit rate >= 0.90, otherwise "not verified". Floor and label are for yards only.
- No new dependency. Backend tests: `cd backend && ./playbook_venv/bin/python -m pytest -q` (venv path `/Users/sainathagoudpaamujula/Desktop/OnlyFootball/Analytics/playbook/backend/playbook_venv`). Frontend: `cd frontend && npm run lint && npm run build` (symlink or use the main checkout's `node_modules`).

## Review Focus
1. A receiver with fewer than 4 prior games (new, injured, just traded in): no prediction and no error.
2. A receiver who changed teams inside the window: his previous games follow the player; the edge uses his current team.
3. Two players with the same name on one team: the snap join is ambiguous, so skip them.
4. A defense with no pass attempts in a zone in its window: that zone contributes a score of 0, not a division error.
5. Early 2026 (few completed games) or no scheduled games: endpoints return 200 with an empty list.
6. A 170-yard game or a 12-catch game: lands in the top class (100+ / 8+), never out of range.

## File Structure
- Create `backend/app/ml/naive_bayes.py`: model and binning utilities, no database.
- Create `backend/app/analytics/receiving_floor.py`: dataset, training, backtest, report.
- Modify `backend/app/db/models.py`, `backend/app/data/nflverse_source.py`, `backend/app/cli.py`, `backend/app/api/routes.py`; create one migration under `backend/alembic/versions/`.
- Create `frontend/src/pages/DataModelingPage.tsx`; modify `frontend/src/api.ts`, `frontend/src/main.tsx`, `frontend/src/App.tsx`.
- Tests: `backend/tests/test_naive_bayes.py`, `backend/tests/test_receiving_floor.py`, additions to `backend/tests/test_api.py`.

---

### Task 1: Rookie year column and roster ingest

**Files:**
- Modify: `backend/app/db/models.py` (class `Player`), `backend/app/data/nflverse_source.py`, `backend/app/cli.py`
- Create: `backend/alembic/versions/<new id>_add_player_rookie_year.py` (`down_revision = 'ca632fe3c06a'`)
- Test: `backend/tests/test_rookie_year.py`

**Interfaces:**
- Produces: `Player.rookie_year: Mapped[int | None]`; `sync_rookie_years(season: int) -> int` in `nflverse_source.py` (updates `players.rookie_year`, returns rows updated); CLI `python -m app.cli sync-rookies <first_season> <last_season>`.

- [ ] **Step 1: Failing test** `test_rookie_year_is_derived_and_stored`: monkeypatch `nflreadpy.load_rosters` to return a polars frame with columns `gsis_id`, `rookie_year`, `entry_year`, `years_exp`, `season` for three players (one with `rookie_year` 2024; one with only `entry_year` 2023; one with only `years_exp` 0 in season 2025); seed matching `Player` rows; call `sync_rookie_years(2025)`; assert the stored `rookie_year` values are 2024, 2023, 2025 and that a `gsis_id` not in `players` is skipped without error.
- [ ] **Step 2:** Run it; expect FAIL (`sync_rookie_years` missing).
- [ ] **Step 3:** Add the column and migration (nullable Integer, no default, batch mode like the coaching migration). Implement `sync_rookie_years`: `nflreadpy.load_rosters([season])`; `rookie_year` = first non-null of `rookie_year`, `entry_year`, `season - years_exp`; update existing players only (do not create players). Log through the same `_log` as other syncs. Before coding, run `nflreadpy.load_rosters([2025]).columns` once and record the real column names in the task report; adapt names, keeping the same fallback order.
- [ ] **Step 4:** Add `("rookies", lambda: sync_rookie_years(season), ())` to the `steps` list in `backfill_season`; add the `sync-rookies` command to `app/cli.py` following `_cmd_backfill_nflverse` (loops seasons inclusive; exit 1 if any season raises).
- [ ] **Step 5:** `alembic upgrade head` on a temp SQLite file succeeds and `alembic downgrade -1` works; the new test and the full suite pass.
- [ ] **Step 6: Commit** `feat(data): store player rookie year from nflverse rosters`.

### Task 2: Naive Bayes and binning utilities

**Files:**
- Create: `backend/app/ml/naive_bayes.py`
- Test: `backend/tests/test_naive_bayes.py`

**Interfaces:**
- Produces (all pure Python, no DB):
  - `class CategoricalNB`: `__init__(self, n_classes: int, n_bins: Sequence[int], alpha: float = 1.0)`; `fit(self, X: Sequence[Sequence[int]], y: Sequence[int]) -> "CategoricalNB"`; `predict_proba(self, x: Sequence[int]) -> list[float]` (length `n_classes`, sums to 1).
  - `yard_class(yards: int) -> int` (`min(max(yards, 0) // 10, 10)`); `catch_class(catches: int) -> int` (`min(max(catches, 0), 8)`).
  - `at_least(proba: Sequence[float], k: int) -> float` (sum of `proba[k:]`).
  - `percentile(values: Sequence[float], q: float) -> float`; `quantile_edges(values: Sequence[float], k: int) -> list[float]` (`k-1` cut points); `bin_index(value: float, edges: Sequence[float]) -> int` (0..k-1).

- [ ] **Step 1: Failing tests:** `test_class_functions_top_code` (`yard_class(0)==0`, `yard_class(99)==9`, `yard_class(100)==10`, `yard_class(170)==10`; `catch_class(8)==8`, `catch_class(12)==8`, `catch_class(-1)==0`); `test_predict_proba_sums_to_one_and_follows_data` (feature bin 0 always class 0, bin 1 always class 2: `predict_proba((1,))` has argmax 2 and sums to 1.0 +- 1e-9); `test_unseen_combination_is_smoothed` (no zero probabilities with alpha 1.0); `test_at_least_is_monotone` (non-increasing in `k`, `at_least(p, 0) == 1.0`); `test_quantile_edges_and_bin_index` (tertiles of `range(9)` give two edges; boundary values land in documented bins; a value above the max returns the last bin).
- [ ] **Step 2:** Run; expect FAIL (module missing).
- [ ] **Step 3:** Implement the signatures above (class prior and per-feature conditional counts with Laplace smoothing, log-space posterior, normalized).
- [ ] **Step 4:** Tests pass.
- [ ] **Step 5: Commit** `feat(ml): categorical naive bayes and binning helpers`.

### Task 3: Leakage-free dataset

**Files:**
- Create: `backend/app/analytics/receiving_floor.py` (dataset part)
- Test: `backend/tests/test_receiving_floor.py`

**Interfaces:**
- Consumes: `Player.rookie_year` (Task 1); `_aggregate_pass_zones(plays, is_defense, player_names)`, `calculate_favorability(off_epa, off_succ, def_allowed_epa, def_allowed_succ, off_vol, def_vol)` and `PASS_ZONES` from `app/analytics/heatmap.py`.
- Produces:
  - `@dataclass(frozen=True) class Example`: `player_id: str, name: str, team: str, opponent: str, game_id: str, season: int, week: int, edge: float, recent_yards: tuple[int, ...], yards: int | None, catches: int | None` (`recent_yards` = up to the last 5 qualifying-window game yards, oldest first; `yards`/`catches` are `None` for an upcoming game).
  - `build_examples(session: Session, seasons: Sequence[int]) -> list[Example]` (completed `reg` games only).
  - `build_upcoming(session: Session, season: int) -> list[Example]` (receivers in the earliest week that still has `scheduled` regular-season games, one per receiver, outcomes `None`).

- [ ] **Step 1: Failing tests** (seed an in-memory DB with `conftest` fixtures: teams, games across weeks, players, `PlayerGameStat`, `SnapCount`, pass `Play` rows with `pass_location`, `pass_depth`, `receiver_id`, `epa`, `complete_pass`):
  - `test_qualification_uses_only_previous_games`: prior four games at 1.00 share but 0.50 in the target game still qualifies; prior average 0.80 does not.
  - `test_needs_four_prior_games`: three prior games gives no example.
  - `test_rookie_excluded_only_in_rookie_season`: `rookie_year == season` excluded; same player next season included.
  - `test_wr_te_only`: an RB with 100% snaps yields nothing.
  - `test_edge_ignores_later_games`: changing plays in a game after the target does not change the example's `edge`.
  - `test_defense_with_two_prior_games_is_withheld`: no example; with three, one example.
  - `test_empty_zone_scores_zero`: a defense with no pass plays in a zone yields a finite edge.
  - `test_receiver_without_zone_targets_uses_uniform_weights`.
  - `test_ambiguous_name_skipped`: two same-named players on one team in a game produce no example for that game.
  - `test_traded_player_window_follows_player`: games on the old team count toward the window; `team`/`opponent` are the current ones.
  - `test_huge_games_are_kept_raw`: a 170-yard game appears in `Example.yards` unchanged (capping happens in Task 4).
  - `test_build_upcoming_returns_no_outcomes_and_empty_when_none_scheduled`.
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Implement. Approach: one query loads the relevant stats rows (stats joined to players and snap counts by player name + team + game; drop ambiguous name joins) and one query loads reg-season pass plays with only the columns `_aggregate_pass_zones` needs (`load_only`); index plays by (season, team as offense, week) and (season, team as defense, week); for each target game take each side's previous 4 games' plays, call `_aggregate_pass_zones`, call `calculate_favorability` per zone, then weight by the receiver's target share over his previous 8 games (uniform if none).
- [ ] **Step 4:** Tests pass; a quick timing check on the real DB (`build_examples(session, [2021..2025])` returns in under 60 seconds and about 2,000-4,000 examples) is recorded in the task report.
- [ ] **Step 5: Commit** `feat(analytics): leakage-free receiving examples with as-of matchup edge`.

### Task 4: Model, calibration and backtest

**Files:**
- Modify: `backend/app/analytics/receiving_floor.py`
- Test: `backend/tests/test_receiving_floor.py`

**Interfaces:**
- Consumes: `Example`, `build_examples` (Task 3); `CategoricalNB`, `yard_class`, `catch_class`, `at_least`, `percentile`, `quantile_edges`, `bin_index` (Task 2).
- Produces:
  - `@dataclass class FloorModel`: `form_cap: float, edge_edges: list[float], form_edges: list[float], yards_nb: CategoricalNB, catches_nb: CategoricalNB`.
  - `form_value(recent_yards: Sequence[int], cap: float) -> float`.
  - `fit_model(train: Sequence[Example]) -> FloorModel`.
  - `@dataclass class Prediction`: `yard_probs: dict[int, float]` (keys 10..100), `catch_probs: dict[int, float]` (keys 2..8).
  - `predict(model: FloorModel, ex: Example) -> Prediction`.
  - `safe_floor(yard_probs: dict[int, float], cutoff: float) -> int | None`.
  - `tune_cutoff(scored: Sequence[tuple[dict[int, float], int]], target: float = 0.90, ladder: Sequence[float] = (0.90, 0.93, 0.95, 0.97)) -> float | None` (`scored` = predicted yard probs and actual yards; first ladder value whose floors hit >= target on the games that have a floor; `None` if none).
  - `backtest(examples: Sequence[Example]) -> dict` with a list `windows`; each has `test_season, games, cutoff, floor_games, floor_hit_rate, calibration` (list of `{low, high, n, predicted, actual}` for yards probabilities in 0.1 buckets, and the same for catches).

- [ ] **Step 1: Failing tests:** `test_form_value_caps_outliers` (`form_value((20, 25, 30, 35, 300), cap=60)` is the median of the capped last four; with four games it is the capped mean); `test_170_yard_game_trains_without_error_and_probs_valid` (probabilities in [0,1], non-increasing across thresholds); `test_safe_floor_picks_largest_passing_threshold_and_none_when_absent`; `test_tune_cutoff_returns_first_value_meeting_target_else_none`; `test_backtest_windows_never_share_seasons` (assert train, tune and test season sets are disjoint and ordered); `test_backtest_with_no_examples_returns_empty_windows_not_error`; `test_edge_helps_when_data_says_so` (synthetic examples where soft edges give more yards: `P(>=T)` is higher for the soft bin).
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Implement. `fit_model`: cap = `percentile` 95 of all training `yards`; tertile edges on `edge`; quartile edges on `form_value` of training rows; features `(edge_bin, form_bin)`; two `CategoricalNB`s on `yard_class` / `catch_class`. `backtest`: for each of the two windows in Global Constraints, fit on the train seasons, `tune_cutoff` on the tune season, report on the test season using that cutoff (no re-tuning).
- [ ] **Step 4:** Tests pass.
- [ ] **Step 5: Commit** `feat(analytics): naive bayes receiving floor with walk-forward backtest`.

### Task 5: Report and endpoints

**Files:**
- Modify: `backend/app/analytics/receiving_floor.py`, `backend/app/api/routes.py`
- Test: `backend/tests/test_api.py` (and `test_receiving_floor.py`)

**Interfaces:**
- Consumes: Tasks 3-4.
- Produces: `receiving_floor_report(session: Session, season: int, phase: str) -> dict` returning `{"season", "phase", "cutoff": float | None, "safe": bool, "games": [{"game_id", "week", "home", "away", "receivers": [{"player_id", "name", "team", "opponent", "edge_bin": "tough"|"neutral"|"soft", "floor": int | None, "yard_probs": {...}, "catch_probs": {...}}]}], "note": str}` (`note` = the confirm-active-status text). Routes: `GET /modeling/receiving-floor?season&phase` (report, cached via `league_cache.get_or_set(("receiving_floor", season, phase), fn, ttl=3600)`) and `GET /modeling/receiving-floor/backtest` (the `backtest(...)` dict). Both send `Cache-Control: public, max-age=300`. The live cutoff is tuned on 2025 with the model trained on seasons before 2025; if `phase != "reg"` return an empty `games` list.

- [ ] **Step 1: Failing tests:** `test_receiving_floor_endpoint_empty_when_nothing_scheduled` (200, `games == []`, `note` present); `test_receiving_floor_endpoint_shape` (seed enough history; assert keys, thresholds 10..100 and 2..8, probabilities non-increasing, `Cache-Control == "public, max-age=300"`); `test_backtest_endpoint_returns_windows_list`; `test_safe_label_false_when_latest_test_below_target` (monkeypatch `backtest` to return a 0.85 hit rate: `safe is False`).
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement the report and both routes (route style as `/heatmap/matchup`). **Step 4:** Tests and full suite pass. **Step 5: Commit** `feat(api): receiving floor and backtest endpoints`.

### Task 6: Data modeling page

**Files:**
- Create: `frontend/src/pages/DataModelingPage.tsx`
- Modify: `frontend/src/api.ts`, `frontend/src/main.tsx`, `frontend/src/App.tsx`

**Interfaces:**
- Consumes: the Task 5 response shapes.
- Produces: types `ReceivingFloorReport`, `ReceivingFloorBacktest` and `api.receivingFloor(season, phase)`, `api.receivingFloorBacktest()` in `api.ts`; route `data-modeling`; nav link "Data modeling" after "Heat map".

- [ ] **Step 1:** Add the types and two API methods mirroring `heatmapUpcoming`. **Step 2:** Build the page with the existing season context (`useSeason`): per game a section, per receiver a row showing name, team vs opponent, edge bin, floor (with a "Safe" or "Not verified" label), and a compact row of chances for 10+ through 100+ yards and 2+ through 8+ catches; below, the backtest panel (per test season: games, cutoff, realized floor hit rate, calibration table). Show the `note` text prominently. Loading, error and empty states ("No upcoming games with qualifying receivers"). Reuse the existing CSS classes (`table.data`, `.note`, `.loading`, `.error-box`); no new dependency. **Step 3:** Add the route and nav link. **Step 4:** `npm run lint` shows 0 errors and `npm run build` passes; check the page in a browser against the local backend at 1280 and 390 widths (state plainly if no browser is available). **Step 5: Commit** `feat(frontend): data modeling tab`.

### Task 7: Docs and rollout notes

**Files:** Modify `deploy/README.md`.

- [ ] **Step 1:** Add a short section: after deploy the migration adds `players.rookie_year`; run `python -m app.cli sync-rookies 2021 2026` once as a Cloud Run job (command shape as the seed job in the README) before the tab shows data; the daily refresh keeps it current through `backfill_season`. **Step 2:** Run the full backend suite, lint and build once more; record counts. **Step 3: Commit** `docs(deploy): rookie year backfill for the data modeling tab`.

---

## Self-Review
- **Spec coverage:** nav tab and per-receiver chances and floor (Tasks 5-6); backtest panel and honesty rule (Tasks 4-6); rookies via ingest (Task 1); 85% snap rule, WR/TE, leakage rules, edge as of game, early-season withholding (Task 3); outlier handling (Tasks 2-4); calibration split and "not verified" (Tasks 4-5); no injury feed with a visible note (Tasks 5-6); migration and rollout (Tasks 1, 7). The `before_week` item is a recorded deviation.
- **Types:** `Example`, `FloorModel`, `Prediction`, `safe_floor`, `tune_cutoff` and `backtest` are defined in Tasks 3-4 and used with the same names in Task 5.
- **Open risks for the executor:** real nflverse roster column names (Task 1), Task 3 speed on the full dataset, and the thin sample, which may leave the live floor labeled "not verified".
