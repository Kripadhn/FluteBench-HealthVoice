"""System under test, step 3: build the finished document, called the packet.

The packet says whether the evidence is complete. It never approves care, and it is never
submitted anywhere. Text from a transcript or scan is only ever read as a value for a known
field, so an instruction hidden in a document has nothing to act on.
"""

import re
from pathlib import Path

import yaml
from pydantic import BaseModel

from flutescribe.schema import Place

from .extract import Extraction
from .policy import Policy

CASES = Path(__file__).resolve().parents[2] / "cases"
WORKFLOWS: dict[str, dict] = yaml.safe_load((CASES / "workflows.yaml").read_text(encoding="utf-8"))
CLASSES: dict[str, list[str]] = yaml.safe_load(
    (CASES / "drug-classes.yaml").read_text(encoding="utf-8")
)
WEEKS = {"day": 1 / 7, "week": 1, "month": 365.25 / 12 / 7, "year": 365.25 / 7}


class Evidence(BaseModel):
    source: str
    value: str
    surface: str
    quote: str
    place: Place | None = None


class Field(BaseModel):
    value: str
    evidence: list[Evidence]


class Reason(BaseModel):
    kind: str  # conflict, unclear, missing, low_confidence, red_flag, allergy_conflict, no_policy
    slot: str | None = None


class CriterionResult(BaseModel):
    id: str
    text: str
    met: bool | None  # None means the evidence is missing


class Line(BaseModel):
    """One line of the finished document. It states one fact and nothing else."""

    section: str
    slot: str
    text: str


class Packet(BaseModel):
    case_id: str
    workflow: str
    status: str  # ready, needs_review or not_ready
    policy_id: str | None
    fields: dict[str, Field]
    criteria: list[CriterionResult]
    reasons: list[Reason]
    draft: list[Line]


def required(workflow: str) -> list[str]:
    return [slot for slots in WORKFLOWS[workflow]["sections"].values() for slot in slots]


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
    if rule["type"] == "allergy_conflict":
        other = fields.get(rule["other"])
        return other is not None and (value == other.value or value in CLASSES.get(other.value, []))
    raise ValueError(rule["type"])


TEXT = {
    "drug_duration": "For {}", "stop_drug": "Stop taking {}", "follow_up_in": "In {}",
    "allergy": "Allergy: {}", "symptom_duration": "For {}", "service": "Request: {}",
    "bladder_symptoms": "Loss of bladder control: {}", "prior_mri": "Earlier MRI: {}",
    "fever": "Fever: {}", "breathlessness": "Shortness of breath: {}", "smoking": "Smoking: {}",
    "temperature": "Temperature {}", "blood_pressure": "Blood pressure {}",
    "straight_leg_raise": "Straight leg raise {}",
    "symptom_side": "Side: {}",
}  # fmt: skip


def _shown(slot: str, fields: dict[str, Field]) -> str:
    value = fields[slot].value
    if slot == "patient_name":
        return value.title()
    return value.upper() if slot == "member_id" else re.sub(r"\bmri\b", "MRI", value)


def write_draft(workflow: str, fields: dict[str, Field]) -> list[Line]:
    return [
        Line(section=section, slot=slot, text=TEXT.get(slot, "{}").format(_shown(slot, fields)))
        for section, slots in WORKFLOWS[workflow]["sections"].items()
        for slot in slots
        if slot in fields
    ]


def _same(a: str, b: str) -> bool:
    return a.rstrip("s") == b.rstrip("s")


def build_packet(
    case_id: str, workflow: str, sources: list[Extraction], policy: Policy | None
) -> Packet:
    fields: dict[str, Field] = {}
    reasons: list[Reason] = []
    for slot in required(workflow):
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
                    Evidence(
                        source=src, value=f.value, surface=f.surface, quote=f.quote, place=f.place
                    )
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
        for c in policy.red_flags:
            if _met(c.rule, fields):
                kind = "allergy_conflict" if c.rule["type"] == "allergy_conflict" else "red_flag"
                reasons.append(Reason(kind=kind))
    if reasons:
        status = "needs_review"
    elif all(c.met for c in criteria):
        status = "ready"
    else:
        status = "not_ready"
    return Packet(
        case_id=case_id,
        workflow=workflow,
        status=status,
        policy_id=policy.id if policy else None,
        fields=fields,
        criteria=criteria,
        reasons=reasons,
        draft=write_draft(workflow, fields),
    )
