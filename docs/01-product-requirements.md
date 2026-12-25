# Product requirements

**Status:** prototype of workflow A, prior-authorization readiness.

## Problem

Teams choose healthcare speech and document AI on average accuracy. An average does not show that one dose changed from 15 mg to 50 mg, or that "no" disappeared before "loss of bladder control".

## Users

- A developer of a healthcare voice, scribe or prior-authorization product, who needs to know if a model change is safe to release.
- A reviewer who needs to see the evidence for one failure.

## What the product does

1. Follows each critical fact from the recording and the scan to the request packet.
2. Names the stage where a fact changed.
3. Measures its own evaluator by planting known errors, and publishes the misses.
4. Compares speech and document models on the same cases.
5. Fails a build when a release check fails.

## Intended use

Testing AI systems on synthetic or openly licensed material before release.

## Uses that are not allowed

- Diagnosis, treatment advice or triage of real patients.
- Approving, denying or submitting a real authorization request.
- Processing real patient data. The case loader accepts only `origin: synthetic`.

A wrong use could harm a patient whose request is delayed or whose dose is wrong, so the packet says only whether the evidence is complete.

## Quality targets

| Quality | Prototype status | MVP target |
|---|---|---|
| Privacy and security | Traces hold no content, redaction is measured, one hidden-instruction case | Encryption, roles, audit log, attack tests |
| Accuracy | Planted errors, false alarms and retrieval are measured in every build | At least 95% caught, at most 10% false alarms |
| Response time | Time per call is recorded | Screens within 2 s at p95 |
| Scalability | Not started | 100 simulated users |
| Availability | Failed calls are retried and recorded, and the run goes on | No case lost, tested recovery |
| Responsible AI | Critical doubts go to a person, results are published with limits | Named approver, review of every critical failure, results by language and accent |

## Not in the prototype

Interview agents, model judges, a live reviewer screen, a database, Hindi, Indian English, human recordings, streaming and cloud hosting.
