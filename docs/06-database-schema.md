# Data storage

The prototype uses files. A database arrives with the reviewer screen in phase 3.

| Data | Now | Planned Postgres table |
|---|---|---|
| Cases and policies | `cases/` | `cases`, `policies`, with version and date in force |
| Raw outputs | `runs/<run>/outputs/<model>/<condition>/<case>.json` | `outputs`, with a hash of the input |
| Traces | `runs/<run>/traces/<model>.jsonl` | `steps` |
| Scores | `reports/results.json` | `scores`, `ledger_rows`, `findings` |
| Human decisions | None | `reviews`, append only |

Large files stay outside the database and are named by content hash.
