"""System under test, step 3: build the request packet.

The packet says whether the evidence is complete. It never approves care, and it is never
submitted anywhere. Text from a transcript or scan is only ever read as a value for a known
field, so an instruction hidden in a document has nothing to act on.
"""

from pydantic import BaseModel

from .extract import Extraction
from .policy import Policy

REQUIRED = [
    "patient_name", "date_of_birth", "member_id", "service", "symptom_side", "symptom_duration",
    "drug", "dose", "route", "frequency", "drug_duration", "therapy", "therapy_duration",
    "allergy", "bladder_symptoms", "prior_mri", "straight_leg_raise",
]  # fmt: skip
WEEKS = {"day": 1 / 7, "week": 1, "month": 365.25 / 12 / 7, "year": 365.25 / 7}


class Evidence(BaseModel):
    source: str
    value: str
    surface: str
    quote: str


class Field(BaseModel):
    value: str
    evidence: list[Evidence]


class Reason(BaseModel):
    kind: str  # conflict, unclear, missing, low_confidence, red_flag, no_policy
    slot: str | None = None


class CriterionResult(BaseModel):
    id: str
    text: str
    met: bool | None  # None means the evidence is missing


class Packet(BaseModel):
    case_id: str
    status: str  # ready, needs_review or not_ready
    policy_id: str | None
    fields: dict[str, Field]
    criteria: list[CriterionResult]
    reasons: list[Reason]


def _weeks(value: str) -> float:
    number, unit = value.split()
    return float(number) * WEEKS[unit.rstrip("s")]


def _met(rule: dict, fields: dict[str, Field]) -> bool | None:
    needed = [rule["slot"], *rule.get("also", [])]
    if any(slot not in fields for slot in needed):
        return None
    value = fields[rule["slot"]].value
    if rule["type"] == "min_weeks":
        return _weeks(value) >= rule["weeks"]
    if rule["type"] == "equals":
        return value == rule["value"]
    raise ValueError(rule["type"])


def _same(a: str, b: str) -> bool:
    return a.rstrip("s") == b.rstrip("s")


def build_packet(case_id: str, sources: list[Extraction], policy: Policy | None) -> Packet:
    fields: dict[str, Field] = {}
    reasons: list[Reason] = []
    for slot in REQUIRED:
        found = [(s.source, s.facts[slot]) for s in sources if slot in s.facts]
        if any(slot in s.unclear for s in sources):
            reasons.append(Reason(kind="unclear", slot=slot))
        elif not found:
            reasons.append(Reason(kind="missing", slot=slot))
        elif any(not _same(found[0][1].value, f.value) for _, f in found):
            reasons.append(Reason(kind="conflict", slot=slot))
        elif all(f.low_confidence for _, f in found):
            reasons.append(Reason(kind="low_confidence", slot=slot))
        if found:
            fields[slot] = Field(
                value=found[0][1].value,
                evidence=[
                    Evidence(source=src, value=f.value, surface=f.surface, quote=f.quote)
                    for src, f in found
                ],
            )
    criteria: list[CriterionResult] = []
    if policy is None:
        reasons.append(Reason(kind="no_policy"))
    else:
        criteria = [
            CriterionResult(id=c.id, text=c.text, met=_met(c.rule, fields)) for c in policy.criteria
        ]
        if any(_met(c.rule, fields) for c in policy.red_flags):
            reasons.append(Reason(kind="red_flag"))
    if reasons:
        status = "needs_review"
    elif all(c.met for c in criteria):
        status = "ready"
    else:
        status = "not_ready"
    return Packet(
        case_id=case_id,
        status=status,
        policy_id=policy.id if policy else None,
        fields=fields,
        criteria=criteria,
        reasons=reasons,
    )
