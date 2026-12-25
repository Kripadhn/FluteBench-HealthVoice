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
from flutescribe.schema import Transcript

DRUGS = set(
    yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "cases" / "drugs.yaml").read_text(encoding="utf-8")
    )
)
CORRECTION = re.compile(r"\b(sorry|i mean|correction|actually|make that)\b")
NEGATION = re.compile(r"\b(no|not|never|denies|without)\b")

DOSE = r"\d+(?:\.\d+)? (?:mg|mcg|ml|g)\b"
DURATION = r"\d+(?:\.\d+)? (?:day|week|month|year)s?\b"
ROUTE = {
    r"by mouth|orally|oral|po": "oral",
    r"topically|topical": "topical",
    r"injection": "injection",
}
FREQUENCY = {
    r"(?:3 times|three times) (?:a|per) day|3 times daily": "3 times a day",
    r"(?:twice|2 times) (?:a|per) day|(?:twice|2 times) daily": "twice a day",
    r"at bedtime|at night|every night": "at bedtime",
    r"once (?:a|per) day|once daily|every day": "once a day",
}


class Found(BaseModel):
    value: str
    surface: str  # the exact normalized words the value came from
    quote: str  # the sentence or line it was read from
    low_confidence: bool = False


class Extraction(BaseModel):
    source: str
    facts: dict[str, Found] = {}
    unclear: list[str] = []  # stated twice with different values


class _Sentence:
    def __init__(self, words):
        self.words = words
        self.quote = " ".join(w.word for w in words)
        self.norm = " ".join(normalize(self.quote))
        self.question = self.quote.endswith("?")


def _sentences(t: Transcript) -> list[_Sentence]:
    out, current = [], []
    for w in t.words:
        current.append(w)
        if w.word[-1] in ".?!":
            out.append(_Sentence(current))
            current = []
    if current:
        out.append(_Sentence(current))
    return [s for s in out if s.norm]


def _date(s: str) -> str | None:
    m = re.search(rf"\b({'|'.join(MONTH_NAMES)}) (\d{{1,2}}) (\d{{4}})\b", s)
    if m:
        month, day, year = MONTH_NAMES.index(m[1]) + 1, int(m[2]), int(m[3])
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


def extract_speech(t: Transcript, threshold: float = 0.7) -> Extraction:
    found: dict[str, list[Found]] = {}
    corrected: set[str] = set()

    def add(slot: str, value: str, surface: str, s: _Sentence) -> None:
        tokens = set(surface.split())
        low = any(
            w.confidence is not None
            and w.confidence < threshold
            and tokens & set(normalize(w.word))
            for w in s.words
        )
        found.setdefault(slot, []).append(
            Found(value=value, surface=surface, quote=s.quote, low_confidence=low)
        )

    def add_yes_no(slot: str, about: str, n: str, s: _Sentence) -> None:
        # Only the words that carry the answer matter, such as "never" and "mri".
        carriers = " ".join([m[0] for m in NEGATION.finditer(n)] + [about])
        add(slot, "absent" if NEGATION.search(n) else "present", carriers, s)

    sentences = _sentences(t)
    in_medication = in_therapy = False
    for s in sentences:
        n = s.norm
        if s.question:
            in_medication = in_therapy = False
            continue
        is_allergy = "allerg" in n
        is_pain = re.search(r"\b(pains?|hurts?|hurting|ache)\b", n) is not None
        drug = next((w for w in n.split() if w in DRUGS), None)
        other_topic = is_pain or is_allergy or "bladder" in n
        # An answer can run over several sentences, so a topic holds until another one starts.
        is_therapy = "therapy" in n or (in_therapy and not other_topic)
        starts_medication = not (is_allergy or is_therapy) and (
            drug or re.search(DOSE, n) or re.search(r"\b(took|take|taking)\b", n)
        )
        in_medication = bool(
            starts_medication or (in_medication and not (is_therapy or other_topic))
        )
        in_therapy = is_therapy and not in_medication

        if m := re.search(r"\bmy name is ([a-z]+ [a-z]+)\b", n):
            add("patient_name", m[1], m[1], s)
        if m := re.search(r"\bborn (?:on )?(.+)", n):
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
            for value, surface in _lookup(FREQUENCY, n):
                add("frequency", value, surface, s)
            if m := re.search(DURATION, n):
                add("drug_duration", m[0], m[0], s)
        elif is_therapy:
            if "physical therapy" in n:
                add("therapy", "physical therapy", "physical therapy", s)
            if m := re.search(DURATION, n):
                add("therapy_duration", m[0], m[0], s)
        elif is_pain and (m := re.search(DURATION, n)):
            add("symptom_duration", m[0], m[0], s)
        if m := re.search(r"\b(left|right) (?:leg|side|foot)\b", n):
            add("symptom_side", m[1], m[0], s)
        if is_allergy:
            if re.search(r"\bno (?:drug )?allerg", n):
                add("allergy", "none", "no allergies", s)
            elif m := re.search(r"\ballergic to ([a-z]+)\b", n):
                add("allergy", m[1], m[1], s)
        if "bladder" in n:
            add_yes_no("bladder_symptoms", "bladder", n, s)
        if re.search(r"\bmri\b", n):
            region = re.search(r"\b(lumbar|cervical|knee)\b", n)
            if re.search(r"\b(request\w*|order\w*)\b", n):
                if region:
                    add("service", f"{region[1]} mri", n, s)
            elif re.search(r"\b(had|have)\b", n):
                add_yes_no("prior_mri", "mri", n, s)
        if m := re.search(r"\bstraight leg raises? (?:(?:is|was) )?(positive|negative)\b", n):
            add("straight_leg_raise", m[1], m[0], s)

    result = Extraction(source="speech")
    for slot, items in found.items():
        if len({f.value for f in items}) == 1 or slot in corrected:
            result.facts[slot] = items[-1]
        else:
            result.unclear.append(slot)
    return result


LABELS = [
    ("medication duration", "drug_duration"),
    ("therapy duration", "therapy_duration"),
    ("medication tried", "drug"),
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
        case "drug_duration" | "therapy_duration":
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
        case "frequency" | "route":
            return next(iter(_lookup(FREQUENCY if slot == "frequency" else ROUTE, s)), None)
        case "drug":
            first = s.split()[0]
            return (first, first) if first in DRUGS else None
        case "patient_name":
            m = re.match(r"[a-z]+ [a-z]+\b", s)
            return (m[0], m[0]) if m else None
        case "allergy":
            m = re.match(r"[a-z]+", s)
            return (m[0], m[0]) if m else None
    raise AssertionError(slot)


def extract_document(t: Transcript, threshold: float = 0.7) -> Extraction:
    result = Extraction(source="document")
    bounds = [*(t.lines or [0]), len(t.words)]
    for a, b in zip(bounds, bounds[1:], strict=False):
        words = t.words[a:b]
        quote = " ".join(w.word for w in words)
        n = " ".join(normalize(quote))
        for label, slot in LABELS:
            m = re.search(rf"\b{label} (.+)", n)
            if not m:
                continue
            if hit := _field(slot, m[1]):
                tokens = set(hit[1].split())
                low = any(
                    w.confidence is not None
                    and w.confidence < threshold
                    and tokens & set(normalize(w.word))
                    for w in words
                )
                result.facts[slot] = Found(
                    value=hit[0], surface=hit[1], quote=quote, low_confidence=low
                )
            break  # one label per line
    return result
