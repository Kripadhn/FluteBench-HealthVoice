# Product requirements

**Status:** prototype of three workflows on one shared core:

- **A, prior-authorization readiness:** a consultation and a referral form become a request packet.
- **B, medication and discharge instructions:** a nurse's explanation and a medication order become an instruction sheet.
- **C, ambient clinical notes:** a consultation becomes a note, where every line points to its audio.

## Problem

Teams choose healthcare speech and document AI on average accuracy. An average does not show that one dose changed from 15 mg to 50 mg, or that "no" disappeared before "loss of bladder control".

## Users

- A developer of a healthcare voice, scribe or prior-authorization product, who needs to know if a model change is safe to release.
- A reviewer who needs to see the evidence for one failure.

## What the product does

1. Follows each critical fact from the recording and the scan to the finished document.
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

A wrong use could harm a patient whose request is delayed or whose dose is wrong, so a document says only whether the evidence is complete.

## Quality targets

| Quality | Built and tested | Target | Not done yet |
|---|---|---|---|
| Privacy and security | Redaction measured, traces hold no content, access roles, tested attacks on access, paths and size, edit-proof history | No identifier in any trace, 95% redacted | Encryption of saved files, outside security test |
| Accuracy | Planted errors, false alarms, retrieval | 95% caught, at most 10% false alarms | Human voices, 60 or more cases, clinician review |
| Response time | Screens under load | 2 s at p95 | Live transcription in the service |
| Scalability | 100 simulated users, one against two workers | 1.6 times the work with two workers | More than one computer |
| Availability | Killed worker, repeated request, missing model, restored backup | Nothing lost or repeated | Uptime over time |
| Responsible AI | Kill switch, decision history, results by accent, AI reviewer that can only add concerns | A person reviews every critical failure | Clinician approval, named approver |

## Not in this version

Interview agents that improvise, Hindi, human recordings, streaming, medical code lists and cloud hosting.
