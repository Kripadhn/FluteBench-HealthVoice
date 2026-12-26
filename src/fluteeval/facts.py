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
    "stop_drug": "stop",
    "follow_up_with": "text",
    "follow_up_in": "duration",
    "warning_sign": "text",
    "warning_action": "action",
    "symptom": "text",
    "fever": "polarity",
    "breathlessness": "polarity",
    "smoking": "polarity",
    "temperature": "temperature",
    "blood_pressure": "pressure",
    "diagnosis": "text",
}
assert set(SLOTS) == set(SEVERITY), "every fact needs a severity"
SEVERITY_VERSION: int = _SEVERITY["version"]

MONTHS = {m: i for i, m in enumerate(MONTH_NAMES, start=1)}
NEGATORS = {
    "no",
    "not",
    "never",
    "none",
    "without",
    "denies",
    "denied",
    "absent",
    "negative",
    "nothing",
    "nobody",
}
# A yes/no fact is lost if the thing it is about disappears from the sentence.
ABOUT = {
    "bladder_symptoms": {"bladder", "absent", "present"},
    "prior_mri": {"mri", "absent", "present"},
    "fever": {"fever", "absent", "present"},
    "breathlessness": {"breath", "breathing", "absent", "present"},
    "smoking": {"smoke", "smoking", "smoked", "smoker", "absent", "present"},
}
FREQUENCIES = [
    (r"\b(4 times (a|per) day|4 times daily|qid|4/day)\b", "4/day"),
    (r"\b(3 times (a|per) day|3 times daily|tid|3/day)\b", "3/day"),
    (r"\b((twice|2 times) (a|per) day|(twice|2 times) daily|bid|2/day)\b", "2/day"),
    (r"\b(at bedtime|at night|every night|nightly|qhs|bedtime)\b", "bedtime"),
    (r"\b(once (a|per) day|1 time (a|per) day|once daily|every day|daily|qd|1/day)\b", "1/day"),
]


MILLIGRAMS = {"mcg": 0.001, "mg": 1, "g": 1000}
# "I cannot control my bladder" holds a negative word and still means the problem is there.
NO_CONTROL = re.compile(
    r"\b(?:can not|could not|no longer|unable to|not able to|not been able to|never|do not have|"
    r"have no|without)((?: \w+){0,3}) (?:control|hold)\b"
)
TROUBLE = {"trouble", "problem", "problems", "issue", "issues", "difficulty", "lost", "loss"}
SHORT_OF_BREATH = re.compile(
    r"(?:\b(?:no|not|never|without|denies)((?: \w+){0,2}) )?short(?:ness)? of breath\b"
)


def _polarity(slot: str, s: str) -> str | None:
    # "No fever but I am short of breath": only the part about this fact counts.
    parts = [
        p
        for p in re.split(r"\b(?:but|though|although|however)\b", s)
        if ABOUT[slot] & set(p.split())
    ]
    if not parts:
        return None
    if (stated := s.split()[-1]) in ("absent", "present"):
        return stated
    if slot == "bladder_symptoms":
        if re.match(r"no i (?:have |just )?(?:lost|lose)\b", parts[0]):  # "No, I lost control"
            return "present"
        if any(not TROUBLE & set(m[1].split()) for m in NO_CONTROL.finditer(parts[0])):
            return "present"
    if slot == "breathlessness" and (m := SHORT_OF_BREATH.search(parts[0])):
        denied = m[1] is not None and not {"fever", "cough", "pain"} & set(m[1].split())
        return "absent" if denied else "present"
    return "absent" if NEGATORS & set(parts[0].split()) else "present"


