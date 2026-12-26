# Commands and API

## Commands

| Command | What it does |
|---|---|
| `flutebench demo` | Builds and serves the results page |
| `flutebench review` | Opens the review screen. `--port`, `--workers`, `--data` |
| `flutebench check` | Checks every case against its fact sheet |
| `flutebench write-cases` | Writes the generated cases again from their fact sheets |
| `flutebench build-cases` | Creates the recordings and scans again |
| `flutebench transcribe` | Runs models and saves outputs. `--models`, `--conditions`, `--split`, `--budget-usd` |
| `flutebench read` | Lets the local language model extract the facts |
| `flutebench ai-review` | Lets a different local model review the documents |
| `flutebench score` | Scores saved outputs into `reports/` |
| `flutebench human-voices FOLDER` | Scores the speech models on the PriMock57 recordings, which you download first |
| `flutebench redact-test` | Scores the redactor on hard examples, alone and with the local model. `--unseen FILE` adds a second file, for totals only |
| `flutebench score-locked` | Scores the locked cases and keeps only the totals |
| `flutebench compare OLD NEW` | Fails if a new speech model gets critical facts wrong that the old one had right |
| `flutebench gate` | Scores, then exits with 1 if a release check fails |
| `flutebench service-test` | Measures speed, load and recovery of the review service |
| `flutebench report` | Builds the results page in `build/site` |

`--run` selects another run folder. `FLUTE_STOP=1` stops all model calls and all new review work. `FLUTE_MODELS` sets the model folder. `FLUTE_LOCKED` sets the folder of the locked cases. `FLUTE_BLOCK` names models to treat as unavailable.

## Web API

Each request needs `Authorization: Bearer <token>`. A token belongs to a person with the role `reviewer` or `viewer`. `flutebench review` creates a new token each time it starts and prints it in the address.

| Method and path | Purpose |
|---|---|
| `GET /api/cases` | The synthetic cases that can be drafted |
| `POST /api/jobs` | Queue one case: `case_id`, `request_key`. 429 when the queue is full |
| `GET /api/jobs` | List of documents |
| `GET /api/jobs/{id}` | Document, case gate, open facts and history |
| `GET /api/jobs/{id}/ledger` | Evidence for every fact |
| `POST /api/jobs/{id}/facts` | Confirm or correct one fact, with what was checked |
| `POST /api/jobs/{id}/close` | Accept or send back. Accepting is refused while a fact is open or a rule blocks |
| `GET /api/cases/{case}/audio`, `/scan` | The sources |
| `GET /healthz`, `/readyz` | Running, and ready for work |

There is no upload. The service accepts only the cases that come with the project, so real patient data has no way in.
