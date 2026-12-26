"""Remove identifiers from a transcript. Works alone, on any text.

This version uses patterns only: names, dates, ID numbers, contact details, addresses and card
numbers. A name is found by a cue such as "my name is" or "Mr.", by two capitalised words inside
a sentence, or because it was found elsewhere in the same text. A name with neither is missed.
The miss rate is measured, because no redactor finds everything.
"""

import re
from collections.abc import Callable

_MONTH = (
    r"(?:january|february|march|april|(?-i:May)|june|july|august|september|october|november|"
    r"december|(?-i:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\b\.?)"
)
_NUMBER_WORD = (
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|"
    r"\w+teenth|\w+tieth|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|oh|zero)"
)
_DATE_WORD = rf"(?:{_MONTH}|may|of|day|{_NUMBER_WORD})"
_DAY = rf"(?:\d{{1,2}}(?:st|nd|rd|th)?|{_NUMBER_WORD}(?:[\s-]+{_NUMBER_WORD})?)"
_YEAR = (
    rf"(?:\d{{4}}|(?:nineteen|twenty|two thousand)(?:[\s-]+(?:and[\s-]+)?{_NUMBER_WORD}){{0,3}})"
)
_DIGIT = r"(?:\d+|zero|oh|double|one|two|three|four|five|six|seven|eight|nine)"
_STREET = (
    r"(?:Street|St|Road|Rd|Lane|Ln|Avenue|Ave|Drive|Dr|Court|Ct|Boulevard|Blvd|Way|Close|"
    r"Terrace|Place|Nagar|Marg)"
)
_ID_CUE = (
    r"(?:\bMRN|\baadhaar(?: number)?|\bsocial(?: security)?(?: number)?|"
    r"\b(?:member|membership|policy|record|account|group|insurance|subscriber|patient)"
    r" (?:ID|number|no\.?))(?: is|:|,| #)*\s*"
)

MARK = re.compile(r"\{(\w+)\|([^}]*)\}")

