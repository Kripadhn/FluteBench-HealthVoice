"""Remove identifiers from a transcript. Works alone, on any text.

This version uses patterns only: names, dates, ID numbers, contact details and card numbers. A
name is found by a cue such as "my name is", by two capitalised words inside a sentence, or
because it was found elsewhere in the same text. A name in lower case with no cue is missed.
The miss rate is measured, because no redactor finds everything.
"""

import re

_MONTH = (
    r"(?:january|february|march|april|may|june|july|august|september|october|november|december)"
)
_NUMBER_WORD = (
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|"
    r"\w+teenth|\w+tieth|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)"
)
PATTERNS = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("CARD", re.compile(r"\b(?:\d[ -]?){15}\d\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[ -]\d{4}[ -]\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("PHONE", re.compile(r"(?<![\w-])(?:\+\d{1,3}[ -]?)?\(?\d{3,5}\)?[ -]?\d{3}[ -]?\d{4}\b")),
    ("MEMBER_ID", re.compile(r"\b[A-Z]{2,3}[- ]?\d{6,10}\b")),
    ("DATE", re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b")),
    (
        "DATE",
        re.compile(
            rf"\b{_MONTH}\s+(?:\d{{1,2}}(?:st|nd|rd|th)?|(?:{_NUMBER_WORD}[\s-]*){{1,2}})"
            rf"(?:,?\s*(?:\d{{4}}|(?:{_NUMBER_WORD}[\s-]*){{2,4}}))?\b",
            re.I,
        ),
    ),
    (
        "NAME",
        re.compile(
            r"(?i:(?<=my name is )|(?<=patient: )|(?<=signed: )|(?<=patient name: ))"
            r"[A-Z][\w.'-]*(?: [A-Z][\w'-]*){1,2}"
        ),
    ),
]


# Two capitalised words inside a sentence. In a consultation these are almost always a name.
CAPITALISED = re.compile(r"(?<=[a-z,] )(?!I\b)[A-Z][a-z'-]+ [A-Z][a-z'-]+\b")


def redact(text: str) -> str:
    names = {m[0] for _, p in PATTERNS[-1:] for m in p.finditer(text)}
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(name)}\b", "[NAME]", text)
    text = "\n".join(
        # Form lines start with a label, so capitals there are not a sign of a name.
        line if re.match(r"[A-Z][\w ]+:", line) else CAPITALISED.sub("[NAME]", line)
        for line in text.split("\n")
    )
    for label, pattern in PATTERNS:
        text = pattern.sub(f"[{label}]", text)
    return text


def measure_redaction(cases) -> dict:
    """Plant fake identifiers around the case text and count what survives.

    Also count clinical facts that redaction destroyed by mistake.
    """
    extra = {
        "email": "test.person@example.com",
        "phone": "(555) 010-4477",
        "aadhaar": "0000 1111 2222",
        "pan": "ABCDE1234F",
        "card": "4111 1111 1111 1111",
    }
    total, missed, facts, damaged = 0, [], 0, 0
    for case in cases:
        speech, document = " ".join(case.plain("speech")), "\n".join(case.plain("document"))
        name = case.facts["patient_name"]
        birth = next(
            m[1]
            for line in case.lines("speech")
            if (m := re.search(r"\{date_of_birth\|([^}]*)\}", line))
        )
        planted = [("name", name, speech), ("spoken birth date", birth, speech)]
        planted += [("name on form", name, document)]
        planted += [("member ID", case.facts["member_id"], document)]
        planted += [(k, v, f"{speech} You can use {v} for that.") for k, v in extra.items()]
        planted += [("name repeated", name, f"{speech} Thank you, {name}, see you soon.")]
        planted += [
            ("relative's name", "Teresa Long", f"{speech} My sister, Teresa Long, drove me.")
        ]
        cleaned = redact(speech) + "\n" + redact(document)
        for source in ("speech", "document"):
            for line in case.lines(source):
                for slot, surface in re.findall(r"\{(\w+)\|([^}]*)\}", line):
                    if slot not in ("patient_name", "date_of_birth", "member_id"):
                        facts += 1
                        damaged += surface not in cleaned
        for kind, value, text in planted:
            total += 1
            if value in redact(text):
                missed.append({"case_id": case.id, "kind": kind})
    kinds = sorted({m["kind"] for m in missed})
    return {
        "identifiers": total,
        "removed": total - len(missed),
        "clinical_facts": facts,
        "clinical_facts_damaged": damaged,
        "missed_kinds": {k: sum(m["kind"] == k for m in missed) for k in kinds},
    }
