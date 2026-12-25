# Architecture

```text
fact sheet ──► script ──► recording ──► FluteScribe (speech) ──┐
     │                                                         ├─► FlutePipe: extract ─► policy ─► packet
     └───────► form ────► scan ───────► FluteScribe (document) ┘                                     │
     │                                                                                               │
     └────────────────────────► FluteEval: ledger, planted errors, gate ◄── every stage's output ────┘
```

| Package | Responsibility |
|---|---|
| `flutescribe` | Adapters for speech and document models, the shared word format, text normalization |
| `flutepipe` | The system under test: extraction, policy retrieval, packet, traces, budget, kill switch |
| `fluteeval` | Fact meanings, alignment, fact ledger, planted errors |
| `fluteguard` | Redaction and its measurement |
| `flutebench` | Cases, runs, scoring, release gate, results page, command line |

## Rules

- `fluteeval` and `flutepipe` never import each other, and a test enforces it. A system must not grade itself. They do share the text normalization in `flutescribe`, so a mistake there could affect both. It has its own tests for that reason.
- Adapters write raw outputs to `runs/`. Scoring reads only those files, so it gives the same result every time and needs no model.
- Speed is kept apart from scores, because it changes on every run.
- Text from a recording or a scan is only read as a value for a known field. It is never treated as an instruction.
- When a fact is missing, unclear, in conflict or uncertain, the packet goes to a person.

Decisions and their reasons are in [decisions](decisions).
