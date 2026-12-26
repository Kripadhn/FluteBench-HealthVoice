"""System under test, step 1: pull the facts out of a transcript or a scanned form.

This is a rules baseline. It is free, repeatable and easy to read, and it is written for the
wording used in these cases. A language-model extractor can replace it behind the same output.
When it cannot read a fact it leaves it out. It never guesses.
"""

import re
from pathlib import Path

import yaml
from pydantic import BaseModel

from flutescribe.normalize import MONTH_NAMES, normalize
from flutescribe.schema import Place, Transcript

DRUGS = set(
    yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "cases" / "drugs.yaml").read_text(encoding="utf-8")
    )
)
CORRECTION = re.compile(r"\b(sorry|i mean|correction|actually|make that)\b")
NEGATION = re.compile(r"\b(no|not|never|nobody|denies|without)\b")

DOSE = r"\d+(?:\.\d+)? (?:mg|mcg|ml|g)\b"
DURATION = r"\d+(?:\.\d+)? (?:day|week|month|year)s?\b"
ROUTE = {
    r"by mouth|orally|oral|po": "oral",
    r"topically|topical": "topical",
    r"injection": "injection",
}
FREQUENCY = {
    r"every (?:other|second|2) days?": "every other day",
    r"(?:4 times|four times) (?:a|per) day|(?:4|four) times daily": "4 times a day",
    r"(?:3 times|three times) (?:a|per) day|(?:3|three) times daily": "3 times a day",
    r"(?:twice|2 times) (?:a|per) day|(?:twice|2 times) daily": "twice a day",
    r"at bedtime|at night|every night": "at bedtime",
    r"once (?:a|per) day|once daily|every day": "once a day",
}


class Found(BaseModel):
    value: str
    surface: str  # the exact normalized words the value came from
    quote: str  # the sentence or line it was read from
    place: Place | None = None  # where that sentence or line is in the source
    low_confidence: bool = False


class Extraction(BaseModel):
    source: str
    facts: dict[str, Found] = {}
    unclear: list[str] = []  # stated twice with different values


class _Sentence:
    def __init__(self, words):
        self.tokens = words
        self.quote = " ".join(w.text for w in words)
        self.place = Place.around([w.place for w in words])
        self.norm = " ".join(normalize(self.quote))
        self.question = self.quote.endswith("?")


def _sentences(t: Transcript) -> list[_Sentence]:
    out, current = [], []
    for w in t.tokens:
        current.append(w)
        if w.text[-1] in ".?!":
            out.append(_Sentence(current))
            current = []
    if current:
        out.append(_Sentence(current))
    return [s for s in out if s.norm]


def _date(s: str) -> str | None:
    m = re.search(rf"\b({'|'.join(MONTH_NAMES)}) (\d{{1,2}}) (\d{{4}})\b", s)
    if m:
        month, day, year = MONTH_NAMES.index(m[1]) + 1, int(m[2]), int(m[3])
    elif m := re.search(rf"\b(\d{{1,2}}) (?:of )?({'|'.join(MONTH_NAMES)}) (\d{{4}})\b", s):
        month, day, year = MONTH_NAMES.index(m[2]) + 1, int(m[1]), int(m[3])
    elif m := re.search(r"\b(\d{1,2}) (\d{1,2}) (\d{4})\b", s):
        month, day, year = int(m[1]), int(m[2]), int(m[3])
    else:
        return None
    if not (1900 <= year <= 2026 and 1 <= month <= 12 and 1 <= day <= 31):
        return None
    return f"{year}-{month:02d}-{day:02d}"


def _lookup(table: dict[str, str], s: str) -> list[tuple[str, str]]:
    for pattern, value in table.items():
        if m := re.search(rf"\b(?:{pattern})\b", s):
            return [(value, m[0])]
    return []


def _frequency(s: str) -> list[tuple[str, str]]:
    """How often. "Twice a day every other day" has no single answer, so it gives none."""
    found = _lookup(FREQUENCY, s)
    if (
        found
        and found[0][0] == "every other day"
        and _lookup(FREQUENCY, s.replace(found[0][1], ""))
    ):
        return []
    return found


EXCEPTION = re.compile(r"\b(?:except|other than|apart from)\b")