# Each pattern removes its "value" group, or all of it when there is none.
PATTERNS = [
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("EMAIL", re.compile(r"\b\w+(?: (?:dot|underscore|dash) \w+)* at \w+(?: dot \w+)+\b", re.I)),
    ("CARD", re.compile(r"\b(?:\d[ -]?){15}\d\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[ -]\d{4}[ -]\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("SSN", re.compile(r"\b\d{3}[ -]\d{2}[ -]\d{4}\b")),
    (
        "ID",
        re.compile(
            rf"{_ID_CUE}(?P<value>(?=(?:[A-Z]+[\s-]*)*{_DIGIT})"
            rf"(?:(?:\b[A-Z]{{1,4}}|\b[A-Z]*\d[A-Z\d]*|\b{_DIGIT})\b[\s-]?){{1,16}}\b)",
            re.I,
        ),
    ),
    ("MEMBER_ID", re.compile(r"\b[A-Z]{2,3}[- ]?\d{6,10}\b")),
    (
        # Anything like a date after "born" or "date of birth", with the breaks that a speech
        # model adds: "oh four, seventeen, sixty two" or "July 5, 19. 184".
        "DATE",
        re.compile(
            r"\b(?:born|births?|birthday|DOB)\b(?:[\s:,]+(?:is|was|on|in|the|date))*[\s:,]+"
            rf"(?P<value>(?:(?:\d{{1,3}}(?:st|nd|rd|th)?\b[.,]?|{_DATE_WORD}\b,?)[\s/.—–-]*){{1,8}}"
            rf"(?:\d{{1,6}}|{_NUMBER_WORD})\b(?:[\s.,]+\d{{1,4}}\b(?=\.? (?-i:[A-Z])))?)",
            re.I,
        ),
    ),
    ("DATE", re.compile(r"\b\d{1,2}([/.-])\d{1,2}\1\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b")),
    (
        "DATE",
        re.compile(
            rf"\b{_DAY}(?: day)?(?: of)?[\s-]+{_MONTH}(?:[\s,-]+{_YEAR})?(?!\w)"
            rf"|\b{_MONTH}\s+{_DAY}(?:,?\s*{_YEAR})?\b"
            rf"|\b{_MONTH},?\s+(?:of\s+)?{_YEAR}\b",
            re.I,
        ),
    ),
    (
        "PHONE",
        re.compile(r"(?<![\w-])(?:\+\d{1,3}[ -]?)?\(?\d{2,5}\)?[ -]?\d{3,5}[ -]?\d{4,5}\b"),
    ),
    ("PHONE", re.compile(rf"\b(?:{_DIGIT}[\s,-]+){{6,14}}{_DIGIT}\b", re.I)),
]
# These run before the names, because a street or a town also has capitals.
ADDRESSES = [
    re.compile(
        rf"\b\d{{1,5}}[A-Z]?(?: [A-Z]\b)?,? (?:[A-Z][\w'-]+ ){{1,3}}{_STREET}\b"
        r"(?:(?:,? [A-Z][\w'-]+){1,4},? \d{5,6}(?:-\d{4})?)?"
    ),
    re.compile(
        r"(?i:\b(?:zip|pin|postal|post) ?code(?: is|:)? |\bzip(?: is|:)? )(?P<value>\d{5,6})"
    ),
]

# A form row whose label says that an identifier follows, as a poor scan can misread it:
# "Patierit: ", "ate of bith ", "Member 1D: ". The rest of a short row is removed.
FORM_ROWS = [
    (
        "NAME",
        re.compile(
            r"^.{0,8}?\b(?:pat\w{2,7}|p\w{1,3}ient) ?[:;.!][ ]*(?P<value>.{2,70})$", re.I | re.M
        ),
    ),
    ("DATE", re.compile(r"^.{0,8}?ate.?of.?b\w{2,5}\b[ :;.]*(?P<value>.{4,70})$", re.I | re.M)),
    (
        "ID",
        re.compile(
            r"^.{0,8}?\bmem\w{2,5}[ .-]?[il1t][do0]?o?\b[ :;.]*(?P<value>.{4,70})$", re.I | re.M
        ),
    ),
]

_CAP = r"[A-Z][\w'’-]*[a-z]"
_FULL = rf"{_CAP}(?: {_CAP}){{0,2}}"
_FAMILY = (
    r"husband|wife|partner|son|daughter|mother|father|mom|mum|dad|sister|brother|aunt|uncle|"
    r"friend|neighbou?r|grandson|granddaughter|carer|caregiver"
)
# Words that follow a name cue or stand in capitals without being a name.
NOT_NAMES = set(
    """a about after all allergic also am an and any april are as at august back been born but by
    calling can clinic correct december disease do doctor dr extra february for friday from
    gel good had has have he hello here hi how i if in is it january july june just kidney let
    march may me miss monday mr mri mrs ms my no not november now nurse october of okay on or
    physical please right saturday september she sir so sorry spelled strength sunday syndrome
    take thank thanks that the then therapy there they this thursday to tuesday under very
    vitamin was we wednesday well what when where which who with yes you your""".split()
)
# A misheard name can lose its capitals. What stands before the birth date is still a name.
BEFORE_BIRTH_DATE = re.compile(
    r"\b(?:I'm|I am|name is) (?P<value>[^.,?!]{2,40}?)(?=,? and (?:my (?:date of birth|"
    r"birthday)|I was born)\b)"
    r"|\bname is (?P<said>[^.,?!]{2,40}?)(?=[.,]? I was born\b)",
    re.I,
)
# A name after these cues is sure enough to be removed everywhere else in the text too.
NAME_CUES = [
    re.compile(rf"(?i:\bname is |\bname's |\bcall me )(?P<value>{_FULL})"),
    re.compile(r"\bname is (?P<value>[a-z][a-z'-]+(?: [a-z][a-z'-]+)?)\b", re.I),
    re.compile(
        r"(?im:^(?:patient|patient name|name|full name|signed|signed by|referred by|doctor|"
        r"physician|provider|prescriber|nurse|emergency contact|guardian|contact):[ \t]*)"
        rf"(?P<value>(?:Dr\.? |Mr\.? |Mrs\.? |Ms\.? )?{_FULL})"
    ),
    BEFORE_BIRTH_DATE,
    re.compile(rf"\b(?:I'm|I am|[Tt]his is|[Ii]s that) (?P<value>{_CAP}(?: {_CAP}){{1,2}})"),
    re.compile(rf"\bI'm (?P<value>{_CAP})(?=[.,]| and\b| calling\b)"),
    re.compile(rf"(?:^|(?<=[.?!] ))(?P<value>{_FULL})(?= (?:here|speaking|calling)\b)", re.M),
    re.compile(rf"\b(?P<value>(?:Mr|Mrs|Ms|Miss|Dr|Doctor|Nurse|Prof)\.? {_CAP}(?: {_CAP})?)"),
    re.compile(
        r"(?i:\b(?:hi|hello|good (?:morning|afternoon|evening)|thank you|thanks|goodbye|bye),? )"
        rf"(?P<value>{_FULL})(?=[.,!?]|$)",
        re.M,
    ),
    re.compile(rf"(?i:\b(?:{_FAMILY}),? )(?P<value>{_FULL})"),
    re.compile(r"(?i:\bspell(?:ed|s|ing)?(?: it| that)?:? )(?P<value>(?:[A-Z][ -]){2,}[A-Z]\b)"),
]
# Two capitalised words inside a sentence. In a consultation these are almost always a name.
# A speech model can also write a medicine that way ("I took Selle Cox 200"), so a pair after a
# word such as "took", or before a number, is left alone.
CAPITALISED = re.compile(rf"(?<=[a-z,] ){_CAP}(?: {_CAP}){{1,2}}\b(?!,? (?:\d|\w+ milligrams|mg))")
MEDICINE_VERB = re.compile(r"\b(?:take|took|taking|takes|tried|prescribed?|allergic to)(?: an?)? $")


def _plain(word: str) -> str:
    return word.lower().strip(".,'’")


def _name_or_same(match: re.Match) -> str:
    known_word = any(_plain(word) in NOT_NAMES for word in match[0].split())
    medicine = MEDICINE_VERB.search(match.string, 0, match.start())
    return match[0] if known_word or medicine else "[NAME]"


def _find_names(text: str) -> set[str]:
    """Names that follow a cue, whole and in parts, so that a later "Laura" is found too."""
    names = set()
    for pattern in NAME_CUES:
        for match in pattern.finditer(text):
            value = match[match.lastgroup]
            if pattern is BEFORE_BIRTH_DATE:
                names.add(value)
            words = value.split()
            title = []
            if _plain(words[0]) in ("dr", "doctor", "mr", "mrs", "ms", "miss", "nurse", "prof"):
                title, words = words[:1], words[1:]
            kept = []
            for word in words:
                if _plain(word) in NOT_NAMES:
                    break
                kept.append(word)
            if not kept:
                continue
            names.add(" ".join(title + kept))
            names |= {word for word in kept if word[0].isupper() and len(word) > 2}
    return names


def _cut(label: str, pattern: re.Pattern, text: str) -> str:
    def replace(match: re.Match) -> str:
        if "value" not in pattern.groupindex:
            return f"[{label}]"
        start, end = (i - match.start() for i in match.span("value"))
        return f"{match[0][:start]}[{label}]{match[0][end:]}"

    return pattern.sub(replace, text)


def _drop(text: str, names: list[str]) -> str:
    for name in names:
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "[NAME]", text)
    return text


def redact(text: str) -> str:
    for pattern in ADDRESSES:
        text = _cut("ADDRESS", pattern, text)
    learned = _find_names(text)
    for label, pattern in FORM_ROWS:
        text = _cut(label, pattern, text)
    names = sorted(learned, key=len, reverse=True)
    text = _drop(text, [name for name in names if " " in name])
    text = "\n".join(
        # Form lines start with a label, so capitals there are not a sign of a name.
        line if re.match(r"[A-Z][\w ]+:", line) else CAPITALISED.sub(_name_or_same, line)
        for line in text.split("\n")
    )
    text = _drop(text, names)
    for label, pattern in PATTERNS:
        text = _cut(label, pattern, text)
    return text


def _left_over(value: str, line: str, cleaned: str) -> bool:
    """True if any word or number of the value is still there. Half a name is still a name."""
    others = re.findall(r"\w+", MARK.sub(lambda m: m[2] if m[1] == "keep" else " ", line))
    left = re.findall(r"\w+", cleaned)
    return any(
        left.count(word) > others.count(word)
        for word in re.findall(r"\w+", value)
        if word.lower() not in ("of", "the", "at", "dot")
    )


def measure_examples(lines: list[str], redactor: Callable[[str], str] | None = None) -> dict:
    """Score the marked examples: "{kind|value}" must be removed and "{keep|value}" must stay."""
    counts: dict[str, list[int]] = {}
    failed = []
    for line in lines:
        cleaned = (redactor or redact)(MARK.sub(r"\2", line))
        for kind, value in MARK.findall(line):
            right = value in cleaned if kind == "keep" else not _left_over(value, line, cleaned)
            done = counts.setdefault(kind, [0, 0])
            done[0] += right
            done[1] += 1
            if not right:
                failed.append({"kind": kind, "text": MARK.sub(r"\2", line), "result": cleaned})
    return {"right_of_total": counts, "failed": failed}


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
        planted = []
        for source, text in (("speech", speech), ("document", document)):
            for slot, value in re.findall(r"\{(\w+)\|([^}]*)\}", "\n".join(case.lines(source))):
                if slot in ("patient_name", "date_of_birth", "member_id"):
                    planted.append((f"{slot} in {source}", value, text))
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
