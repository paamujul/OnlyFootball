# Data modeling II (top-3 receivers, 2026 only) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Data modeling II" tab: the first tab's Naive Bayes floor and chance-of-clearing numbers, for each team's top 3 receivers, trained and tested on 2026 games only.

**Architecture:** Reuse the first tab's `_Index`, `Example`, `fit_model`, `predict` and `safe_floor`. A new dataset module ranks receivers by targets over the team's previous 4 games (no snap data); a new model module validates walk-forward by week inside 2026; one new endpoint returns the report with its backtest embedded; a new page reuses shared table parts.

**Tech Stack:** Python/FastAPI/SQLAlchemy/pytest (backend), React 19 + TypeScript + Vite (frontend).

**Spec:** `docs/superpowers/specs/2026-11-22-receiving-floor-ii-design.md` (also read `docs/superpowers/specs/2026-11-21-receiving-floor-design.md`). All paths below are under `Analytics/playbook/`. Branch: `data-modeling`.

## Global Constraints
- 2026 games only: no earlier season in ranking, features, training, tuning or testing.
- Top 3 receivers per team, ranked by targets over the team's previous 4 games, as of each game. WR/TE only, rookies excluded and they do not occupy a slot. No snap data or snap rule.
- A game needs 3 prior games for the team and 3 for the receiver, so weeks 1 to 3 are empty.
- Model, features, capping, top-coding and cutoff ladder `(0.90, 0.93, 0.95, 0.97)` are the first tab's, unchanged.
- Walk-forward in 2026: train on early weeks, tune the cutoff on the next 3 weeks, report on the latest 3 completed weeks. Live model fits all completed 2026 games.
- "safe" needs a tuned cutoff, hit rate >= 0.90 and at least 30 floor games (`MIN_FLOOR_GAMES`) in the test window; otherwise "not verified". The page says the evidence is one season.
- No leakage: nothing from the target game or later in rankings, features or tuning.
- No injuries, odds or parlay builder. Keep the "confirm the player is active" note.
- Commits are authored by the user alone: no Co-Authored-By trailer and no "Generated with Claude Code" line.
- The first tab must behave identically; its tests must keep passing.

## Review Focus
1. Leakage in the rank: the game's own targets, or later games, must never change a receiver's slot (Task 2 test).
2. The `targets` column may be 0 or missing on some 2026 rows (ESPN-sourced); ranking must not crash or promote such players. Task 2 runs a real-data check.
3. A team with fewer than 3 eligible receivers shows only those; a rookie or RB never takes a slot (Task 2 tests).
4. No 2026 data, or fewer than 8 weeks of examples: an empty or "not verified" report, never an error (Tasks 3 and 4 tests).
5. A thin test window (under 30 floor games) must read "not verified" even if its hit rate is 100% (Task 4 test).

## File Structure
- Modify `backend/app/analytics/receiving_floor.py`: `Example.slot`, `_Index.targets`, `_Index.example_from`, `_next_week`.
- Modify `backend/app/analytics/receiving_floor_model.py`: `form_value` minimum 3; extract `evaluate_window`.
- Create `backend/app/analytics/receiving_floor_ii.py`: top-3 dataset.
- Create `backend/app/analytics/receiving_floor_ii_model.py`: weekly walk-forward and report.
- Modify `backend/app/api/routes.py`: one endpoint.
- Create tests: `backend/tests/test_receiving_floor_ii.py`; extend `test_receiving_floor.py`, `test_api.py`.
- Create `frontend/src/components/FloorParts.tsx`; modify `frontend/src/pages/DataModelingPage.tsx`; create `frontend/src/pages/DataModelingIIPage.tsx`; modify `frontend/src/api.ts`, `frontend/src/main.tsx`, `frontend/src/App.tsx`.

---

### Task 1: Dataset plumbing in the first tab's module

**Files:** Modify `backend/app/analytics/receiving_floor.py`, `backend/app/analytics/receiving_floor_model.py`; Test `backend/tests/test_receiving_floor.py`, `backend/tests/test_receiving_floor_model.py` (or wherever `form_value` is tested).