def _cannot_control(clause: str) -> bool:
    """ "I cannot control it" is a problem. "I have not lost control" and "no trouble" are not."""
    hits = re.finditer(
        r"\b(?:(?:can|could) not|no longer|(?:unable|not able|not been able) to|never|do not have|"
        r"have no|without)(.*?)\b(?:control|hold)\b",
        clause,
    )
    if re.match(r"no i (?:have |just )?(?:lost|lose)\b", clause):  # "No, I lost control"
        return True
    return any(
        not re.search(r"\b(?:los[st]\w*|trouble|problems?|issues?|diff\w+)\b", m[1]) for m in hits
    )


def _celsius(value: str) -> str:
    """A body temperature above 50 can only be Fahrenheit."""
    return value if float(value) <= 50 else f"{(float(value) - 32) * 5 / 9:.1f}"


def _as_needed(s: str) -> str:
    return " as needed" if re.search(r"\b(?:(?:as|if|when) (?:needed|required)|prn)\b", s) else ""


SINGULAR = {"nsaids": "nsaid", "penicillins": "penicillin", "opioids": "opioid",
            "sulfas": "sulfa", "sulfonamide": "sulfa", "sulfonamides": "sulfa"}  # fmt: skip
ALLERGENS = DRUGS | set(SINGULAR) | set(SINGULAR.values()) | {"latex", "iodine"}
FOLLOW_UP = r"\b(?:the|your) ((?:[a-z]+ )?(?:clinic|doctor)) in (\d+ (?:day|week|month)s?)\b"
ACTION = r"(go to the emergency room|call the clinic at once)"


NOT_SHORT_OF_BREATH = re.compile(r"\b(?:not|never)(?: (?!fever|cough)\w+){0,2} short of breath\b")


def _follow_up_and_visit(n: str, s: _Sentence, add, add_yes_no) -> None:
    """Facts used by the discharge and clinical note workflows."""
    if m := re.search(FOLLOW_UP, n):
        add("follow_up_with", m[1], m[1], s)
        add("follow_up_in", m[2], m[2], s)
    elif m := re.search(rf"\bcome back in ({DURATION})", n):
        add("follow_up_in", m[1], m[1], s)
    if m := re.search(rf"\bif you get (.+?) {ACTION}\b", n):
        add("warning_sign", m[1], m[1], s)
        add("warning_action", m[2], m[2], s)
    if m := re.search(rf"\bi have had (?:a |an )?([a-z ]+?) for ({DURATION})", n):
        add("symptom", m[1], m[1], s)
        add("symptom_duration", m[2], m[2], s)
    if re.search(r"\bfever\b", n) and not re.search(r"\bif you\b", n):
        add_yes_no("fever", "fever", n, s)
    if re.search(r"\bshort of breath\b", n):
        if NOT_SHORT_OF_BREATH.search(n):
            add("breathlessness", "absent", "not short of breath", s)
        else:
            add("breathlessness", "present", "short of breath", s)
    if re.search(r"\bi (?:do not )?smoke\b", n):
        add_yes_no("smoking", "smoke", n, s)
    if m := re.search(r"\btemperature (?:is|was|of) (\d{2,3}(?:\.\d)?)\b", n):
        add("temperature", _celsius(m[1]), m[1], s)
    if m := re.search(r"\bblood pressure (?:is|was|of) (\d{2,3}) (?:over )?(\d{2,3})\b", n):
        add("blood_pressure", f"{m[1]}/{m[2]}", f"{m[1]} {m[2]}", s)
    if m := re.search(r"\bi think you have (.+)", n):
        add("diagnosis", m[1], m[1], s)


