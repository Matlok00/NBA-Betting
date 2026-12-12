# NBA EDGE ENGINE — Build 1.1

Mobile-friendly Streamlit analytics app with a multi-source validation layer.

## Important scope
This is a functional project foundation, not a fully validated betting model. It must not be presented as guaranteed profitable. It deliberately marks missing/unsupported feeds instead of inventing values.

## Implemented
- Dark, responsive Streamlit interface.
- ESPN scoreboard fetch for a selected date.
- NBA live scoreboard adapter for current UTC date, used as an independent schedule cross-check.
- NBA Stats player and team season tables via `nba_api`.
- Best-effort official NBA injury report PDF retrieval; if unavailable or parsing fails, the app says UNAVAILABLE.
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
- The injury PDF adapter currently uses best-effort URL discovery for the build date and may return UNAVAILABLE. A production version needs dynamic official report discovery and robust PDF table extraction.
- NBA Stats player/team tables currently have one provider; they are not falsely labelled cross-verified.
- Tracking endpoints (potential assists, rebound chances, matchup tracking) are not yet fully integrated as live provider adapters.
- Betclic/Superbet odds are not automatically retrieved. Use CSV import. Do not scrape accounts or bypass access controls.
- The normal-distribution probability calculation is an initial approximation, not calibrated per market.

## Run locally
Python 3.10+:
```bash
pip install -r requirements.txt
streamlit run app.py
```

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
