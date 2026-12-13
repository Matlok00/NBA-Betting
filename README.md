# NBA EDGE ENGINE — Build 3.56

Mobile-friendly Streamlit analytics app with a multi-source validation layer.

## Important scope
This is a functional project foundation, not a fully validated betting model. It must not be presented as guaranteed profitable. It deliberately marks missing/unsupported feeds instead of inventing values.

## Implemented
- Dark, responsive Streamlit interface.
- ESPN scoreboard fetch for a selected date.
- NBA live scoreboard adapter for current UTC date, used as an independent schedule cross-check.
- NBA Stats player and team season tables via `nba_api`.
- Dynamic discovery of the latest official NBA injury-report PDF from the NBA injury index, with a bounded 15-minute CDN fallback and structured PDF table parsing.
- Multi-source schedule comparison with VERIFIED / CONFLICTING labels.
- CSV import for sportsbook lines and user/model projections.
- Edge, implied probability and simplified EV calculation.
- Basic historical MAE/RMSE/Bias metrics.
- Data-quality policy and provenance-aware architecture.

## Multi-source validation policy
1. Compare only the same entity, metric, definition, unit and time window.
2. Store source, retrieval timestamp and upstream lineage.
3. Independent sources must have genuinely independent upstream data. Two sites republishing the same feed do not count as two confirmations.
4. Categorical facts (e.g. OUT vs QUESTIONABLE) are not averaged.
5. Conflicts on availability, minutes or line invalidate dependent recommendations until reviewed.
6. A metric available from one source only is PARTIALLY VERIFIED, not VERIFIED.
7. Stale data is flagged and cannot silently remain current.

## Current limitations
- The NBA scoreboard live endpoint is current-date oriented. For a different date, the second schedule source is reported unavailable rather than compared incorrectly.
- Official injury-report parsing is conservative: only structured rows with recognised team/player/status are accepted. If PDF parsing or discovery fails, that source is UNAVAILABLE; ESPN remains separately visible. A player missing from a report is never assumed AVAILABLE.
- NBA Stats player/team tables currently have one provider; they are not falsely labelled cross-verified.
- Player passing/rebounding tracking, historical player-vs-defender matchup rows and Synergy team defensive play-type PPP are integrated as optional NBA Stats enrichments. They remain unavailable when the provider blocks access. Upcoming primary-defender assignment, drop/switch classification, lineup/on-off context and game-level historical tracking replay remain unavailable.
- Betclic/Superbet odds are not automatically retrieved. Use CSV import. Do not scrape accounts or bypass access controls.
- The normal-distribution probability calculation is an initial approximation, not calibrated per market.

