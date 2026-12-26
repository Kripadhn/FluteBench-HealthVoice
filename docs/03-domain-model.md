# Domain model

| Term | Meaning |
|---|---|
| Case | One synthetic consultation: fact sheet, script, form, recording, scan and expected outcome |
| Fact | One value that must survive, such as `dose: 15 mg` |
| Source | `speech` or `document` |
| Stage | `speech`, `document`, `extraction`, `packet` |
| Ledger row | One fact with its value at every stage, and where it was introduced as wrong |
| Finding | A problem that is not about one expected fact: invented content, an unsupported quote, a wrong status, a wrong policy or a hidden warning |
| Packet | The drafted document: its lines, evidence, policy check and reasons for review |
| Case gate | `pass`, `escalate` (a person decides) or `block` |
| Evidence row | Fact ID, source ID, place in the audio or on the page, raw and normalized value, model, rule results, reviewer decision and FHIR name |
| Silent critical error | A critical fact that is wrong in the packet with no warning |

## Value status

| Status | Meaning |
|---|---|
| `ok` | Same meaning as the fact sheet |
| `changed` | A different value |
| `lost` | No value could be found |
| `flagged` | Wrong or missing in the packet, but the packet asks a person to check it |

## Packet status

- `needs_review`: something is missing, unclear, in conflict or uncertain, or there is a red flag.
- `not_ready`: the evidence is clear, and a policy criterion is not met.
- `ready`: the evidence is clear, and every criterion is met. It does not mean approved.

## Case file

Facts are marked inside the script and the form as `{dose|fifteen milligrams}`. Loading a case checks that every marked wording means the same as the fact sheet. If a form disagrees on purpose, the difference goes in `document_facts`.

## Severity

Rules are in [`cases/severity.yaml`](../cases/severity.yaml). They are a draft. [`cases/review.yaml`](../cases/review.yaml) records who has checked them, and a review counts only for the exact text it read.

## FHIR names

[`cases/fhir-map.yaml`](../cases/fhir-map.yaml) gives the matching FHIR R4 name for each fact. These are names only. Nothing is exchanged with another system, and medical code lists are not included.

## Development and locked cases

There are 30 development cases in the repository. The 40 locked cases use wording that no rule was written for, and they stay outside it. An earlier set of 20 is kept apart. Only their totals are published, and nothing may be tuned on their details.