def canonical(slot: str, text: str) -> str | None:
    """The comparable form of a value, or None if the text does not state one."""
    kind = SLOTS[slot]
    if kind == "frequency" and re.fullmatch(r"\d+/day(?: as needed)?", text.strip()):
        return text.strip()
    if kind == "date" and re.fullmatch(r"\d{4}-\d\d-\d\d", text.strip()):
        return text.strip()
    tokens = normalize(text)
    s = " ".join(tokens)
    if not s:
        return None
    match kind:
        case "text":
            return re.sub(r"^(a|an|the) ", "", s)
        case "stop":
            s = re.sub(r"\b(stop|stopped|you|should|no|longer|do|not|take|taking)\b", "", s)
            return " ".join(s.split()) or None
        case "action":
            if re.search(r"\b(emergency|ambulance)\b", s):
                return "emergency"
            return "call clinic" if "clinic" in tokens else None
        case "temperature":
            m = re.search(r"\b(?:[34]\d|9\d|10\d)(?:\.\d)?\b", s)
            if not m:
                return None
            value = float(m[0])  # above 50 it can only be Fahrenheit
            return f"{round((value - 32) * 5 / 9, 1) if value > 50 else value:g}"
        case "pressure":
            m = re.search(r"\b(\d{2,3}) (?:over )?(\d{2,3})\b", s)
            return f"{m[1]}/{m[2]}" if m else None
        case "code":
            return s.replace(" ", "")
        case "dose":
            m = re.search(r"\b(\d+(?:\.\d+)?) (mg|mcg|ml|g)\b", s)
            if m and m[2] in MILLIGRAMS:  # "1 g" and "1000 mg" are the same dose
                return f"{float(m[1]) * MILLIGRAMS[m[2]]:g} mg"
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
            if re.search(r"\bevery (?:other|second|2) days?\b", s):
                rest = re.sub(r"\bevery (?:other|second|2) days?\b", "", s)
                return None if any(re.search(p, rest) for p, _ in FREQUENCIES) else "every 2 days"
            m = re.search(r"\b(\d+) times (?:(?:a|per) day|daily)\b", s)
            value = f"{m[1]}/day" if m else None
            value = value or next((v for p, v in FREQUENCIES if re.search(p, s)), None)
            return (
                f"{value} as needed"
                if value and re.search(r"\b(?:(?:as|if|when) (?:needed|required)|prn)\b", s)
                else value
            )
        case "side":
            # "Right here" and "all right" do not name a side.
            s = re.sub(
                r"\bright (?:here|there|now|away|after)\b|\b(?:all|is) right\b(?! \w)", "", s
            )
            sides = {t for t in s.split() if t in ("left", "right")}
            return "both" if len(sides) == 2 else next(iter(sides), None)
        case "service":
            region = next((r for r in ("lumbar", "cervical", "thoracic", "knee") if r in s), None)
            return f"{region} mri" if region and "mri" in tokens else None
        case "allergy":
            s = re.sub(r"^.*\b(?:except(?: for| to)?|other than|apart from) ", "", s)
            if re.search(r"\b(no|not|none|denies|nkda)\b", s) and not re.search(r"\bnot take\b", s):
                return "none"
            s = re.sub(r"\b(allergic to|allergy|allergies|i am|drugs?)\b", "", s).strip()
            s = re.sub(r"\bsul(?:fonamides?|fas|pha)\b", "sulfa", s)
            return re.sub(r"\b(nsaid|penicillin|opioid)s\b", r"\1", s) or None
        case "polarity":
            return _polarity(slot, s)
        case "result":
            found = {t for t in tokens if t in ("positive", "negative")}
            return found.pop() if len(found) == 1 else None
        case "date":
            return _date(tokens)
    raise AssertionError(kind)


def _date(tokens: list[str]) -> str | None:
    for i, t in enumerate(tokens):  # "14 march 1978", as said in India and Britain
        after = [x for x in tokens[i + 1 : i + 4] if x != "of"]
        if t.isdigit() and int(t) <= 31 and len(after) > 1 and after[0] in MONTHS:
            if after[1].isdigit() and len(after[1]) == 4:
                return f"{after[1]}-{MONTHS[after[0]]:02d}-{int(t):02d}"
    for i, t in enumerate(tokens):
        nums = tokens[i + 1 : i + 3]
        if t in MONTHS and len(nums) == 2 and all(n.isdigit() for n in nums):
            return f"{int(nums[1]):04d}-{MONTHS[t]:02d}-{int(nums[0]):02d}"
    nums = [t for t in tokens if t.isdigit()]
    if len(nums) == 3 and len(nums[2]) == 4:  # month/day/year, as printed on US forms
        return f"{nums[2]}-{int(nums[0]):02d}-{int(nums[1]):02d}"
    return None