## Build 2.2 — data foundation, matchup wiring, availability gate
- **Player identity matching** (`engine/players.py`): ESPN and NBA Stats use unrelated player IDs, so recent-form (L5/L10) data is now joined by normalised name + team (with unique-only fallbacks) and re-keyed onto ESPN IDs. Ambiguous or unmatched players are reported in the data-quality panel instead of guessed.
- **Pace and matchup are now actually applied**: team pace and opponent-allowed tables from NBA Stats are fetched and passed to the projection engine. Previously empty tables were passed, so both corrections were silently skipped.
- **Availability gate** (`engine/injuries.py`): ESPN injuries feed, normalised statuses. OUT / DOUBTFUL / QUESTIONABLE (and ESPN's ambiguous Day-To-Day, and unknown statuses) are excluded from recommendations and listed in a separate section. If the feed is down, availability is shown as NO DATA with a prominent warning — nobody is silently treated as healthy. Single source = PARTIALLY VERIFIED at best.
- Teammates listed OUT (with their season minutes) are shown as context. **Minutes are not yet redistributed automatically** — that needs validation first.
- Shared team ID / abbreviation normalisation in `engine/teams.py` (ESPN `WSH`/`UTAH`/`NO`… vs NBA Stats `WAS`/`UTA`/`NOP`…).

Still open: official NBA injury report PDF as a second source, minutes redistribution, tracking data (potential assists, rebound chances), distribution-based lines from game logs, ranking engine, backtesting.

## Run locally
Python 3.10+:
```bash
pip install -r requirements.txt
streamlit run app.py
```

## Tests
```bash
pip install -r requirements-dev.txt
pytest
```
Tests run offline on synthetic provider data (including an end-to-end smoke test of `app.py`). They verify logic, not the live ESPN / NBA Stats payloads.

## Free hosting
Deploy to Streamlit Community Cloud using GitHub:
1. Create a GitHub repository.
2. Upload all project files/folders.
3. On Streamlit Community Cloud, create an app from the repository and select `app.py`.
4. Deploy and open the URL on Android Chrome.
5. Chrome menu → Add to Home screen.

## CSV format for Betting Edge
Required columns:
`Player,Team,Opponent,Market,Side,Line,Odds,Projection,StdDev`

Optional:
`Data status`

Use decimal odds. Side must be OVER or UNDER. Projection and StdDev must be generated from a documented model or trusted source.


## Build 2.3 — projection engine v4
- Player production is projected per minute, then scaled by a blended minutes estimate (season / L10 / L5).
- Recent form is shrunk toward the season baseline. L5 and L10 overlap, so recent data has a capped combined weight rather than being treated as independent samples.
- PTS and 3PM use shot-volume and shooting-efficiency components when the required inputs exist; otherwise the engine falls back to the available per-minute rate.
- Team pace and opponent pace are compared with league pace. Opponent-allowed rates and the league defensive baseline are both pace-normalized before a conservative, capped matchup adjustment.
- Cards show one model fair-line reference (rounded projection), not simultaneous OVER and UNDER thresholds. This is not a sportsbook line. The engine cannot select a justified side or calculate betting value until an actual market line and odds are supplied.
- Volatility remains a clearly labelled proxy, not a calibrated probability. Tracking data (potential assists, rebound chances, matchup assignments), injury-driven minute redistribution and historical backtesting remain future work.


## Build 2.4 — bounded NBA Stats retrieval and coverage reporting
- NBA Stats calls now use at most two attempts with an 18-second timeout per attempt. The four form/team jobs run concurrently, so a failed provider call is bounded below the shared 45-second scan budget instead of continuing through three 60-second retries in the background.
- The UI identifies Build 2.4, reports the active source-adapter version, and distinguishes complete absence of recent form from partial L5/L10 coverage.
- Missing form remains missing: the engine does not fabricate recent averages. Season-only projections are explicitly warned as such.
- This change improves timeout discipline and observability; it does not guarantee that NBA Stats will accept requests from Streamlit Cloud. Provider availability must be confirmed by a fresh app run.


## Build 2.7 — ESPN game-log fallback for recent form
- NBA Stats remains the primary L5/L10 provider.
- If NBA Stats fails or does not match all slate players, the app requests ESPN Web API v3 athlete game logs for only the missing ESPN player IDs.
- The parser supports the documented ESPN game-log layout (labels + per-game events/stats), computes separate L5 and L10 per-game averages, parses FG/3PT/FT made-attempted values, and excludes DNP rows with zero minutes.
- NBA Stats rows take precedence; ESPN game logs fill only missing player IDs. No synthetic values are inserted.
- ESPN fallback requests run concurrently with bounded request timeouts and a 24-second shared wait. Diagnostics report requested, received, and timed-out player counts.
- Added parser regression tests for correct averages, made/attempted fields, and DNP exclusion.
- This is a second data path, not a guarantee of full coverage. Any remaining missing players stay explicitly without recent form.


Build 2.7: projekcje rynku bez sezonowej bazy są jawnie oznaczane jako `RECENT ONLY — NO SEASON BASELINE`, a wpływ ostatnich meczów jest raportowany jako 100%, nie jako pozorny blend sezonu i formy.

## Build 2.8 — separated health gate and recommendation readiness
- `NO DATA` from an unavailable injury feed now fails the health eligibility gate; it can no longer be silently treated as eligible.
- `Eligible` means only that the health-status filter passed. It is not a recommendation decision.
- Each projection gets a quality tier: recent-only, missing pace/matchup context, or contextual (tracking still unavailable).
- Each player/market gets a recommendation status. Unlisted injury status, incomplete model context, or OUT teammates whose minutes are not redistributed keep the row at `SHORTLIST ONLY`.
- `READY FOR BOOKMAKER LINE CHECK` is not a bet recommendation; actual sportsbook line, odds, and independent availability confirmation are still required.
- UI wording now makes clear that high projections are shortlist candidates, not picks.


## Build 2.9 — sample-size aware projections and game-log parsing
- ESPN game-log minutes support both decimal values and MM:SS strings, preventing valid games from being silently discarded when the provider returns clock-formatted minutes.
- Projection quality now considers the actual recent-game sample size. Recent-only markets with fewer than five games are marked INSUFFICIENT; season-only markets and small recent samples are separately identified.
- The number of games behind the recent sample is exposed in each market projection.
- No sample-size tier is interpreted as a betting probability or a guarantee of accuracy.


## Automated checks
GitHub Actions runs the offline pytest suite on pushes and pull requests (`.github/workflows/tests.yml`). A code change is not considered verified until the workflow reports success; absence of a run or status is not a passing test.


## Build 3.0 — Minutes & Rotation Engine
- Added a dedicated sample-aware minutes model (engine/minutes.py). Season minutes are the baseline; L10/L5 are blended as overlapping evidence, with recent influence capped at 45% and reduced for smaller samples.
- Exposes minute confidence, recent sample size, season sample size, L5/L10 gap, role trend signal and the exact blend weight on every market projection.
- Minutes confidence is descriptive, not a calibrated probability. Recent-only minutes are explicitly marked LIMITED; missing minutes remain NO DATA.
- Injury absences are connected to rotation context. The app reports absent teammates' known season MPG, observed player minute uplift versus season, and whether a clear recent minute uptick exists.
- No speculative redistribution: absent teammate MPG is not automatically added to another player's projection. The applied injury adjustment remains 0.0 until lineup/on-off evidence supports a defensible allocation. An observed uptick is not automatically attributed to an injury.
- UI shows minute confidence and rotation opportunity status; detailed model fields are available in the expanded card.
- `READY FOR BOOKMAKER LINE CHECK` now also requires high-confidence season + L10 minutes and a confirmed AVAILABLE/PROBABLE injury-feed status. Medium/low minute confidence stays SHORTLIST ONLY.
- Automated tests cover sample-aware blending, low-sample shrinkage, recent-only fallback, missing baselines and the no-fabricated-injury-adjustment rule.


## Build 3.1 — Injury Redistribution Engine (historical signals)
- Adds cached ESPN current-season player game-log collection with per-game event ID, date, opponent and minutes. Partial fetch coverage and timeouts are exposed in diagnostics.
- Adds `engine/rotation.py`: constructs team-game appearance history from current roster players. It only treats a teammate as active around a historical game when they appeared for the same team within the configured window before and after that game; team games with fewer than five observed player appearances are discarded.
- For a currently confirmed OUT teammate, compares each other player's minutes in historical team games where that teammate was active but did not appear versus games where both appeared.
- Requires at least 2 non-appearance samples and 5 presence samples. Historical effects are shrunk by sample size, capped at 6 minutes per player, and the total team uplift is capped at 75% of absent players' season minutes (maximum 20 minutes).
- Applies supported minute uplifts before calculating PTS/REB/AST/3PM projections, so all rate-based market projections respond to the updated minutes.
- Critical limitation: historical non-appearance does not reveal whether the player was injured, rested, suspended, or a DNP. The output is therefore PARTIALLY VERIFIED and is not a trained ML model. No uplift is applied when history is insufficient or the injury feed is unavailable.
- The model currently uses the current-season logs of the players on the current ESPN rosters. It does not yet include historical roster transactions, official archived injury reports, lineup/on-off splits, or multi-season training data.
- Added offline tests for ESPN gamelog parsing, historical absence/presence comparison, minimum sample thresholds, feed-unavailable safety and downstream projection recalculation.


## Build 3.2 — roster integrity and sample-aware projection quality
- A roster gate rejects blank ESPN IDs, duplicate player IDs, and players returned under teams outside the selected slate. It reports missing slate teams and dropped records rather than silently using them.
- Projection quality flags season samples below 10 games as LIMITED, even if a recent row exists. A large minutes sample alone cannot make a weak market baseline look fully contextual.
- These checks improve data integrity and labeling; they do not independently verify the live ESPN feed or validate model accuracy.


## Build 3.3 — expanded player props and always-visible diagnostics
- Added individual projections for **FGA, STL and BLK** when the source contains those player statistics. Missing values remain missing; markets without usable inputs are not fabricated.
- Added **PRA, PR and PA** as sums of their component projections. Composite rows are not assigned a standalone standard deviation or betting probability: composite distributions need their own historical backtest.
- Extended NBA Stats adapters to retain steals, blocks and opponent steals/blocks where the provider supplies them. The matchup adjustment remains bounded and is skipped when the corresponding opponent metric is unavailable.
- The diagnostic report is now displayed openly at the bottom of the page, rather than hidden in a collapsed expander. Its multiline code block has Streamlit's built-in copy control.
- Scan and projection runs reset previous diagnostic state so an error in a new run cannot be mixed with stale results from the prior slate.
- The app and projection API version are bumped to 3.3 / 11.

### Important interpretation
PRA / PR / PA are arithmetic sums of PTS / REB / AST projections. They are useful as reference projections, but they are not yet independently calibrated. FGA / STL / BLK are projected from per-minute production and projected minutes; they should be treated as limited when recent or season samples are small. No line, odds, hit probability or edge is invented by this build.


## Build 3.4 — dual-source injury verification
- Official NBA report discovery no longer uses hardcoded dated PDF URLs. It scrapes the NBA injury-report index, selects the newest report not later than the current US Eastern time, and falls back to a bounded 15-minute CDN filename search.
- The PDF parser extracts structured team/player/status/reason rows and normalises NBA's "Last, First" player names for matching with ESPN.
- ESPN and NBA official designations are reconciled by normalised player name + team. Matching statuses retain both source labels; disagreements become `CONFLICTING` and are excluded from recommendations until resolved.
- If one provider is unavailable, the other remains visible as `PARTIALLY VERIFIED`; a player's status from only one provider is shortlist-only. A player can reach the bookmaker line-check stage only when both providers report the same designation. Disagreements are excluded; if both providers are unavailable, availability is `NO DATA`. A missing row is never converted into AVAILABLE.
- UI diagnostics show the status of each provider and link to the exact official PDF used.
- Offline tests cover dynamic URL selection, future-report rejection, PDF table parsing, source agreement/conflict and outage handling.
- This build verifies designations from two sources; it does not yet backfill historical injury states or independently verify every player not listed in either feed.


## Build 3.5 — Shot & Points Opportunity Engine
- PTS is decomposed into projected 2-point makes, 3-point makes and free throws: **2 × 2PM + 3 × 3PM + FTM**.
- The model separately projects FGA, 2PA/2PM, 3PA/3PM and FTA/FTM from season + L10 + L5 per-minute rates, using the same sample-aware shrinkage policy as the other markets.
- The shot profile is accepted only when all six shooting inputs exist and the blended made/attempted relationships are internally coherent. Missing or contradictory inputs trigger a clearly labelled per-minute fallback; missing attempts are never treated as zero.
- PTS, 3PM and FGA now share the same shot-volume foundation, reducing inconsistencies between related market projections. Shooting percentages are derived from projected makes/attempts, not independently averaged percentages.
- The diagnostic fields expose projected shot components and the selected model path.
- This remains a deterministic projection layer, not a trained or backtested model. Opponent shot-profile/zone allowances, tracking data, player-level defensive assignments and calibrated distributions are not yet integrated. The existing opponent PTS allowance is only a conservative team-level proxy.


## Build 3.6 — resilient team-context retrieval
- NBA Stats team/player-recent requests now fail fast after one bounded attempt (8 seconds) instead of repeating long timeouts. The scan budget for the four parallel NBA Stats jobs is 12 seconds.
- When team pace or opponent-allowed data is incomplete, the app requests ESPN team-statistics endpoints for the slate teams as an independent fallback.
- The ESPN parser accepts only explicitly named metrics with a per-game/average value. Season totals, unknown fields and inferred values are rejected. If ESPN does not expose a required metric in the returned payload, that metric remains unavailable.
- NBA Stats values take precedence; ESPN fills only missing cells. The diagnostic report shows ESPN team-context coverage and exactly which metric names were recognised.
- Added offline parser tests for valid per-game values, rejection of season totals and missing-metric handling.
- Important: ESPN's team-statistics response schema can vary. This fallback must be confirmed against a live Streamlit run; passing offline tests proves parser behavior, not that ESPN currently supplies pace or opponent metrics.


## Build 3.7 — prop probability and value calculator
- Replaced the previous Gaussian-only probability calculation for every player-prop market with count distributions for individual count markets. A Poisson distribution is used when variance does not exceed the mean; an overdispersed negative-binomial distribution is used when variance is larger.
- Whole-number lines explicitly calculate push probability. Half-point lines have no push. Expected value accounts for push outcomes rather than treating every bet as win/loss.
- The calculator returns model win probability, conditional probability excluding pushes, fair odds, raw implied probability, edge in percentage points, expected value per unit and the distribution family.
- PRA / PR / PA remain a clearly labelled normal approximation because their components are correlated. They are not assigned an independent distribution by pretending PTS, REB and AST are independent.
- Added an in-app line/odds calculator. It uses the current player projection and requires the user to enter the actual bookmaker line and decimal odds; no bookmaker line or price is fabricated.
- The calculator refuses markets with no usable SD and labels all unvalidated volatility inputs as NOT CALIBRATED. The displayed EV and edge are exploratory, not a betting recommendation. Edge is measured against raw implied probability and does not remove bookmaker margin.
- Offline unit tests cover Poisson and negative-binomial selection, integer-line pushes, half-point lines, composite approximation labels, invalid inputs, expected-value accounting and sorting.
- This is a probability-calculation layer, not a proof of predictive edge. The current projection SD values are still proxies until a chronological out-of-sample calibration is completed on real historical game logs.


## Build 3.8 — chronological walk-forward validation
- ESPN player game-log parser now exposes per-game PTS, REB, AST, STL, BLK, FGA, FG3M, FG3A, FTM and FTA alongside minutes, event ID, date and opponent.
- Added an expanding-history walk-forward baseline. Each forecast uses only that player's games strictly earlier than the target date.
- PRA, PR and PA are built from paired game outcomes, preserving the observed within-game covariance rather than summing independent component variances.
- Volatility scaling uses only out-of-sample residuals from dates earlier than the target forecast. Same-date outcomes are added to calibration only after all forecasts for that date are complete.
- Reports N, MAE, RMSE, bias, 80%/90% interval coverage, mean predictive SD and calibration sample coverage by market.
- App provides a manual action to fetch current-season ESPN game logs and run the historical validation. Source timeouts and missing history remain explicit.
- Synthetic tests cover future-data leakage, same-date leakage, paired composite outcomes and prior-only calibration.
- This validates a historical baseline and interval scale. It does not establish bookmaker edge or expected betting profit.

## Build 3.9 — explainable matchup shortlist and bulk line comparison
- Adds a 10-candidate shortlist for eligible player markets, prioritizing minute confidence, projection quality, pace and opponent team-level matchup factors.
- Each candidate includes the exact model inputs/reasons used in its ranking and a directional matchup signal. This signal is not a bet recommendation.
- Adds a bulk editor for real bookmaker lines, odds and OVER/UNDER selection. The engine calculates win probability, push, fair odds, raw edge and EV for every completed row.
- Candidate shortlist excludes ineligible players and composite markets, for which a validated joint distribution is not yet available.
- No bookmaker lines/odds are invented or auto-filled. A missing line remains missing.
- All probability/EV outputs remain explicitly experimental until the OOS backtest supports calibrated volatility on real game-log data.


## Build 3.10 — empirical volatility and exports
- The walk-forward action now also computes per-player empirical SD from recent per-game ESPN logs for every supported market with at least eight observations.
- Composite PRA / PR / PA SD is computed from paired game totals, preserving covariance. The selected slate date is an exclusive cutoff, so same-day and future results cannot enter the current projection's volatility estimate.
- Empirical game-log SD replaces the fixed market-CV proxy only when sample coverage is sufficient. Otherwise the previous proxy remains and is still marked uncalibrated.
- This empirical SD is not the same as out-of-sample calibration of the contextual projection engine. Probability/EV labels remain NOT CALIBRATED.
- Composite probability calculations now include a continuity-corrected push bucket for whole-number lines; half-point lines have no push. Unsupported market names are rejected.
- Added CSV exports for full projections, bulk line comparisons and detailed walk-forward forecasts.


## Build 3.11 — optical tracking opportunities
- Added NBA Stats `LeagueDashPtStats` adapters for the `Passing` and `Rebounding` measure families, requested as per-game player data. These are separate from ESPN and remain unavailable if NBA Stats blocks the request.
- Passing data includes potential assists and passes made; rebounding data includes rebound chances, offensive/defensive chances and chance conversion where supplied.
- Passing and rebounding requests run independently under a bounded shared timeout. One family can still be used if the other fails; missing metrics are not imputed.
- NBA Stats player IDs are reconciled to ESPN roster IDs by unique name/team matching. Ambiguous matches remain unmatched.
- AST projections use potential-assist opportunities and the player's observed assist conversion; REB projections use rebound chances and observed conversion. Opportunity estimates are blended with the existing rate projection using a sample-size-dependent weight, capped at 50%, and require at least 10 tracking games.
- The UI and diagnostic report expose tracking coverage, opportunity counts, conversion rates, blend weight and source status.
- This is player-level opportunity context, not a defender assignment, play-type coverage, lineup/on-off model or proof of betting edge. No tracking-derived adjustment is applied when the feed, match or sample is missing.


## Build 3.12 — live-core walk-forward replay and tracking-aware shortlist
- Walk-forward predictions now replay the same live player-core logic: the sample-aware `project_minutes` function, season-shrunk L10/L5 per-minute rates and the shared shot-opportunity decomposition for PTS/3PM/FGA.
- Composite PRA/PR/PA forecasts sum the replayed component forecasts, while evaluation uses paired actual game outcomes.
- Duplicate player/event records are excluded rather than counted twice.
- Forecast rows identify the projection method and explicitly state that historical opponent matchup, injury status/rotation and optical tracking were not reconstructed. The backtest therefore validates the live player-only core, not the complete contextual engine.
- The shortlist now displays tracking status, sample games and blend weight; supported tracking evidence contributes a capped amount to the shortlist context score and appears in the explanation.
- Added parity tests comparing historical forecasts against the live projection core on the same prior-game data, plus duplicate-game rejection tests.


## Build 3.13 — direct defender matchups and Synergy defensive play types
- Added `LeagueSeasonMatchups` retrieval for both directions of every selected slate matchup. The adapter resolves NBA team IDs from the static NBA team index and returns offensive-player / defender pairs, matchup minutes, partial possessions and shot outcomes.
- The app shows each offensive player's highest-minute historical defender only after at least 8 matchup minutes and 10 partial possessions. This is a historical sample, not a prediction that the defender will guard the player in the upcoming game.
- Added Synergy play-type retrieval for player offense and team defense across pick-and-roll ball handler, pick-and-roll roll man, transition, spot-up and isolation.
- Player-specific play-type shares are weighted against opponent defensive PPP and a league baseline. The result requires at least three supported play types and minimum player/team possession samples.
- The resulting points-only factor is shrunk by 80% and capped at ±2%. It is a transparent contextual proxy, not a calibrated causal effect. It does not claim to identify drop, switch, hedge or blitz coverage.
- The user triggers advanced matchup retrieval separately from the main projection scan, so blocked optional feeds do not prevent basic projections from running.
- The candidate shortlist now displays historical defender, sample minutes/possessions, observed matchup shooting, Synergy play-type factor and exact play-type coverage.
- Diagnostics report matchup rows, source status, player matching coverage, Synergy status and the number of PTS projections adjusted.
- Offline tests cover endpoint parameter mapping, partial-source failures, direct defender sample gates, play-type weighted PPP, conservative adjustment, composite recalculation and app integration.


## Build 3.14 — ESPN team-context schema hardening
- Expanded the ESPN team-stat parser to recognise documented camelCase and snake_case per-game fields, including pace factor and defensive efficiency.
- The parser still rejects generic season totals and generic display values; only explicitly per-game/average values can populate team context.
- A successful HTTP response with an unrecognised schema is now reported as a schema error with observed metric labels, rather than silently appearing as zero received teams.
- The diagnostic report includes ESPN Team Context parsing errors so the live response can be diagnosed precisely.
- This build does not claim that ESPN currently provides all required pace/defensive fields. Live coverage must be confirmed from the next Streamlit diagnostic report.


## Build 3.15 — PBP Stats team-context backup
- Added a public PBP Stats API adapter for team and opponent pace-efficiency summaries.
- Source chain for team context is now NBA Stats → ESPN Team Statistics → PBP Stats. Each later provider fills only missing cells; valid upstream values retain precedence.
- Team pace is derived from PBP Stats seconds per possession (SPP): 1,440 / SPP for a 48-minute team pace.
- Defensive rating is derived from opponent points per possession (PPP) × 100. Opponent points allowed per game are derived from opponent PPP × the team's PBP pace. Values are range-checked and missing fields remain missing.
- The diagnostic report exposes PBP Stats status, coverage, errors, final team pace/defence coverage and any teams still missing context.
- PBP Stats is a separate API/data-processing path, but its data is derived from NBA play-by-play; it is not claimed as fully independent statistical ground truth. Its current-season live coverage must be confirmed from a Streamlit scan.
- BALLDONTLIE is not activated as a live adapter because its advanced endpoints require an API key/subscription; no credentials are assumed or fabricated.


## Build 3.16 — market-specific context quality
- Clarified projection quality: missing pace is now reported separately from missing market-specific opponent allowance.
- PBP Stats pace + opponent points efficiency can support the PTS matchup factor, but the pace-efficiency summary does not provide opponent rebounds, assists, threes, attempts, steals or blocks. Those markets remain explicitly unadjusted until a compatible opponent-stat feed is available.
- Diagnostic report now shows the number of projection-market rows with a matchup factor applied, pace data present, and market-specific matchup data missing.
- This is a reporting/quality-label correction; it does not manufacture missing defensive stats or change projection weights.


## Build 3.17 — expanded PBP Stats opponent defence
- Added a second PBP Stats adapter using the documented `get-totals/nba` endpoint with `Type=Opponent`.
- Parses provider opponent totals such as points, rebounds, assists, 2P/3P attempts and makes, steals, blocks, turnovers, offensive/defensive rebounds and free throws.
- Converts season totals to pace-equivalent per-game rates using opponent offensive possessions and the defending team's verified pace. Missing pace, possessions or unknown fields are never replaced with guesses.
- Derived FGA/FGM and shooting percentages are calculated only from explicit component totals.
- NBA Stats and ESPN retain precedence; PBP Stats fills missing opponent-market columns only.
- Diagnostics expose received teams, provider columns, recognised fields, resulting market columns, errors and per-market team coverage.
- PBP Stats is play-by-play-derived, not independent ground truth. The live schema and market coverage must be confirmed from the next Streamlit diagnostic report. Offline tests validate parser behavior against synthetic payloads, not the live endpoint.


## Build 3.18 — ESPN position-specific defensive profile
- The ESPN roster adapter now retains each player's explicit current roster position (PG/SG/SF/PF/C where recognised).
- Added a position-defense module that joins the existing ESPN historical player game logs to current roster positions and opponent teams.
- Player box-score stats are summed by opponent × position × game, then averaged across team-games. Supported markets: PTS, REB, AST, 3PM, FGA, STL and BLK.
- Each opponent/position profile includes team-games, player-games, distinct players, allowed rates and a same-sample position baseline.
- A profile is labelled SUFFICIENT SLATE SAMPLE only with at least five opponent team-games and three distinct players. Smaller samples remain visible as INSUFFICIENT SAMPLE.
- The UI adds a separate manual action to fetch historical logs for the current slate rosters and inspect position-specific defensive profiles. Fetch status, timeouts, profile coverage and errors are reported.
- Position context is attached to projection rows for inspection and CSV export, but **does not change projections or shortlist scores** in this build.
- Important scope limitation: the sample contains players on the current slate rosters only, not all 30 NBA teams. Historical logs are grouped using each player's current ESPN roster position, not a reconstructed position for each past game. It is therefore a directional, sample-limited context layer, not a complete league-wide Defense-vs-Position metric.
- Offline tests cover position normalization, game-level aggregation, minimum sample gates, projection attachment and the app workflow. They do not prove live ESPN endpoint availability or predictive value.


## Build 3.19 — archetype defense + synthetic 30-team validation corpus
- Added a player-archetype classifier using pre-cutoff per-game logs: primary creator, perimeter shooter, rim attacker, rebounder, rim protector and two-way wing. Classification requires at least five historical games and explicit required inputs; incomplete records remain UNKNOWN.
- Added opponent × archetype defensive profiles for PTS, REB, AST, 3PM, 3PA, FGA, FTA, STL and BLK. Metrics are reported as observed per-player-game rates, not team totals, because the current ESPN log fetch is limited to current-slate rosters.
- Added strict exclusive as_of_date filtering for role classification and opponent profiles. Logs on or after the selected slate date are excluded.
- Integrated position + archetype analysis into one manual app action. It reuses the same ESPN game-log fetch, displays separate sample coverage and errors, and attaches context columns to projections for inspection/export.
- No archetype or positional defensive factor changes the model projection or shortlist score yet. These signals need real-data coverage and out-of-sample validation first.
- Corrected the Build 3.18 position profile: it now reports observed per-player-game averages instead of summing only the subset of current-slate roster players and presenting that as full opponent team allowance.
- Added deterministic synthetic league corpus: 30 teams, 450 players, five role archetypes, 3,600 player-game rows and deliberate matchup signals (ATL vs rim protectors / primary creators). Both a generator and static CSV files are in tests/fixtures/; this is test-only data, never used in live app projections.
- Tests cover role classification, full-league synthetic coverage, injected signal detection, date leakage, missing-date rejection, minimum sample gates, per-player-game interpretation and app integration.


## Build 3.20 — opponent defense totals no longer depend on pace endpoint
- PBP Stats `get-totals` opponent data now uses the provider `GamesPlayed` field as the primary denominator: season totals divided by games played produce opponent allowed per game.
- This removes the dependency on the separate pace-summary endpoint for rebounds, assists, made threes, attempts, steals, blocks, turnovers, offensive/defensive rebounds and free-throw attempts.
- If `GamesPlayed` is absent, the adapter only uses the previous possessions × independently verified pace fallback; otherwise it returns no data rather than fabricating rates.
- Diagnostics report the normalization mode per team, provider fields recognized, output metrics and team coverage. Defensive rating is calculated from opponent points per offensive possession only when both inputs are present.
- Position/archetype profiles remain separate sampled player-game context and are not represented as full-team defensive allowance or used to change projections.
- Tests cover provider game-count normalization without pace, the verified-pace fallback, missing denominators and schema mismatch.

## Build 3.21 — tracking opportunity conversion hardening
- Potential-assist and rebound-chance projections now retain the observed opportunity volume, conversion rate, and an explicit conversion-stat source.
- If the tracking response omits made AST/REB, the conversion numerator falls back to the matched player's ESPN season per-game AST/REB. It does not silently drop valid opportunity data solely because the tracking endpoint omitted the made-stat column.
- Opportunity counts are projected per minute, then adjusted by the same pace and market-matchup factors as the player projection. The report exposes both context-adjusted chances and the resulting opportunity-based AST/REB estimate.
- Tracking contribution is shrunk and capped at 35% to limit sensitivity to a single provider feed. Missing or invalid tracking data leaves the base projection unchanged.
- This remains conditional on the NBA optical tracking endpoint returning data. It does not synthesize potential assists or rebound chances when that feed is blocked.


## Build 3.22 — Defensive Opportunity Shadow Engine
- Adds a separate role/position defensive adjustment using opponent × position and opponent × player-archetype factors.
- Each source is accepted only with at least 5 opponent team-games, 3 observed players and an explicit sufficient-sample status. Raw factors are bounded, shrunk toward neutral according to sample reliability, combined geometrically and capped at ±6%.
- Outputs a parallel `Role-adjusted shadow projection`, adjustment %, evidence sources and reliability. The primary projection, fair line, model probability and shortlist are not changed; this remains a shadow model until incremental walk-forward validation.
- Composite PRA/PR/PA shadow projections are sums of the corresponding component shadow projections.
- Position defense profiles now apply strict exclusive `GAME_DATE < slate_date` filtering, matching the archetype profile's no-future-data rule. If the date column is absent, the as-of profile is rejected rather than silently using potentially future rows.
- The model uses current ESPN roster positions applied to historical player logs and partial-roster samples; it is not full-team positional tracking or a causal defensive matchup measure.


## Build 3.23 — Full-team defensive profile
- Adds `engine/team_defense_profiles.py`, which transforms PBP Stats `Type=Opponent` totals into a full-team, market-by-market defensive profile.
- Requires provider `GamesPlayed` (minimum 10) and valid pace. Uses opponent possession pace where available, normalizes allowed rates to league pace, compares each defense with the league baseline and reports raw plus sample-shrunk factors.
- Covers points, rebounds, assists, 3PM/3PA, FGA, steals, blocks, turnovers, offensive/defensive rebounds, free throws, putback points and second-chance points when provider fields are available.
- App stores the raw PBP opponent-totals frame separately from merged team statistics so the provenance of this profile is not blurred by NBA Stats/ESPN fallback merges.
- New UI table can filter by defensive market and shows per-game allowance, pace-normalized allowance, league baseline, raw deviation, shrunk factor and sample reliability.
- **Critical scope:** PBP Stats season totals are a current-season snapshot without a verified historical as-of date. This profile is descriptive only, is not attached to the primary projection, is excluded from historical backtests, and cannot be treated as a historical matchup fact.


## Build 3.24 — Market-specific defensive ranking
- Adds opponent defensive rank and league percentile separately for each statistical market.
- The rank is ordered by opponent allowance (rank 1 allows the most); it is not a ranking of overall defensive quality.
- WEAKNESS/STRENGTH labels are emitted only when at least 20 teams have valid coverage for that market. Smaller samples are labelled AVERAGE / LIMITED LEAGUE COVERAGE.
- Ranking remains descriptive current-season snapshot data, not a historical as-of measure, projection input or backtest feature.


## Build 3.25 — Rolling historical matchup defense
- Adds `engine/rolling_defense.py`: opponent × player-archetype defensive profiles over each opponent's last N distinct games (default 10).
- Strictly excludes all game logs on/after the target slate date before role classification and matchup aggregation; reports excluded future rows and window start/end dates.
- Uses per-player-game rates aggregated by opponent-game and archetype, with league-relative factors, sample shrinkage, minimum 5 historical opponent-games and 3 observed players.
- Attaches recent market factors to projections as separate diagnostic columns only. Primary projection, fair line, model probability, shortlist ranking and historical backtests remain unchanged.
- Scope is explicit: current slate roster players only, not full-team totals. The window is the last N games present in the fetched sample; missing historical player logs can reduce coverage and must be inspected.


## Build 3.26 — Rolling defense baseline coverage gate
- Adds an explicit count of distinct opponent teams contributing to each archetype's rolling league comparison baseline.
- A matchup is marked `SUFFICIENT SAMPLE` only with at least five distinct opponent games, three observed players, and eight distinct opponents in the archetype baseline.
- Separates `INSUFFICIENT MATCHUP SAMPLE` from `LIMITED LEAGUE BASELINE`; limited baseline rows remain visible but must not be interpreted as a verified defensive weakness.
- Exposes baseline opponent coverage in the Streamlit historical matchup table. Primary projections and shortlist scores remain unchanged.


## Build 3.27 — Recent-vs-season defensive trend
- Compares the rolling opponent × archetype factor with the full pre-date season factor for each market.
- Emits `DEFENSE WORSENING`, `DEFENSE IMPROVING`, or `STABLE` only when both recent and season samples pass their independent coverage gates.
- Trend is based on the raw recent factor versus season factor, with a ±0.04 factor threshold. It is descriptive, not a causal estimate.
- Adds trend delta and label to the historical matchup table and projection context. Main projection, probability, fair line, shortlist and backtest remain unchanged.


## Build 3.28 — Opportunity shadow validation gate
- Potential assists and rebound chances remain visible with sample, conversion source, projected opportunity volume and context-adjusted opportunity projection.
- Opportunity-derived AST/REB values are now a separate **shadow projection**. They no longer change the primary projection, fair line, or downstream probabilities/shortlist.
- The previous blend weight is retained only as a research-weight diagnostic; applied tracking blend is explicitly 0%.
- Promotion into the primary model requires walk-forward, out-of-sample evidence of incremental accuracy by market and sample-size tier.


## Build 3.30 — Opportunity integrity and shortlist diagnostics

- Validates tracking opportunity and actual-stat sample alignment when ESPN season AST/REB is used as the conversion numerator.
- Rejects materially mismatched tracking/ESPN GP or average-minute windows instead of calculating a misleading conversion rate.
- Adds per-36 opportunity and actual-stat rates with plausibility gates.
- Exposes opportunity shadow projection, delta, conversion, sample alignment, and rate diagnostics in the candidate shortlist.
- Opportunity shadow signals remain diagnostic only: they do not alter the primary projection, ranking score, fair line, or betting probability.
- Offline tests cover sample mismatch rejection, implausible rates, and shortlist visibility without ranking influence.


## Build 3.31 — Retry-safe PBP Stats retrieval

- PBP Stats team-context and opponent-totals requests now cache successful/usable results, but raise inside the cached layer on outages or unusable responses. Streamlit therefore does not cache transient failures as empty data for the full 30-minute TTL.
- Public wrapper functions preserve the diagnostic contract: they return explicit `UNAVAILABLE` results with `retryable: true` instead of crashing the scan.
- App module reload gate updated to adapter version 5; diagnostic output exposes whether opponent-total failures are retryable.
- Added regression tests proving repeated calls retry both team/opponent context requests and opponent totals after simulated read timeouts.
- This improves recovery from transient provider outages; it does not make PBP Stats available when the provider itself times out.


## Build 3.32 — ESPN team-stat schema recovery

- ESPN's current team-stat payload exposes labels such as `Assists Per Game`, `Blocks Per Game`, and `Average Field Goals Attempted`. The parser now recognizes explicit per-game/average team box-score rates.
- When ESPN omits `perGameValue`, the generic `value` field is accepted only if the statistic label itself explicitly denotes a per-game or average rate. Generic season totals remain rejected.
- Extracted team offense/volume fields are namespaced as `TEAM_*`; they are not mislabeled as opponent-allowed defense and are not used to invent defensive matchup factors.
- ESPN status now remains `PARTIAL` unless every requested team has both pace and opponent-defense coverage. Diagnostics separately show pace coverage, defensive coverage, and recognized team per-game metrics.
- Added parser regression tests for explicit-rate labels and rejection of generic totals.


## Build 3.33 — Conservative Pick Decision Engine
- Adds `engine/pick_engine.py`: a fail-closed decision layer for user-entered bookmaker lines and odds.
- A row can become `PICK CANDIDATE — MANUAL REVIEW` only when volatility is explicitly calibrated from prior out-of-sample residuals, the probability output carries the calibrated-input status, minutes confidence is HIGH, projection quality is CONTEXTUAL, player eligibility passes, injury reconciliation is DUAL SOURCE, player status is AVAILABLE/PROBABLE, line confirmation is supplied, edge is at least 3.0 percentage points and EV is positive at odds of at least 1.65.
- Missing or unverified inputs produce WATCHLIST or NO BET with explicit blockers. The decision is a review candidate, not an instruction to place a wager.
- The bulk line-comparison UI now carries projection quality, minutes confidence, availability and injury-source status into the decision layer. User confirmation applies only to the entered line/odds, not to the underlying model.
- The engine does not create lines or odds, and it does not upgrade an uncalibrated probability to a verified edge.
- Added tests for positive-path gates, uncalibrated volatility, injury/availability failures, minimum odds/edge and missing-field behavior.


## Build 3.34 — Walk-forward baseline benchmarking and stricter pick calibration
- Walk-forward forecasts now include two transparent reference models per market: a season-only per-minute baseline and an L10 per-minute baseline, each evaluated at the same projected minutes as the live-core replay.
- Per-market OOS metrics now report baseline MAE, sample counts, MAE improvement versus each baseline, and the share of forecasts where the main model has lower absolute error than the season baseline.
- Composite PRA/PR/PA baselines are constructed by summing component baselines on the same historical forecast date; actual composite outcomes remain paired per-game totals.
- The benchmark uses only pre-target-date history. Same-day outcomes remain unavailable to forecasts for that date. It does not reconstruct historical opponent matchup, injury, or tracking context.
- Tightened pick decision gate: a calibrated SD input is not the same as calibrated OVER/UNDER outcome probabilities. `CALIBRATED INPUT` can no longer pass the pick engine; it requires an explicit market-specific `CALIBRATED PROBABILITY` status after OOS reliability validation.
- Added regression tests for baseline metrics, paired composite baselines, future-data leakage, and the stricter probability gate.


## Build 3.35 — Out-of-sample probability reliability diagnostics
- Added `engine/probability_validation.py` to evaluate probability-distribution reliability on walk-forward OOS forecasts.
- For each player-game forecast, creates three predeclared half-point threshold scenarios at -0.5 SD, forecast mean, and +0.5 SD. Thresholds depend only on forecast inputs, never the realized result.
- Reports per-market Brier score, Brier skill versus prevalence, log loss, expected calibration error, observed OVER rate, mean predicted probability, and unique player-game sample size.
- Streamlit displays this diagnostic alongside OOS projection-vs-baseline metrics.
- Critical scope restriction: thresholds are synthetic diagnostics, not archived Betclic/market lines. Even a large sample is labelled research-only and cannot pass the pick engine's market-specific probability calibration gate.
- Regression tests cover threshold construction, sample gates, actual-result independence of generated thresholds/probabilities, and invalid inputs.


## Build 3.36 — Stale bookmaker comparison invalidation
- Added `engine/line_state.py` to create deterministic signatures from the complete manual line editor, slate date, injury-feed status, and explicit bookmaker-line confirmation.
- The app now clears previous edge/pick comparison results whenever any relevant input changes, including OVER/UNDER, line, odds, shortlist rows, injury verification state, date, or confirmation checkbox.
- The data-editor key is scoped to the slate and candidate set, preventing edits from a prior slate/candidate list from silently carrying into a new one.
- Empty or failed comparisons also clear old results.
- Added regression tests for signature stability and all key invalidation dimensions.


## Build 3.37 — Historical sportsbook line validation
- Adds `engine/market_history.py` to validate timestamped historical bookmaker quotes and match them to walk-forward forecasts by exact player ID, event ID, market, and game date.
- Requires game start and quote-capture timestamps; post-tip quotes and malformed rows are rejected. Repeated snapshots resolve to the latest valid pregame quote per bookmaker/player/event/market.
- Reports market/bookmaker-specific Brier score, log loss, ECE, pushes, and realized-vs-model EV using recorded decimal odds.
- Streamlit accepts a CSV archive in the Walk-forward Backtest section and exports matched forecast/line/outcome rows.
- Historical-line metrics remain research-only until a separate chronological holdout and sufficient market-specific samples pass. No synthetic line or unverified market calibration is promoted to a pick.
- CSV schema: `PLAYER_ID, EVENT_ID, GAME_START_UTC, CAPTURED_AT_UTC, Market, Line, OverOdds, UnderOdds, Bookmaker`.
- Offline tests cover schema failures, invalid odds, post-tip rejection, latest pregame snapshot selection, exact event matching, and pushes.


## Build 3.38 — Two-sided bookmaker odds integrity
- Historical line archives now require separate `OverOdds` and `UnderOdds` fields; one shared price is not accepted because bookmaker prices for the two outcomes can differ.
- EV is calculated independently using the correct side's decimal odds and the push-refund convention.
- Updated the Streamlit module reload gate and CSV import instructions.
- Tests verify asymmetric odds are preserved and each side's EV uses its own price.
- This improves historical evaluation correctness; it does not itself establish a positive edge or calibrated probability.


## Build 3.40 — Robust chronological probability-calibration gates
- Historical bookmaker validation now splits each market/bookmaker chronologically: earliest 60% of distinct game dates for Platt logistic calibration, latest 40% for untouched holdout evaluation.
- Pushes are excluded from binary OVER/UNDER calibration because the modeled probability is conditional on a decisive outcome.
- Reports training/holdout counts and date boundaries, fitted intercept/slope, raw vs calibrated Brier/log loss/ECE, and Brier improvement.
- Minimum sample gate is 200 decisive training outcomes and 100 later holdout outcomes per market/bookmaker.
- The status is always research-only / not deployable. A single split does not establish a stable betting edge, and no live pick is unlocked by this diagnostic.
- Tests verify chronology and prove that changing holdout outcomes cannot change training-fitted Platt parameters.
- Additional anti-concentration gate: training must span at least 20 distinct game dates and the holdout at least 10 later dates, not merely meet row counts.


## Build 3.41 — row-level bookmaker line validation
- Bulk line comparison no longer silently drops selected OVER/UNDER rows when the line, odds or SD is missing or malformed.
- Every submitted row is retained. Valid rows receive probabilities/EV; invalid rows receive an explicit `Calculation status` and no calculated probability or EV.
- Unsupported markets, invalid sides, non-positive SD, odds at or below 1.00, negative lines/projections and missing/non-finite numeric inputs fail closed at row level.
- The Streamlit comparison table displays the calculation status so incomplete candidates are visible and cannot be mistaken for evaluated rows.
- Offline regression tests cover mixed valid/invalid bulk input and explicit error reasons. This is a data-integrity improvement, not a change to model accuracy or betting eligibility.



## Build 3.42 — independent pick safety gate
- The final decision layer now revalidates player/team/opponent identity, supported market, OVER/UNDER side, non-negative line/projection, positive finite SD, odds above 1.00 and any upstream row calculation status.
- This is an independent safety boundary: callers cannot obtain a manual-review candidate merely by bypassing the bulk calculation function and supplying optimistic edge/EV fields.
- Regression tests cover missing identity, unsupported markets, invalid sides, negative projections, missing lines, invalid SD, rejected calculation status and odds at/below 1.00.
- This prevents malformed inputs from being promoted; it does not improve or certify projection accuracy.


## Build 3.43 — historical line archive integrity
- Historical bookmaker-line imports now reject literal null identifier tokens (`nan`, `none`, `null`, `<na>`, `nat`) as well as actual nulls.
- Lines and both sides of decimal odds must be finite; infinite numeric values cannot pass archive validation.
- Forecast market names are normalized for case and surrounding whitespace before exact joins.
- Added regression coverage for null-like identifiers, infinite lines/odds and market normalization.
- This hardens archive matching and research metrics; it does not create missing historical data or certify probability calibration.


## Build 3.44 — roster identity integrity
- Roster validation now rejects literal null-like player IDs (`nan`, `none`, `null`, `<na>`, `nat`) in addition to actual missing IDs.
- Invalid identity rows are counted in the existing invalid-ID and dropped-row diagnostics before duplicate detection or team joins.
- Added regression coverage proving null-like strings cannot enter the validated slate roster.
- This closes a data-identity hole; it does not change player projections or infer missing identities.


## Build 3.45 — shortlist eligibility and identity hardening
- Candidate shortlist eligibility is parsed conservatively. Text values such as `False`, `0`, `None`, and `NaN` cannot pass merely because non-empty strings are truthy in Python.
- Candidate rows require valid player/team/opponent identities, a supported normalized market, and a finite non-negative projection before ranking.
- Market labels are normalized for case and surrounding whitespace; invalid rows are excluded rather than ranked with misleading context scores.
- Added regression coverage for string booleans, null-like identities, malformed projections, and market normalization.
- This is a shortlist input-integrity correction; it does not change projection accuracy or create bookmaker lines.


## Build 3.47 — Generation observability and fault-injection coverage
- Generation now stores a structured terminal state: success/failure, last processing stage, exception type/message, retained player count, projection count, and traceback.
- The diagnostic report exposes the failed stage and retained roster count directly, so an empty-projection failure is no longer represented only by a generic exception line.
- Added an end-to-end synthetic fault-injection test that forces an AssertionError in the main projection function and verifies the app remains usable, preserves the fetched roster count, and surfaces the correct stage and traceback.
- This improves diagnosis and test coverage; it does not claim that the live provider failure has already been fixed.


## Build 3.48 — End-to-end generation checkpoints
- Added structured checkpoints after ESPN season-stat retrieval, roster validation, NBA Stats retrieval, recent-form merge, team-context normalization, injury reconciliation, rotation analysis, projection-input assembly, base projection creation, and availability mapping.
- Each checkpoint records small counts rather than copying source data, allowing the diagnostic report to show the last completed stage and the exact input sizes at failure.
- Extended the synthetic projection-failure test to verify that checkpoints stop at the injected failure and that the report exposes the pipeline trace.
- Checkpoints are observability only; unavailable optional feeds remain non-fatal and are not replaced with fabricated values.


## Build 3.49 — Rotation history performance
- Replaced repeated full scans of every team game for every player-game with a precomputed per-player appearance-date index and binary search for nearest prior/next appearances.
- Preserves the same active-window rule: a player is treated as a likely active teammate only when observed both before and after the target game within the configured window.
- Added regression coverage for the active-window behavior and a module version guard so Streamlit cannot keep the older in-memory rotation implementation after redeploy.
- This reduces CPU work for rotation history; it does not change the conservative, non-causal interpretation of historical non-appearances.


### Build 3.49 follow-up — strict next-date boundary
- A randomized equivalence check exposed an edge case in the new date index: a same-day appearance could be mistaken for the next appearance. The index now uses a strict upper-bound search for the next later date, preserving the original positive-time-difference rule.
- Added a regression test with a second same-day event to prevent the boundary case from returning.


## Build 3.50 — Minutes input validation
- Season, L10, and L5 average minutes are now independently checked against the valid per-game range (greater than zero and at most 48 minutes).
- Invalid source windows are ignored rather than blended into a plausible-looking minutes estimate; valid remaining windows can still produce an explicitly limited estimate.
- Added a per-player `Minutes input quality` diagnostic and regression tests for negative, zero, and over-48-minute inputs.
- Added a module-version reload guard and bumped the projection API version so Streamlit cannot keep stale minutes logic in memory.


## Build 3.51 — Duplicate team-stat column recovery
- Root cause of the live projection failure was isolated at the team-context coverage check: pandas received a two-dimensional boolean mask where a one-dimensional mask was expected. This happens when a merged provider frame contains duplicate column labels such as `PACE`.
- `canonicalize_team_column` now coalesces duplicate column labels row-by-row, preserving the first non-null value and filling its gaps from later duplicates, before normalizing team abbreviations.
- Added a module-version reload guard and a regression test with duplicate `PACE` and `TEAM_ABBREVIATION` labels.
- Optional context sources returning no data should now leave empty coverage sets rather than abort the player projection pipeline.


## Build 3.52 — null-safe team identity normalization
- Team abbreviation normalization now handles actual nulls (None, NaN, pd.NA) and literal null tokens without converting them into fake team names such as NAN or NONE.
- Invalid team identities remain empty and are rejected by the existing roster/team-universe validation instead of causing an exception during normalization.
- Added regression tests for null-like scalar values and mixed team columns.
- Bumped the team-normalization module guard so Streamlit reloads the corrected implementation after deployment.
- This is an input-integrity fix; it does not infer a missing team or alter player performance projections.


## Build 3.53 — roster normalizer dependency refresh
- The roster validator imports the shared team-normalization function. After a Streamlit module reload, that imported function could remain an older object even when the shared team module had been updated.
- The app now refreshes and rebinds the roster validator after the team-normalization module is current.
- Added regression coverage proving actual and literal null team labels are rejected before roster joins.
- This closes a module-cache dependency gap; it does not guess missing team identities or alter player statistics.


## Build 3.54 — shared team module load order
- The shared team normalizer is now loaded and version-checked before importing engine modules that bind its functions directly.
- This prevents stale imported references in injury, roster, player-matching and matchup modules after a Streamlit rerun or redeploy.
- The roster validator retains its own version guard as a second line of protection.
- This is a module lifecycle fix; source data and player projections are not modified.


## Build 3.55 — team metric coverage validation
- Team-context fallback activation now checks which slate teams have actual finite PACE and opponent-points values, not just how many rows the provider returned.
- A complete-looking table with missing metric cells now triggers the ESPN fallback; missing values are not mistaken for coverage.
- The same canonical metric-coverage helper is used for initial, intermediate and final coverage diagnostics.
- Added tests for full-row tables with null metric cells.


## Build 3.56 — defensive role evidence in shortlist
- The 10-candidate shortlist now carries opponent defensive evidence by player position, season archetype and recent archetype window when the relevant sample gates pass.
- Each factor is shown with its sample size and explicitly marked as supporting-only evidence.
- These role-based factors are not added to the ranking score or primary projection until incremental value is demonstrated with chronological out-of-sample validation.
- Added regression coverage proving evidence is visible without changing candidate ranking.
