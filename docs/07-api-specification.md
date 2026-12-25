# Commands and API

## Commands (built)

| Command | What it does |
|---|---|
| `flutebench check` | Checks every case against its fact sheet |
| `flutebench build-cases` | Creates the recordings and scans again |
| `flutebench transcribe` | Runs models and saves outputs. `--models`, `--conditions`, `--budget-usd` |
| `flutebench score` | Scores saved outputs into `reports/` |
| `flutebench gate` | Scores, then exits with 1 if a release check fails |
| `flutebench report` | Builds the results page in `build/site` |
| `flutebench demo` | Scores, builds and serves the page |

`--run` selects another run folder. `FLUTE_STOP=1` stops all model calls. `FLUTE_MODELS` sets the model folder.

## Web API (planned, phase 3)

| Method and path | Purpose |
|---|---|
| `POST /runs` | Start a run as a background job |
| `GET /runs/{id}` | Status and scores |
| `GET /runs/{id}/cases/{case}` | Ledger, evidence and packet |
| `POST /reviews` | Record a human decision |
| `GET /health` | Health check |

Uploads will accept only labelled synthetic or openly licensed cases.