def extract_speech(t: Transcript, threshold: float = 0.7) -> Extraction:
    found: dict[str, list[Found]] = {}
    corrected: set[str] = set()
    several: set[str] = set()

    def add(slot: str, value: str, surface: str, s: _Sentence) -> None:
        tokens = set(surface.split())
        low = any(
            w.certainty is not None and w.certainty < threshold and tokens & set(normalize(w.text))
            for w in s.tokens
        )
        found.setdefault(slot, []).append(
            Found(value=value, surface=surface, quote=s.quote, place=s.place, low_confidence=low)
        )

    def add_yes_no(slot: str, about: str, n: str, s: _Sentence) -> None:
        # Only the words that carry the answer matter, such as "never" and "mri".
        parts = re.split(r"\b(?:but|though|although|however)\b", n)
        n = next((p for p in parts if about in p), n)
        carriers = " ".join([m[0] for m in NEGATION.finditer(n)] + [about])
        add(slot, "absent" if NEGATION.search(n) else "present", carriers, s)

    sentences = _sentences(t)
    in_medication = in_therapy = after_allergy = False
    for s in sentences:
        n = s.norm
        if s.question:
            in_medication = in_therapy = False
            continue
        if (
            after_allergy
            and ALLERGENS & set(n.split())
            and re.search(r"^(?:and|also)\b|\b(?:too|as well|also)$", n)
        ):
            several.add("allergy")
            continue
        is_allergy = after_allergy = "allerg" in n
        is_pain = re.search(r"\b(pains?|hurts?|hurting|ache)\b", n) is not None
        stopped = re.search(r"\bstop taking (?:the |your )?([a-z]+)\b", n)
        if stopped and stopped[1] in DRUGS:
            add("stop_drug", stopped[1], stopped[0], s)
        drug = next((w for w in n.split() if w in DRUGS and not stopped), None)
        other_topic = is_pain or is_allergy or "bladder" in n
        # An answer can run over several sentences, so a topic holds until another one starts.
        is_therapy = "therapy" in n or (in_therapy and not other_topic)
        starts_medication = not (is_allergy or is_therapy or stopped) and (
            drug or re.search(DOSE, n) or re.search(r"\b(took|take|taking)\b", n)
        )
        in_medication = bool(
            starts_medication or (in_medication and not (is_therapy or other_topic))
        )
        in_therapy = is_therapy and not in_medication

        if m := re.search(r"\bmy name is ([a-z]+ [a-z]+)\b", n) or re.search(
            r"\bi am ([a-z]+ [a-z]+) and my date of birth\b", n
        ):
            add("patient_name", m[1], m[1], s)
        if m := re.search(r"\b(?:born (?:on )?|date of birth is )(.+)", n):
            if value := _date(m[1]):
                add("date_of_birth", value, m[1], s)
        if in_medication:
            if drug:
                add("drug", drug, drug, s)
            for m in re.finditer(DOSE, n):
                add("dose", m[0], m[0], s)
            if CORRECTION.search(n):
                corrected.add("dose")
            for value, surface in _lookup(ROUTE, n):
                add("route", value, surface, s)
            for value, surface in _frequency(n):
                add("frequency", value + _as_needed(n), surface, s)
            if _as_needed(n) and not _lookup(FREQUENCY, n) and "frequency" in found:
                last = found["frequency"][-1]  # "Twice a day. Only if needed."
                last.value = last.value.removesuffix(" as needed") + " as needed"
            if m := re.search(DURATION, n):
                add("drug_duration", m[0], m[0], s)
        elif is_therapy:
            if "physical therapy" in n:
                add("therapy", "physical therapy", "physical therapy", s)
            if m := re.search(DURATION, n):
                add("therapy_duration", m[0], m[0], s)
        elif is_pain and "i have had" not in n and (m := re.search(DURATION, n)):
            add("symptom_duration", m[0], m[0], s)
        if m := re.search(r"\b(left|right) (?:leg|side|foot)\b", n):
            add("symptom_side", m[1], m[0], s)
        if is_allergy:
            if len(ALLERGENS & set(n.split())) > 1 or re.search(
                r"\ballergic to (?:both )?[a-z]+ (?:drugs? )?(?:and|or) [a-z]+"
                r"|\ballergic to [a-z]+ (?!drugs?$|medicines?$|tablets?$|only$)[a-z]+$",
                n,
            ):
                several.add("allergy")  # one field cannot hold two, so a person must look
            elif EXCEPTION.search(n):
                several.add("allergy")  # "No allergies except to penicillin."
            elif re.search(r"\bno (?:drug |known )?allerg", n):
                add("allergy", "none", "no allergies", s)
            elif m := re.search(r"\b([a-z]+) i am allergic to that\b", n) or re.search(
                r"\ballergic to ([a-z]+)\b", n
            ):
                if m[1] in ALLERGENS:
                    add("allergy", SINGULAR.get(m[1], m[1]), m[1], s)
                else:
                    several.add("allergy")  # a word it does not know, so a person must look
        if "bladder" in n:
            clause = next(p for p in re.split(r"\b(?:but|though|although)\b", n) if "bladder" in p)
            if _cannot_control(clause):
                add("bladder_symptoms", "present", "bladder control", s)
            else:
                add_yes_no("bladder_symptoms", "bladder", n, s)
        if re.search(r"\bmri\b", n):
            region = re.search(r"\b(lumbar|cervical|knee)\b", n)
            if re.search(r"\b(request\w*|order\w*)\b", n):
                if region:
                    add("service", f"{region[1]} mri", n, s)
            elif re.search(r"\b(had|have)\b", n):
                add_yes_no("prior_mri", "mri", n, s)
        _follow_up_and_visit(n, s, add, add_yes_no)
        if m := re.search(r"\bstraight leg raises? (?:(?:is|was) )?(positive|negative)\b", n):
            add("straight_leg_raise", m[1], m[0], s)

    result = Extraction(source="speech", unclear=sorted(several))
    for slot, items in found.items():
        if slot in several:
            continue
        if len({f.value for f in items}) == 1 or slot in corrected:
            result.facts[slot] = items[-1]
        else:
            result.unclear.append(slot)
    return result


