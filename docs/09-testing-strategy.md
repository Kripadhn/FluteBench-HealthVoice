# Testing

| Level | What is tested | Where |
|---|---|---|
| Unit | Normalization, fact meanings, retrieval dates, redaction, trace rules, budget, kill switch | `tests/` |
| Workflow | Each case with perfect input gives the expected packet | `tests/test_pipeline.py` |
| Evaluator | Planted errors and harmless rewordings | `flutebench gate` |
| Reproducibility | Scores from saved outputs match `reports/` exactly | Continuous integration |
| Safety rules | Each rule on a small document, and wording that is easy to misread | `tests/test_safety.py` |
| Review service | Access, roles, attacks, decisions, kill switch, stopped worker, repeated request, backup | `tests/test_app.py` |
| Load and recovery | 100 simulated users, one against two workers, a killed worker process | `flutebench service-test` |
| Security | Traces hold no case content, hidden instruction in a scan, dependency check | `tests/`, continuous integration |

Model runs are not part of continuous integration. They are slow, and their saved outputs are what is scored.

## Threats considered

| Threat | Control now | Still needed |
|---|---|---|
| Real patient data is loaded | Only `origin: synthetic` loads, and the service has no upload | Upload scan for identifiers, if uploads are added |
| Identifiers leak into traces | Fixed list of allowed trace fields, error text dropped, test against case names | Same test on every new log |
| A document gives instructions to the system | Text is only read as field values. The local model must quote the source, and cannot act | A larger set of attacks aimed at the local model |
| Someone opens the review screen without permission | Access token, two roles, this computer only | Company sign-in for the pilot |
| A decision is changed afterwards | History refuses edits, and a broken chain is detected | Copy kept elsewhere |
| A paid service runs up cost | Budget is zero unless set, kill switch | Alerts |
| A model or package changes silently | Locked packages, model name in every output | Model file hashes |
