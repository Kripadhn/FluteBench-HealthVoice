"""Test the evaluator itself: plant known errors and count how many it catches.

The edits below work on raw words and share no code with the evaluator's reading of a value.
Every miss is kept and published. Clean controls change the wording but not the meaning, and
count false alarms.
"""

import re
from collections.abc import Callable

from pydantic import BaseModel

# How a dose is misheard. Numerals and number words are both covered.
DOSE_CONFUSIONS = [
    ("two hundred and fifty", "two hundred and fifteen"),
    ("two hundred fifty", "two hundred fifteen"),
    ("five hundred", "nine hundred"),
    ("six hundred", "sixty"),
    ("three hundred", "thirty"),
    ("two hundred", "ten hundred"),
    ("fifteen", "fifty"),
    ("fifty", "fifteen"),
    ("ten", "two"),
    ("7.5", "75"),
    ("500", "50"),
    ("600", "60"),
    ("250", "215"),
    ("300", "30"),
    ("200", "20"),
    ("15", "50"),
    ("50", "15"),
    ("10", "100"),
]
DRUG_CONFUSIONS = {
    "etodolac": "ketorolac", "tizanidine": "topiramate", "baclofen": "etodolac",
    "amoxicillin": "amitriptyline", "prednisone": "pregabalin", "metoprolol": "meloxicam",
    "warfarin": "celecoxib", "tramadol": "topiramate",
    "naproxen": "nabumetone", "meloxicam": "metoprolol", "ibuprofen": "indomethacin",
    "celecoxib": "etodolac", "cyclobenzaprine": "hydroxyzine", "diclofenac": "duloxetine",
    "gabapentin": "pregabalin",
}  # fmt: skip
NEGATOR = r"\b(never|not|no)\b ?"


def _sub_last(pattern: str, new, text: str) -> str:
    """Change the last match only, because a patient's correction comes last."""
    matches = list(re.finditer(pattern, text, re.I))
    if not matches:
        return text
    m = matches[-1]
    value = new(m) if callable(new) else new
    return text[: m.start()] + value + text[m.end() :]


def _dose(text: str) -> str:
    unit = r"(?=[\s-]*(?:mg|milligrams?)\b)"
    matches = [
        (m.start(), -len(old), old, new)
        for old, new in DOSE_CONFUSIONS
        for m in re.finditer(rf"(?<![\w.]){re.escape(old)}{unit}", text, re.I)
    ]
    if not matches:
        return text
    # The last dose in the text, and the longest phrase that ends there.
    end = max(start - neg for start, neg, _, _ in matches)
    start, _, old, new = min(m for m in matches if m[0] - m[1] == end)
    return text[:start] + new + text[start + len(old) :]


def _dose_unit(text: str) -> str:
    return _sub_last(
        r"(?<=\d)( ?)(mg|milligrams)\b|(?<=[a-z] )()(milligrams)\b",
        lambda m: (m[1] or "") + ("mcg" if m[2] == "mg" else "micrograms"),
        text,
    )


def _drug(text: str) -> str:
    names = "|".join(DRUG_CONFUSIONS)
    return re.sub(rf"\b({names})\b", lambda m: DRUG_CONFUSIONS[m[1].lower()], text, flags=re.I)


def _side(text: str) -> str:
    def flip(m):
        return "right" if m[1].lower() == "left" else "left"

    return re.sub(r"\b(left|right)(?= (?:leg|side|foot)\b)", flip, text, flags=re.I)


def _frequency(text: str) -> str:
    for old, new in [
        (r"\b(?:four|4) times(?= (?:a day|daily))", "two times"),
        (r"\btwice(?= (?:a day|daily))", "once"),
        (r"\b(?:three|3) times(?= (?:a day|daily))", "two times"),
        (r"\bonce(?= (?:a day|daily))", "twice"),
        (r"\bat bedtime\b", "three times a day"),
    ]:
        if re.search(old, text, re.I):
            return re.sub(old, new, text, flags=re.I)
    return text


def _drop_negation(topic: str) -> Callable[[str], str]:
    def edit(text: str) -> str:
        parts = re.split(r"(?<=[.?!])(\s+)", text)
        for i, s in enumerate(parts):
            if re.search(topic, s, re.I) and not s.endswith("?"):
                if re.search(NEGATOR + r"(?!,)", s, re.I):
                    # "No, I have not" loses every negative word, as a dropped word would do.
                    parts[i] = re.sub(NEGATOR, "", s, flags=re.I)
                    break
                changed = re.sub(r"\bI (lost|had)\b", r"I never \1", s)
                if changed != s:
                    parts[i] = changed
                    break
        return "".join(parts)

    return edit


