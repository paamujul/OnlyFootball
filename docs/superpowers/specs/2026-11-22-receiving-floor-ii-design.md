# Design: "Data modeling II" tab, top-3 receivers, 2026 only (Naive Bayes)

Date: 2026-11-22. Status: approved by the user. All paths are under `Analytics/playbook/`.
Builds on `docs/superpowers/specs/2026-11-21-receiving-floor-design.md` (the first tab). It ships after, or together with, the `data-modeling` branch.

## Intent and why
The user builds parlays. Same output as the first tab: per receiver, the chance of clearing each yardage and catch number, plus a safe floor. The difference: only 2026 data, and the receivers are each team's top 3 instead of 85%-snap players.

## Goals
1. New nav tab **Data modeling II** next to Data modeling.
2. For the upcoming week, every top-3 receiver of both teams: P(yards >= T) for T = 10..100, P(catches >= k) for k = 2..8, and the safe floor, plus the receiver's top-3 slot.
3. A how-it-tested panel with walk-forward results inside 2026.

## Non-goals
- No injuries, odds, line comparison or parlay builder.
- No earlier seasons in training or testing.
- No snap-share rule (the user explicitly dropped it).

## Anti-goals
- Showing "safe" when the 2026 test window does not support it.
- Leakage: any game on or after the target game in rankings, features or tuning.

## Decisions (user's, as approved)
- **Who counts:** top 3 receivers per team. My call on the definition: rank by targets over the team's previous 4 games, as of each game. Targets come from the play data if player stats lack them. Rookies stay excluded (my call). No snap data.
- **Data:** 2026 games only.
- **Model:** the first tab's categorical Naive Bayes, features (matchup-edge tier, form tier), capping and top-coding unchanged.
- **Validation:** walk-forward in 2026. Train on early weeks, tune the cutoff on the next 3 weeks, report on the latest 3 completed weeks (cutoff ladder as before). Live model fits all completed 2026 games.
- **Label:** "safe" needs at least 30 floor games in the test window and a hit rate of at least 90%, and a tuned cutoff. Otherwise "not verified". The page says the evidence is one season.
- **Warm-up:** a game needs 3 prior games for the team and the receiver, so weeks 1 to 3 are empty.

## Approaches
- **A (chosen):** reuse the first module's model and examples code, parameterized for 2026 and top-3 qualification. Least new code, same behavior across tabs.
- **B:** a separate copy of the module. Free to diverge, but every fix is made twice.

## Constraints and risks
- Thin data: roughly 770 examples from weeks 4 to 11, about 200 floor games in the test window. The 90% claim may fail honestly, and then the label says "not verified".
- Top-3 by targets can include low-yardage players, so floors may be lower than on the first tab.
- No injury data; the page keeps the "confirm the player is active" note.

## Left to the builder
Window sizes if fewer weeks exist, exact tier edges, route and function names, caching, layout details, test fixtures.
