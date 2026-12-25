"""A scripted interviewer and a simulated patient.

They write a new consultation from a fact sheet. Every wording that states a fact is marked,
and the case loader checks it against the sheet, so the patient cannot invent a critical fact.

The wordings are in `cases/wordings.yaml`. Locked cases have their own wordings and fact sheets,
kept outside this repository, so a rule written for the wording here gets no credit on them.
"""

import random
from pathlib import Path

import yaml

from .cases import CASES

FORMS = {
    "prior_auth": [
        ("Patient", "patient_name"), ("Date of birth", "date_of_birth"), ("Member ID", "member_id"),
        ("Requested service", "service"), ("Medication tried", "drug"), ("Dose", "dose"),
        ("Route", "route"), ("Frequency", "frequency"), ("Medication duration", "drug_duration"),
        ("Conservative care", "therapy"), ("Therapy duration", "therapy_duration"),
        ("Allergies", "allergy"),
    ],
    "discharge": [
        ("Patient", "patient_name"), ("Date of birth", "date_of_birth"), ("New medication", "drug"),
        ("Dose", "dose"), ("Route", "route"), ("Frequency", "frequency"),
        ("Medication duration", "drug_duration"), ("Stop medication", "stop_drug"),
        ("Allergies", "allergy"), ("Follow-up with", "follow_up_with"),
        ("Follow-up in", "follow_up_in"),
    ],
}  # fmt: skip
TITLES = {"prior_auth": "IMAGING REFERRAL FORM", "discharge": "DISCHARGE MEDICATION ORDER"}
MONTHS = ("January February March April May June July August September October November "
          "December").split()  # fmt: skip
SPOKEN = {
    "oral": ["by mouth"], "2/day": ["twice a day", "two times a day"], "1/day": ["once a day"],
    "3/day": ["three times a day"], "4/day": ["four times a day"], "bedtime": ["at bedtime"],
}  # fmt: skip


def _spoken(slot: str, value: str, rng: random.Random, accent: str) -> str:
    if slot == "date_of_birth":
        y, m, d = value.split("-")
        month = MONTHS[int(m) - 1]
        return f"{int(d)} {month} {y}" if accent == "indian" else f"{month} {int(d)}, {y}"
    if slot == "dose":
        return value.replace(" mg", " milligrams").replace(" mcg", " micrograms")
    if slot in ("route", "frequency"):
        return rng.choice(SPOKEN[value])
    return value


def _printed(slot: str, value: str) -> str:
    if slot == "date_of_birth":
        y, m, d = value.split("-")
        return f"{m}/{d}/{y}"
    if slot == "service":
        return "MRI of the lumbar spine without contrast"
    if slot == "route":
        return "By mouth"
    if slot == "frequency":
        return {"1/day": "Once daily", "2/day": "Twice daily", "3/day": "Three times daily",
                "4/day": "Four times daily", "bedtime": "At bedtime"}[value]  # fmt: skip
    if (
        slot in ("member_id", "patient_name", "dose")
        or "duration" in slot
        or slot == "follow_up_in"
    ):
        return value
    return value.capitalize()


def _fill(line: str, facts: dict, rng: random.Random, accent: str) -> str:
    """Put the fact sheet's value into each marked place."""
    for slot, value in facts.items():
        said = _spoken(slot, value, rng, accent)
        line = line.replace("{" + slot + "}", "{" + slot + "|" + said + "}")
        for name, key in (("DRUG", "drug"), ("STOP", "stop_drug"), ("RESULT", "straight_leg_raise"),
                          ("TEMP", "temperature")):  # fmt: skip
            if slot == key:
                line = line.replace(name, value.capitalize() if name == "DRUG" else value)
        if slot == "blood_pressure":
            line = line.replace("BP", value.replace("/", " over "))
    return line


def write_case(spec: dict, words: dict) -> dict:
    """Turn one fact sheet with settings into a complete case."""
    facts, accent, workflow = spec["facts"], spec["accent"], spec["workflow"]
    rng = random.Random(spec["id"])

    def turn(block: dict) -> list[str]:
        return ["C: " + rng.choice(block["ask"]), "P: " + rng.choice(block["answer"])]

    allergy = words["no_allergy" if facts["allergy"] == "none" else "allergy"]
    if workflow == "prior_auth":
        script = [x for block in words["prior_auth"]["open"] for x in turn(block)]
        script += turn(allergy) + turn(words["bladder_symptoms"][facts["bladder_symptoms"]])
        script += turn(words["prior_mri"][facts["prior_mri"]])
        script.append("C: " + rng.choice(words["prior_auth"]["exam"]))
    else:
        script = []
        slots = {"FEVER": "fever", "BREATH": "breathlessness", "SMOKE": "smoking"}
        for line in words[workflow]:
            if line == "ALLERGY":
                script += turn(allergy)
            elif line in slots:
                slot = slots[line]
                script.append("P: " + rng.choice(words[slot][facts[slot]]))
            else:
                script.append(line)
    script = [_fill(line, facts, rng, accent) for line in script]

    document = []
    if workflow in FORMS:
        printed = facts | spec.get("document_facts", {})
        document = [TITLES[workflow]]
        if spec.get("payer"):
            document.append(f"Payer: {spec['payer']}")
        document += [
            f"{label}: {{{slot}|{_printed(slot, printed[slot])}}}"
            for label, slot in FORMS[workflow]
            if slot not in spec.get("not_on_form", [])
        ]
        document += [*spec.get("form_notes", []), "Signed: J. Example, MD (synthetic record)"]
    keep = ("id", "workflow", "split", "accent", "title", "tests", "payer", "request_date",
            "voices", "expected", "facts", "document_facts")  # fmt: skip
    case = {k: spec[k] for k in keep if k in spec}
    return case | {"origin": "synthetic", "script": script, "document": document}


def write_all(folder: Path = CASES) -> int:
    specs = yaml.safe_load((folder / "fact-sheets.yaml").read_text(encoding="utf-8"))
    words = yaml.safe_load((folder / "wordings.yaml").read_text(encoding="utf-8"))
    for spec in specs:
        out = folder / spec["id"] / "case.yaml"
        out.parent.mkdir(exist_ok=True)
        text = yaml.safe_dump(
            write_case(spec, words), sort_keys=False, allow_unicode=True, width=100
        )
        out.write_text(text, encoding="utf-8", newline="\n")
    return len(specs)
