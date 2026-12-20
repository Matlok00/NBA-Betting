# NBA EDGE AI — Chat & Learning System

Independent application workspace inside the existing `NBA-Betting` repository. It is isolated under `nba_edge_ai/`; it does not replace or modify the legacy app.

## Product goal
A conversational NBA Player Props analyst with persistent memory for **all** analyses, recommendations, user picks, rejected candidates, outcomes, and learning observations.

## Current milestone: foundation
- Streamlit chat UI
- SQLite persistent memory
- Conversation history and retrieval of relevant prior records
- Ollama-compatible local LLM adapter
- Structured tables for analyses, candidates, picks, results, model runs, source snapshots, and learning observations
- Explicit distinction between observed facts, model estimates, and missing data

## Not implemented yet
- Automated NBA schedule / box-score / injury ingestion
- Validated player-prop prediction models
- Automatic result settlement for picks
- Automated retraining and production deployment

The chat must not fabricate current NBA data, betting lines, odds, injury statuses, or outcomes. Until the data connectors are implemented, it must label unavailable information as `BRAK DANYCH`.

## Run locally
Python 3.11+ recommended.

```bash
cd nba_edge_ai
python -m venv .venv
# activate the environment
pip install -r requirements.txt
streamlit run app.py
```

Optional local LLM:
1. Install Ollama on a computer.
2. Pull a model, e.g. `ollama pull qwen2.5:7b` (hardware dependent).
3. Start Ollama; default endpoint is `http://localhost:11434`.
4. Set `NBA_EDGE_OLLAMA_MODEL` if using a different model.

Environment variables:
- `NBA_EDGE_DB_PATH` (default: `data/nba_edge_ai.sqlite3`)
- `NBA_EDGE_OLLAMA_URL` (default: `http://localhost:11434`)
- `NBA_EDGE_OLLAMA_MODEL` (default: `qwen2.5:7b`)

## Data and learning policy
- Every analysis is stored with its creation timestamp and provenance.
- Predictions are immutable after game start; corrections must be appended as new versions.
- Learning observations are evidence, not automatic truths.
- Model updates require chronological out-of-sample validation against a baseline.
- The LLM explains and retrieves; numeric projections must come from validated statistical models.

## Next milestones
1. Data connectors and source-quality monitoring.
2. Analysis workflow: matchup → roster → minutes → opportunities → statistics → value.
3. Candidate and pick capture from chat.
4. NBA result ingestion and post-game grading.
5. Backtesting, model registry, and controlled retraining.
