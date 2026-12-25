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
| `flutescribe` | Adapters for speech and document models, the shared output format, text normalization |
| `flutepipe` | The system under test: rules extractor, local-model extractor, AI reviewer, policy retrieval, document, traces, budget, kill switch |
| `fluteeval` | Fact meanings, alignment, fact ledger, planted errors, safety rules |
| `fluteguard` | Redaction and its measurement |
| `flutebench` | Cases, runs, scoring, release gate, results page, command line |
| `fluteapp` | Review screen, web API, job queue, workers, decision history |

## Three workflows, one core

A workflow is data: its facts and their order in [`cases/workflows.yaml`](../cases/workflows.yaml), its rulebook in `cases/policies/`, a severity for each fact, and its own cases. The ledger, the gates and the review screen are the same for all three.

## Two gates

- The **release gate** judges a version of the software on all cases. It runs in continuous integration.
- The **case gate** judges one document with the [safety rules](../cases/safety-rules.yaml): pass, send to a person, or block. An average score cannot override it.

## Rules

- `fluteeval` and `flutepipe` never import each other, and a test enforces it. A system must not grade itself. They do share the text normalization in `flutescribe`, so a mistake there could affect both. It has its own tests for that reason.
- Adapters write raw outputs to `runs/`. Scoring reads only those files, so it gives the same result every time and needs no model.
- Speed is kept apart from scores, because it changes on every run.
- Text from a recording or a scan is only read as a value for a known field. It is never treated as an instruction.
- The local model must copy the words it used. An answer whose words are not in the source is dropped. Where it disagrees with the rules extractor, a person decides.
- The AI reviewer is a different model from the one that reads the facts. It can raise a decision and never lower one.
- When a fact is missing, unclear, in conflict or uncertain, the document goes to a person.

Decisions and their reasons are in [decisions](decisions).