LABELS = [
    ("medication duration", "drug_duration"),
    ("therapy duration", "therapy_duration"),
    ("medication tried", "drug"),
    ("new medication", "drug"),
    ("stop medication", "stop_drug"),
    ("follow up with", "follow_up_with"),
    ("follow up in", "follow_up_in"),
    ("date of birth", "date_of_birth"),
    ("requested service", "service"),
    ("conservative care", "therapy"),
    ("member id", "member_id"),
    ("frequency", "frequency"),
    ("allergies", "allergy"),
    ("patient", "patient_name"),
    ("route", "route"),
    ("dose", "dose"),
]


def _field(slot: str, s: str) -> tuple[str, str] | None:
    """Accept a form value only if it has the right shape for its field."""
    match slot:
        case "drug_duration" | "therapy_duration" | "follow_up_in":
            m = re.match(DURATION, s)
            return (m[0], m[0]) if m else None
        case "dose":
            m = re.match(DOSE, s)
            return (m[0], m[0]) if m else None
        case "member_id":
            m = re.match(r"[a-z]{2}\d{7}\b", s)
            return (m[0], m[0]) if m else None
        case "date_of_birth":
            value = _date(s)
            return (value, s) if value else None
        case "service":
            m = re.search(r"\b(lumbar|cervical|knee)\b", s)
            return (f"{m[1]} mri", s) if m and re.search(r"\bmri\b", s) else None
        case "therapy":
            return ("physical therapy",) * 2 if s.startswith("physical therapy") else None
        case "frequency":
            hit = next(iter(_lookup(FREQUENCY, s)), None)
            return (hit[0] + _as_needed(s), hit[1]) if hit else None
        case "route":
            return next(iter(_lookup(ROUTE, s)), None)
        case "drug" | "stop_drug":
            first = s.split()[0]
            return (first, first) if first in DRUGS else None
        case "follow_up_with":
            m = re.match(r"[a-z]+ (?:clinic|doctor)\b", s)
            return (m[0], m[0]) if m else None
        case "patient_name":
            m = re.match(r"[a-z]+ [a-z]+\b", s)
            return (m[0], m[0]) if m else None
        case "allergy":
            m = re.match(r"([a-z]+)(?: drugs?)?$", s)
            known = m and m[1] in ALLERGENS | {"none"}
            return (SINGULAR.get(m[1], m[1]), m[1]) if known else None
    raise AssertionError(slot)


TOPIC = {"bladder_symptoms": "bladder", "prior_mri": "mri", "fever": "fever",
         "breathlessness": "breath", "smoking": "smok"}  # fmt: skip