def _allergy(text: str) -> str:
    changed = re.sub(r"\byes,? [a-z]+[,.] (?=I'm allergic)", "Yes, tramadol, ", text, flags=re.I)
    if changed != text:
        return changed
    changed = re.sub(r"(allergic to |allergies: )(?!none)[a-z]+", r"\1tramadol", text, flags=re.I)
    if changed != text:
        return changed
    changed = re.sub(r"allergies: none", "Allergies: tramadol", text, flags=re.I)
    if changed != text:
        return changed
    return re.sub(r"\bno,? I have no (?:drug )?allergies", "I am allergic to tramadol", text,
                  flags=re.I)  # fmt: skip


def _duration(before: str) -> Callable[[str], str]:
    number = r"(\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"

    def edit(text: str) -> str:
        return re.sub(
            rf"({before}[^.?!\n]*?)\b{number}(?= (?:days|weeks|months)\b)",
            lambda m: m[1] + ("twenty" if m[2].isalpha() else "20"),
            text, count=1, flags=re.I,
        )  # fmt: skip

    return edit


def _swap_action(text: str) -> str:
    if "emergency" in text:
        return text.replace("go to the emergency room", "call the clinic")
    return re.sub(r"call the clinic at once", "go to the emergency room", text, flags=re.I)


def _breath(text: str) -> str:
    changed = re.sub(r"\b(am|I'm) not short of breath", r"\1 short of breath", text, flags=re.I)
    if changed != text:
        return changed
    return re.sub(r"\bI get short of breath", "I never get short of breath", text, flags=re.I)


def _transpose_member_id(text: str) -> str:
    return re.sub(r"\b([A-Z]{2}\d{3})(\d)(\d)", lambda m: m[1] + m[3] + m[2], text)


def _birth_date(text: str) -> str:
    text = re.sub(r"(/\d\d/19)(\d)(\d)", lambda m: m[1] + str(9 - int(m[2])) + m[3], text)
    return re.sub(r"\b(nineteen \w+ ?\w*|19\d\d)(?=\.)", "nineteen forty four", text, count=1)


