# Data storage

| Data | Where |
|---|---|
| Cases, rules and policies | `cases/` |
| Raw model outputs | `runs/<run>/outputs/<model>/<condition>/<case>.json` |
| Local-model answers and AI reviews | `runs/<run>/extraction/`, `runs/<run>/ai-review/` |
| Traces | `runs/<run>/traces/<model>.jsonl` |
| Scores | `reports/` |
| Review jobs and decisions | One SQLite file, `build/review.sqlite3` |

## Review database

**`jobs`** has one row for each drafted document: `case_id`, a unique `request_key`, `state` (`waiting`, `working`, `done`, `failed`), `attempts`, the `worker` that holds it, `held_until`, and the `result`.

- A repeated request key returns the first job, so a retry never creates a second one.
- A worker holds a job for 30 seconds. If it stops, another worker takes the job, and the late result of the first is refused.
- After three failed attempts the job is marked as failed. Only the type of the error is kept.

**`history`** has one row for each draft and decision. Triggers refuse changes, and each row carries the digest of the one before, so an edit made around the triggers is detected.

SQLite is enough for one computer. The paid pilot moves these two tables to Azure Database for PostgreSQL.
