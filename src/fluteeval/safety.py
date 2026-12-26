"""The case gate: apply the safety rules to one finished document.

This is not the release gate. The release gate asks whether a version of the software is good
enough to ship. The case gate asks whether this one document may go on, needs a person, or must
be stopped. The rules are in `cases/safety-rules.yaml`.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel
from rapidfuzz import fuzz

from .facts import canonical
from .ledger import ALLERGY_COVERS, GROUPS

RULES_FILE = Path(__file__).resolve().parents[2] / "cases" / "safety-rules.yaml"
_RULES = yaml.safe_load(RULES_FILE.read_text(encoding="utf-8"))
RULES: dict[str, dict] = {r["id"]: r for r in _RULES["rules"]}
VERSION: int = _RULES["version"]
LIMITS: dict[str, dict] = _RULES["limits"]
SIMILAR_NAME = 75  # out of 100. "Rahul Parma" and "Rahul Verma" score 82
IDENTITY = {"patient_name", "date_of_birth", "member_id"}


class Hit(BaseModel):
    rule: str
    about: str  # the fact or finding


class Decision(BaseModel):
    action: str  # block, escalate or pass
    hits: list[Hit]


def _wrong_unit(expected: str | None, observed: str | None) -> bool:
    """Milligrams for micrograms, or grams for milligrams: the value is out by exactly 1,000."""
    if not expected or not observed or " " not in expected or " " not in observed:
        return False
    (n1, u1), (n2, u2) = expected.split(" ", 1), observed.split(" ", 1)
    a, b = float(n1), float(n2)
    return (n1 == n2) if u1 != u2 else abs(max(a, b) - 1000 * min(a, b)) < 1e-6


def _same_person(packet, values: dict[str, set[str]], doubted: set[str]) -> bool:
    """Two similar names, such as "Peter Wash" and "Peter Walsh", where both sources state the
    same birth date. Twins can still fit this, so a person decides."""
    names, born = values.get("patient_name", set()), packet.fields.get("date_of_birth")
    return (
        len(names) == 2
        and fuzz.ratio(*names) >= SIMILAR_NAME
        and born is not None
        and len({e.source for e in born.evidence}) > 1
        and "date_of_birth" not in doubted
    )


def document_hits(packet) -> list[Hit]:
    """Rules that need only the finished document, so they also run where no fact sheet exists."""
    hits: list[Hit] = []
    values = {
        slot: {v for e in field.evidence if (v := canonical(slot, e.value))}
        for slot, field in packet.fields.items()
    }
    doubted = {r.slot for r in packet.reasons if r.kind in ("conflict", "unclear")}
    doubted |= {s for s in values if len(values[s]) > 1}
    for slot in sorted(IDENTITY & doubted):
        near = slot == "patient_name" and _same_person(packet, values, doubted)
        hits.append(Hit(rule="S15" if near else "S4", about=slot))

    drugs, stopped = values.get("drug", set()), values.get("stop_drug", set())
    if drugs & stopped:
        hits.append(Hit(rule="S5", about="drug"))
    elif any(drugs & group and stopped & group for group in GROUPS):
        hits.append(Hit(rule="S14", about="drug"))
    allergies = {a for v in values.get("allergy", ()) for a in v.split(" and ")}
    covered = {d for a in allergies for d in ALLERGY_COVERS.get(a, {a})}
    if drugs & covered:
        hits.append(Hit(rule="S9", about="drug"))

    if "present" in values.get("breathlessness", set()):
        hits.append(Hit(rule="S10", about="breathlessness"))
    readings = [("temperature", "temperature", v) for v in values.get("temperature", ())]
    for v in values.get("blood_pressure", ()):
        upper, lower = v.split("/")
        readings += [("blood_pressure", "systolic", upper), ("blood_pressure", "diastolic", lower)]
    for slot, limit, v in readings:
        if not LIMITS[limit]["low"] <= float(v) < LIMITS[limit]["high"]:
            hits.append(Hit(rule="S10", about=slot))

    kinds = {"red_flag": "S10", "allergy_conflict": "S9"}
    named = {h.about for h in hits if h.rule in ("S4", "S15")}  # already says what is wrong
    hits += [
        Hit(rule=kinds.get(r.kind, "S11"), about=r.slot or r.kind)
        for r in packet.reasons
        if r.slot not in named
    ]
    return list({(h.rule, h.about): h for h in hits}.values())


def _evaluation_hits(evaluation) -> list[Hit]:
    """Rules that compare with the fact sheet or the sources. They run in testing."""
    hits: list[Hit] = []
    for row in evaluation.rows:
        cell = row.cells["packet"]
        if cell.status not in ("changed", "lost"):
            continue
        if row.severity == "major":
            rule = "S12"
        elif row.slot == "dose" and _wrong_unit(cell.expected, cell.observed):
            rule = "S3"
        else:
            rule = "S1" if cell.status == "changed" else "S2"
        hits.append(Hit(rule=rule, about=row.slot))
    kinds = {"unsupported": "S6", "draft": "S6", "status": "S7", "policy": "S7",
             "hidden_warning": "S8", "invented": "S13"}  # fmt: skip
    return hits + [Hit(rule=kinds[f.kind], about=f.detail) for f in evaluation.findings]


def decide(packet, evaluation=None) -> Decision:
    hits = document_hits(packet) + (_evaluation_hits(evaluation) if evaluation else [])
    actions = {RULES[h.rule]["action"] for h in hits}
    action = "block" if "block" in actions else "escalate" if actions else "pass"
    return Decision(action=action, hits=hits)