**Interfaces:**
- Produces: `Example.slot: int | None = None` (last field, default None, so existing constructors still work); `_Index.targets: dict[tuple[str, str], int]` keyed `(game_id, canonical player id)`, zero for synthesized zero-stat rows; `_Index.example_from(pid: str, game: Game, team: str, yards: int | None, catches: int | None, prev: list[_Played], slot: int | None = None) -> Example | None` (the body of `example` after its qualification check; returns None when zone scores are withheld; `example` calls it); module function `_next_week(session: Session, season: int) -> int | None` (the next-week selection currently inline in `build_upcoming`, which now calls it); `form_value` accepts 3 or more games (mean of capped when fewer than 5), still raises `ValueError` for fewer than 3.

- [ ] **Step 1: Write failing tests:** `test_index_records_targets_per_player_game` (seed a stat row with targets=7; `idx.targets[(gid, pid)] == 7`; a synthesized zero-stat row has 0); `test_example_has_slot_none_by_default`; `test_form_value_accepts_three_games` (`form_value([10, 20, 30], 100.0) == 20.0`) and `test_form_value_rejects_two_games` (`ValueError`). Extend the test `_stat` helper with a `targets=0` keyword.
- [ ] **Step 2: Run** `cd backend && pytest tests/test_receiving_floor.py tests/test_receiving_floor_model.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the interfaces above. Select `PlayerGameStat.targets` in the existing stat-row query and fill `targets`. Pure refactor otherwise; no behavior change for the first tab.
- [ ] **Step 4: Run** the full backend suite `cd backend && pytest -q`. Expected: all pass (233 plus the new ones).
- [ ] **Step 5: Commit:** `git add backend && git commit -m "refactor(floor): expose targets, slot and example_from for top-3 dataset"`.

---

### Task 2: Top-3 dataset

**Files:** Create `backend/app/analytics/receiving_floor_ii.py`; Test `backend/tests/test_receiving_floor_ii.py` (own small helpers modeled on `_game`, `_stat`, `_pass` in `test_receiving_floor.py`; all games in season 2026).

**Interfaces:**
- Consumes: `_Index(session, season, season)`, `idx.stats`, `idx.targets`, `idx.players`, `idx.games`, `idx.team_games`, `idx._prior_team_games(season, team, week)`, `idx.ambiguous`, `idx.is_receiver(pid, season)`, `idx.example_from`, `_next_week`, `_Played`.
- Produces: constants `SEASON = 2026`, `TOP_N = 3`, `RANK_GAMES = 4`, `MIN_PLAYER_GAMES = 3`; `build_examples_ii(session: Session, season: int = SEASON) -> list[Example]` (one example per top-3 receiver per completed regular-season game, `slot` 1 to 3, sorted by `(week, game_id, team, slot)`); `build_upcoming_ii(session: Session, season: int = SEASON) -> list[Example]` (yards and catches None).

- [ ] **Step 1: Write failing tests**, each seeding 2026 games, stat rows with targets and at least 3 prior team games with pass plays so the edge exists:
  - `test_top3_ranked_by_targets_over_previous_four_team_games`: five WRs, targets over the previous 4 games decide slots 1 to 3; slot values are 1, 2, 3.
  - `test_rank_ignores_the_game_itself_and_later_games`: changing the target game's own targets and a later game's targets leaves the slots and edge unchanged.
  - `test_ties_broken_by_yards_then_player_id`.
  - `test_fewer_than_three_eligible_returns_only_those`.
  - `test_rookie_does_not_take_a_slot` and `test_rb_and_te_rules` (RB never ranked; a TE can be).
  - `test_player_needs_three_prior_games` and `test_team_with_two_prior_games_is_withheld`.
  - `test_traded_player_targets_count_only_with_that_team`.
  - `test_other_seasons_are_ignored` (2025 rows change nothing).
  - `test_build_upcoming_ii_uses_next_week_has_slots_and_no_outcomes`, `test_upcoming_requires_a_row_in_the_teams_latest_game`, `test_upcoming_empty_when_nothing_scheduled`.
- [ ] **Step 2: Run** `cd backend && pytest tests/test_receiving_floor_ii.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the two functions. Per player, build a sorted list of `_Played((season, week), game_id, 0.0, yards)` from `idx.stats` (any stat row, real or synthesized counts as a played game; yards from the row). For a game and team, rank eligible WR/TE (`idx.is_receiver`) by summing `idx.targets` over `idx._prior_team_games(...)` games, counting only rows whose team equals that team; order by `(-targets, -yards, player_id)`; take `TOP_N`; skip players with fewer than `MIN_PLAYER_GAMES` earlier games or in `idx.ambiguous`; build each example with `idx.example_from(..., prev=<his earlier games>, slot=k)`. `recent_yards` keeps the last 5. For upcoming, candidates must have a stat row in the team's latest completed game; ranking is as of the next week.
- [ ] **Step 4: Run** the new tests and the full suite. Expected: all pass.
- [ ] **Step 5: Real-data check.** On the local DB run `python -c` (from `backend/`) that calls `build_examples_ii` with a session and prints example count, distinct weeks, and the share of 2026 final-game stat rows with `targets > 0`. Expected: examples for weeks 4 to the latest final week; targets present. If the targets column is mostly 0, stop and report as BLOCKED with the numbers.
- [ ] **Step 6: Commit:** `git add backend && git commit -m "feat(floor-ii): top-3 receiver dataset for 2026"`.

