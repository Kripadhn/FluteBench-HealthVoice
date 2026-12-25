# Domain model

| Term | Meaning |
|---|---|
| Case | One synthetic consultation: fact sheet, script, form, recording, scan and expected outcome |
| Fact | One value that must survive, such as `dose: 15 mg` |
| Source | `speech` or `document` |
| Stage | `speech`, `document`, `extraction`, `packet` |
| Ledger row | One fact with its value at every stage, and where it was introduced as wrong |
| Finding | A problem that is not about one expected fact: invented content, an unsupported quote, a wrong status, a wrong policy or a hidden warning |
| Packet | The request, its evidence, the policy check and the reasons for review |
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

Rules are in [`cases/severity.yaml`](../cases/severity.yaml). They are a draft that no clinician has reviewed.
