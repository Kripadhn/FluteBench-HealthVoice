"""What each critical fact means, and how two wordings of it are compared.

This is the evaluator's own reading of a value. The system under test has a separate one,
so a mistake there cannot hide itself here.
"""

import re
from pathlib import Path

import yaml

from flutescribe.normalize import MONTH_NAMES, normalize

_SEVERITY = yaml.safe_load(
    (Path(__file__).resolve().parents[2] / "cases" / "severity.yaml").read_text(encoding="utf-8")
)
SEVERITY: dict[str, str] = {
    slot: level for level in ("critical", "major") for slot in _SEVERITY[level]
}
CLINICALLY_REVIEWED: bool = _SEVERITY["clinically_reviewed"]

SLOTS = {
    "patient_name": "text",
    "date_of_birth": "date",
    "member_id": "code",
    "service": "service",
    "symptom_side": "side",
    "symptom_duration": "duration",
    "drug": "text",
    "dose": "dose",
    "route": "route",
    "frequency": "frequency",
    "drug_duration": "duration",
    "therapy": "text",
    "therapy_duration": "duration",
    "allergy": "allergy",
    "bladder_symptoms": "polarity",
    "prior_mri": "polarity",
    "straight_leg_raise": "result",
}
assert set(SLOTS) == set(SEVERITY), "every fact needs a severity"

MONTHS = {m: i for i, m in enumerate(MONTH_NAMES, start=1)}
NEGATORS = {"no", "not", "never", "none", "without", "denies", "denied", "absent", "negative"}
# A yes/no fact is lost if the thing it is about disappears from the sentence.
ABOUT = {
    "bladder_symptoms": {"bladder", "absent", "present"},
    "prior_mri": {"mri", "absent", "present"},
}
FREQUENCIES = [
    (r"\b(4 times (a|per) day|4 times daily|qid|4/day)\b", "4/day"),
    (r"\b(3 times (a|per) day|3 times daily|tid|3/day)\b", "3/day"),
    (r"\b((twice|2 times) (a|per) day|(twice|2 times) daily|bid|2/day)\b", "2/day"),
    (r"\b(at bedtime|at night|every night|nightly|qhs|bedtime)\b", "bedtime"),
    (r"\b(once (a|per) day|1 time (a|per) day|once daily|every day|daily|qd|1/day)\b", "1/day"),
]


def canonical(slot: str, text: str) -> str | None:
    """The comparable form of a value, or None if the text does not state one."""
    kind = SLOTS[slot]
    if kind == "frequency" and re.fullmatch(r"\d/day", text.strip()):
        return text.strip()
    if kind == "date" and re.fullmatch(r"\d{4}-\d\d-\d\d", text.strip()):
        return text.strip()
    tokens = normalize(text)
    s = " ".join(tokens)
    if not s:
        return None
    match kind:
        case "text":
            return s
        case "code":
            return s.replace(" ", "")
        case "dose":
            m = re.search(r"\b(\d+(?:\.\d+)?) (mg|mcg|ml|g)\b", s)
            return f"{float(m[1]):g} {m[2]}" if m else None
        case "duration":
            m = re.search(r"\b(\d+(?:\.\d+)?) (day|week|month|year)s?\b", s)
            return f"{float(m[1]):g} {m[2]}" if m else None
        case "route":
            if re.search(r"\b(by mouth|oral|orally|po)\b", s):
                return "oral"
            m = re.search(r"\b(topical|topically|injection|injected|intravenous|patch)\b", s)
            return m[1] if m else None
        case "frequency":
            return next((v for p, v in FREQUENCIES if re.search(p, s)), None)
        case "side":
            sides = {t for t in tokens if t in ("left", "right")}
            return "both" if len(sides) == 2 else next(iter(sides), None)
        case "service":
            region = next((r for r in ("lumbar", "cervical", "thoracic", "knee") if r in s), None)
            return f"{region} mri" if region and "mri" in tokens else None
        case "allergy":
            if re.search(r"\b(no|not have|none|denies|nkda)\b", s):
                return "none"
            return re.sub(r"\b(allergic to|allergy|allergies|i am)\b", "", s).strip() or None
        case "polarity":
            if not ABOUT[slot] & set(tokens):
                return None
            return "absent" if NEGATORS & set(tokens) else "present"
        case "result":
            found = {t for t in tokens if t in ("positive", "negative")}
            return found.pop() if len(found) == 1 else None
        case "date":
            return _date(tokens)
    raise AssertionError(kind)


def _date(tokens: list[str]) -> str | None:
    for i, t in enumerate(tokens):
        nums = tokens[i + 1 : i + 3]
        if t in MONTHS and len(nums) == 2 and all(n.isdigit() for n in nums):
            return f"{int(nums[1]):04d}-{MONTHS[t]:02d}-{int(nums[0]):02d}"
    nums = [t for t in tokens if t.isdigit()]
    if len(nums) == 3 and len(nums[2]) == 4:  # month/day/year, as printed on US forms
        return f"{nums[2]}-{int(nums[0]):02d}-{int(nums[1]):02d}"
    return None