---

### Task 3: Weekly walk-forward split

**Files:** Modify `backend/app/analytics/receiving_floor_model.py`; Create `backend/app/analytics/receiving_floor_ii_model.py`; Test `backend/tests/test_receiving_floor_ii.py`.

**Interfaces:**
- Produces in `receiving_floor_model.py`: `evaluate_window(train: Sequence[Example], tune: Sequence[Example], test: Sequence[Example]) -> dict` returning the existing window fields except the season labels: `games, tuned, cutoff, floor_cutoff_used, floor_games, floor_hit_rate, calibration`; `_run_window` is rewritten to add its season labels to `evaluate_window`'s result (output identical to today).
- Produces in `receiving_floor_ii_model.py`: `TEST_WEEKS = 3`, `TUNE_WEEKS = 3`, `MIN_TRAIN_EXAMPLES = 100` (my call: below this the window is skipped and the page says not verified); `backtest_weeks(examples: Sequence[Example]) -> dict | None`: over labelled examples (yards and catches present) take distinct weeks; test = last `TEST_WEEKS`, tune = the `TUNE_WEEKS` before, train = all earlier; return `evaluate_window(...)` plus `train_weeks`, `tune_weeks`, `test_weeks` (sorted int lists); None if any set is empty or train has fewer than `MIN_TRAIN_EXAMPLES`.

- [ ] **Step 1: Write failing tests:** `test_backtest_weeks_splits_by_week_without_overlap` (synthetic examples over weeks 4 to 11: test weeks `[9, 10, 11]`, tune `[6, 7, 8]`, train `[4, 5]`, no example in two sets); `test_backtest_weeks_none_when_too_few_weeks`; `test_backtest_weeks_none_when_train_too_small`; `test_backtest_weeks_ignores_unlabelled_rows`. First-tab `test_receiving_floor_model.py` stays green unchanged.
- [ ] **Step 2: Run** the new tests. Expected: FAIL.
- [ ] **Step 3: Implement** both pieces.
- [ ] **Step 4: Run** `cd backend && pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit:** `git add backend && git commit -m "feat(floor-ii): weekly walk-forward window"`.

---

### Task 4: Report and endpoint

**Files:** Modify `backend/app/analytics/receiving_floor_ii_model.py`, `backend/app/api/routes.py`; Test `backend/tests/test_receiving_floor_ii.py`, `backend/tests/test_api.py`.

**Interfaces:**
- Consumes: `build_examples_ii`, `build_upcoming_ii`, `backtest_weeks`, `fit_model`, `predict`, `safe_floor`, `edge_label`, `CUTOFF_LADDER`, `TARGET_HIT_RATE`, `MIN_FLOOR_GAMES`, `ACTIVE_NOTE`, `_floor_cache`.
- Produces: `receiving_floor_ii_report(session: Session) -> dict` with keys `season` (2026), `cutoff`, `cutoff_used`, `cutoff_source` ("tuned"|"default"), `safe`, `verified_hit_rate`, `verified_floor_games`, `backtest` (the window dict or None), `games` (each `{game_id, week, home, away, receivers}` with receivers `{player_id, name, team, opponent, slot, edge_bin, floor, yard_probs, catch_probs}` sorted by team then slot), `note`. Cached in `_floor_cache` under `("rf2_examples",)` and `("rf2_report",)`. Live model fits all labelled 2026 examples; live cutoff is the window's tuned cutoff, else the ladder's first value with source "default". `safe` = window exists, tuned, rate >= 0.90, floor_games >= 30. Route `GET /api/modeling/receiving-floor-ii` (no parameters), header `Cache-Control: public, max-age=300`.

- [ ] **Step 1: Write failing tests:** `test_report_empty_without_2026_data` (empty games, safe False, no error); `test_report_safe_false_when_window_missing`; `test_thin_window_is_not_verified_even_at_100_percent` (monkeypatch `backtest_weeks` to return a tuned window with rate 1.0 and `floor_games` 29: `safe` False; with 30: True); `test_report_receivers_carry_slot_and_floor_none_allowed`; API test: `GET /api/modeling/receiving-floor-ii` returns 200 with `season == 2026` and the Cache-Control header.
- [ ] **Step 2: Run** the new tests. Expected: FAIL.
- [ ] **Step 3: Implement** the report and the route (import it next to the existing modeling imports).
- [ ] **Step 4: Run** `cd backend && pytest -q` and `ruff` or the repo's lint command if configured. Expected: pass.
- [ ] **Step 5: Real-data run** on the local DB: print `safe`, cutoff, window sizes, `floor_games`, `floor_hit_rate`, game and receiver counts. Report the numbers in the task report, do not tune anything to them.
- [ ] **Step 6: Commit:** `git add backend && git commit -m "feat(floor-ii): report and endpoint"`.

---

### Task 5: Extract shared table parts (behavior-preserving)

**Files:** Create `frontend/src/components/FloorParts.tsx`; Modify `frontend/src/pages/DataModelingPage.tsx`.

**Interfaces:** Produces named exports `YARDS`, `CATCHES`, `pct`, `pctFloor`, `friendlyError`, `Cell`, `Row` (props `{ r: ReceivingFloorReceiver; mode: 'yards' | 'catches' }`), `Calibration` (props `{ title: string; rows: CalibrationBucket[] }`), moved verbatim from `DataModelingPage.tsx`. `ReceivingFloorReceiver` gains optional `slot?: number` in `frontend/src/api.ts`; when `r.slot` is set `Row` shows it as a small `#1` prefix before the name, otherwise renders exactly as before.

