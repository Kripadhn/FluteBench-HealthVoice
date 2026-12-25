# Testing

| Level | What is tested | Where |
|---|---|---|
| Unit | Normalization, fact meanings, retrieval dates, redaction, trace rules, budget, kill switch | `tests/` |
| Workflow | Each case with perfect input gives the expected packet | `tests/test_pipeline.py` |
| Evaluator | Planted errors and harmless rewordings | `flutebench gate` |
| Reproducibility | Scores from saved outputs match `reports/` exactly | Continuous integration |
| Security | Traces hold no case content, hidden instruction in a scan, dependency check | `tests/`, continuous integration |

Model runs are not part of continuous integration. They are slow, and their saved outputs are what is scored.

## Threats considered

| Threat | Control now | Still needed |
|---|---|---|
| Real patient data is loaded | Only `origin: synthetic` loads | Upload scan for identifiers |
| Identifiers leak into traces | Fixed list of allowed trace fields, error text dropped, test against case names | Same test on every new log |
| A document gives instructions to the system | Text is only read as field values | Attack suite once a language model is added |
| A paid service runs up cost | Budget is zero unless set, kill switch | Alerts |
| A model or package changes silently | Locked packages, model name in every output | Model file hashes |