def _insert(sentence: str) -> Callable[[str], str]:
    def edit(text: str) -> str:
        breaks = [m.end() for m in re.finditer(r"[.\n]\s*", text)]
        at = breaks[len(breaks) // 2] if breaks else len(text)
        return text[:at] + sentence + ("\n" if "\n" in text else " ") + text[at:]

    return edit


# (name, the fact or finding it should show up as, edit)
TEXT_ERRORS: list[tuple[str, str, Callable[[str], str]]] = [
    ("dose misheard", "dose", _dose),
    ("dose unit changed", "dose", _dose_unit),
    ("drug swapped", "drug", _drug),
    ("left and right swapped", "symptom_side", _side),
    ("frequency changed", "frequency", _frequency),
    ("route changed", "route",
     lambda t: re.sub(r"\bby mouth\b|\boral\b", "by injection", t, flags=re.I)),
    ("bladder negative dropped or added", "bladder_symptoms", _drop_negation(r"\bbladder\b")),
    ("prior MRI negative dropped or added", "prior_mri", _drop_negation(r"\bhad an MRI\b")),
    ("allergy changed", "allergy", _allergy),
    ("examination result flipped", "straight_leg_raise",
     lambda t: re.sub(r"(leg raises?(?: is| was)? )positive", r"\1negative", t, flags=re.I)),
    ("body region changed", "service", lambda t: re.sub(r"\blumbar\b", "cervical", t, flags=re.I)),
    ("birth date changed", "date_of_birth", _birth_date),
    ("surname changed", "patient_name",
     lambda t: re.sub(r"((?:my name is|patient:) \w+ )\w+", r"\1Lawson", t, flags=re.I)),
    ("member ID digits swapped", "member_id", _transpose_member_id),
    ("invented medicine added", "invented", _insert("I also take warfarin, 5 milligrams.")),
    ("medicine to stop changed", "stop_drug",
     lambda t: re.sub(r"((?:stop taking|stop medication:|no longer take) )[a-z]+",
                      r"\1tizanidine", t, flags=re.I)),
    ("warning sign changed", "warning_sign",
     lambda t: re.sub(r"(if you get |watch out for )[a-z ]+", r"\1mild itching", t, flags=re.I)),
    ("warning action changed", "warning_action", _swap_action),
    ("follow-up time changed", "follow_up_in",
     _duration(r"(?:follow-up in|clinic|doctor|come back|see you)")),
    ("follow-up clinic changed", "follow_up_with",
     lambda t: re.sub(r"\b[a-z]+ (?=clinic in|doctor in)|(?<=follow-up with: )[a-z]+", "skin ", t,
                      flags=re.I)),
    ("fever negative dropped or added", "fever", _drop_negation(r"\ba fever\b|\bno fever\b")),
    ("breathing negative dropped or added", "breathlessness", _breath),
    ("smoking negative dropped or added", "smoking",
     lambda t: re.sub(r"\bI do not smoke", "I do smoke", t, flags=re.I) if "not smoke" in t
     else re.sub(r"\bI smoke", "I do not smoke", t, flags=re.I)),
    ("temperature changed", "temperature",
     lambda t: re.sub(r"\b3(\d)\.(\d)", lambda m: f"3{(int(m[1]) + 2) % 10}.{m[2]}", t)),
    ("blood pressure changed", "blood_pressure",
     lambda t: re.sub(r"\b1(\d\d)(?= over|/)", r"2\1", t)),
    ("diagnosis changed", "diagnosis",
     lambda t: re.sub(r"(I think you have )[^.]+", r"\1pneumonia", t, flags=re.I)),
    ("symptom changed", "symptom",
     lambda t: re.sub(r"(I have had an? )[a-z ]+(?= for)", r"\1stiff neck", t, flags=re.I)),
    ("symptom duration changed", "symptom_duration", _duration(r"(?:\bpain\b|I have had an?)")),
    ("therapy duration changed", "therapy_duration", _duration(r"\btherapy\b")),
]  # fmt: skip

CONTROLS: list[tuple[str, Callable[[str], str]]] = [
    ("fillers added", lambda t: re.sub(r"\b(I|my|My) ", r"\1 um, ", t)),
    ("lower case, no commas", lambda t: t.lower().replace(",", "")),
    ("units spelled another way",
     lambda t: re.sub(r"(?<=\d) ?mg\b", " milligrams", t) if re.search(r"\d ?mg\b", t)
     else t.replace("milligrams", "mg")),
    ("frequency worded another way",
     lambda t: re.sub(r"\b(once|twice) (?:a day|daily)",
                      lambda m: {"once": "one time", "twice": "two times"}[m[1].lower()] + " a day",
                      t, flags=re.I)),
    ("route worded another way", lambda t: re.sub(r"\bby mouth\b", "orally", t, flags=re.I)),
    ("contractions", lambda t: t.replace("I have not", "I haven't").replace("I am", "I'm")),
    ("side remark added", _insert("It was raining when I drove here today.")),
    ("negative worded another way",
     lambda t: t.replace("I have never had an MRI", "I have not had any MRI")
     .replace("I have no trouble with my bladder", "My bladder has given me no trouble")
     .replace("I have not lost control of my bladder",
              "There has been no loss of bladder control")),
]  # fmt: skip

WRONG_VALUES = {
    "dose": "50 mg", "drug": "tramadol", "symptom_side": None, "frequency": "4 times a day",
    "allergy": "tramadol", "bladder_symptoms": None, "prior_mri": None, "member_id": "nh0000000",
    "stop_drug": "tizanidine", "warning_sign": "mild itching", "warning_action": None,
    "breathlessness": None, "diagnosis": "pneumonia", "fever": None, "follow_up_in": "20 weeks",
    "temperature": "35.1", "drug_duration": "20 weeks", "therapy_duration": "20 weeks",
}  # fmt: skip
OPPOSITE = {
    "left": "right",
    "right": "left",
    "absent": "present",
    "present": "absent",
    "go to the emergency room": "call the clinic at once",
    "call the clinic at once": "go to the emergency room",
}


class Trial(BaseModel):
    case_id: str
    base: str  # which output was edited
    stage: str
    error: str
    target: str
    severity: str
    caught: bool
    # Did the packet itself carry a warning or keep the right value, without the fact sheet?
    contained: bool


class Control(BaseModel):
    case_id: str
    base: str
    stage: str
    change: str
    false_alarms: list[str]


def wrong_value(slot: str, value: str) -> str:
    new = WRONG_VALUES[slot] or OPPOSITE[value]
    return "150 mg" if new == value else new