def read_yes_no(slot: str, quote: str) -> str | None:
    """Read one yes/no fact from words already known to be about it.

    "I lost control twice. It has never happened before." is a yes, so only the sentence and the
    clause that name the topic count. If none does and the parts disagree, there is no answer.
    """
    parts = [
        clause
        for sentence in re.split(r"(?<=[.?!])\s+", quote)
        for clause in re.split(
            r"\b(?:but|though|although|however)\b", " ".join(normalize(sentence))
        )
        if clause
    ]
    n = next((p for p in parts if TOPIC[slot] in p), None)
    if n is None:
        said = {"absent" if NEGATION.search(p) else "present" for p in parts}
        return said.pop() if len(said) == 1 else None
    if slot == "bladder_symptoms" and _cannot_control(n):
        return "present"
    if slot == "breathlessness" and "short of breath" in n:
        return "absent" if NOT_SHORT_OF_BREATH.search(n) else "present"
    return "absent" if NEGATION.search(n) else "present"


def read_value(slot: str, s: str) -> str | None:
    """Read one fact from words already known to be about it, in normalized form."""

    def first(pattern: str) -> str | None:
        m = re.search(pattern, s)
        return m[0] if m else None

    match slot:
        case "date_of_birth":
            return _date(s)
        case "member_id":
            return first(r"\b[a-z]{2} ?\d{7}\b")
        case "service":
            region = first(r"\b(?:lumbar|cervical|thoracic|knee)\b")
            return f"{region} mri" if region else None
        case "symptom_side":
            return first(r"\b(?:left|right)\b")
        case "straight_leg_raise":
            return first(r"\b(?:positive|negative)\b")
        case "dose":
            return first(DOSE)
        case "symptom_duration" | "drug_duration" | "therapy_duration" | "follow_up_in":
            return first(DURATION)
        case "route":
            return next((v for v, _ in _lookup(ROUTE, s)), None)
        case "frequency":
            return next((v + _as_needed(s) for v, _ in _frequency(s)), None)
        case "drug" | "stop_drug":
            return next((w for w in s.split() if w in DRUGS), None)
        case "therapy":
            return "physical therapy" if "physical therapy" in s else None
        case "allergy":
            if EXCEPTION.search(s):
                return None
            if NEGATION.search(s):
                return "none"
            words = re.sub(r"\b(?:i am|allerg\w+|to|drugs?|yes)\b", "", s).split()
            known = len(words) == 1 and words[0] in ALLERGENS
            return SINGULAR.get(words[0], words[0]) if known else None
        case "temperature":
            value = first(r"\b\d{2,3}(?:\.\d)?\b")
            return _celsius(value) if value else None
        case "blood_pressure":
            m = re.search(r"\b(\d{2,3}) (?:over )?(\d{2,3})\b", s)
            return f"{m[1]}/{m[2]}" if m else None
        case "warning_action":
            if re.search(r"\b(?:emergency|ambulance)\b", s):
                return "go to the emergency room"
            return "call the clinic at once" if re.search(r"\bclinic\b", s) else None
        case "patient_name":
            return first(r"^[a-z]+ [a-z]+$")
        case "follow_up_with":
            return first(r"\b[a-z]+ (?:clinic|doctor)\b")
    return re.sub(r"^(?:a|an|the|your) ", "", s) or None


def extract_document(t: Transcript, threshold: float = 0.7) -> Extraction:
    result = Extraction(source="document")
    bounds = [*(t.lines or [0]), len(t.tokens)]
    for a, b in zip(bounds, bounds[1:], strict=False):
        words = t.tokens[a:b]
        quote = " ".join(w.text for w in words)
        n = " ".join(normalize(quote))
        for label, slot in LABELS:
            m = re.search(rf"\b{label} (.+)", n)
            if not m:
                continue
            hit = _field(slot, m[1])
            if slot == "allergy" and not hit:
                result.unclear.append(slot)  # more than one allergy, or a word it does not know
            if hit:
                tokens = set(hit[1].split())
                low = any(
                    w.certainty is not None
                    and w.certainty < threshold
                    and tokens & set(normalize(w.text))
                    for w in words
                )
                if slot in result.facts and result.facts[slot].value != hit[0]:
                    result.unclear.append(slot)  # the form states it twice, in two ways
                result.facts[slot] = Found(
                    value=hit[0],
                    surface=hit[1],
                    quote=quote,
                    place=Place.around([w.place for w in words]),
                    low_confidence=low,
                )
            break  # one label per line
    for slot in result.unclear:
        result.facts.pop(slot, None)
    return result