- [ ] **Step 1: Move** the helpers and import them in `DataModelingPage.tsx`; no other change to that page.
- [ ] **Step 2: Verify** `cd frontend && npm run lint && npm run build`. Expected: 0 errors (existing warnings only), build passes. Open `/data-modeling` in the browser and confirm it renders as before.
- [ ] **Step 3: Commit:** `git add frontend && git commit -m "refactor(frontend): share floor table parts"`.

---

### Task 6: Data modeling II page

**Files:** Create `frontend/src/pages/DataModelingIIPage.tsx`; Modify `frontend/src/api.ts`, `frontend/src/main.tsx`, `frontend/src/App.tsx`.

**Interfaces:** Consumes Task 4's response shape and Task 5's parts. Produces `ReceivingFloorIIReport` and `IIBacktestWindow` types (`train_weeks`, `tune_weeks`, `test_weeks`: `number[]`, plus the first tab's window fields without season labels); `api.receivingFloorII()` (GET `/api/modeling/receiving-floor-ii`, same 60 s cold-request option as the first tab); route path `data-modeling-ii`; a nav link "Data modeling II" after "Data modeling".

- [ ] **Step 1: Implement the page** mirroring `DataModelingPage` (Yards/Catches toggle, per-game tables with a slot prefix, "How it tested" with the two calibration tables). Copy rules: status says what was tested ("Tested on weeks 9 to 11 of 2026: N receiver-games got a floor and X% held") and, always, "This rests on one season of data"; not-verified text explains why (hit rate under 90%, under 30 floor games, untuned cutoff, or no window yet); empty state reads "Predictions begin in Week 4, once both teams have three prior games. Each team's top 3 receivers by recent targets appear here." The page subtitle must not mention snaps. Keep the active-player note. No percentage shown as 0% or 100% (use the first tab's `pct` helpers).
- [ ] **Step 2: Verify** `cd frontend && npm run lint && npm run build`: 0 errors. With the backend running, open `/data-modeling-ii` at 1440 and 390 widths and confirm the status line, slot prefixes, toggle and tables render; hard-reload to bypass the browser cache.
- [ ] **Step 3: Final checks** for the branch: `cd backend && pytest -q`, lint, build; confirm `git log --format=%B <base>..HEAD | grep -ci "claude\|co-authored"` prints 0.
- [ ] **Step 4: Commit:** `git add frontend && git commit -m "feat(frontend): data modeling II tab"`.
