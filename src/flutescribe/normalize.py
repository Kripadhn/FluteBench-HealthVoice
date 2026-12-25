"""One text normalization, applied the same way to every provider."""

import re

ONES = {
    w: i
    for i, w in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
        "fifteen sixteen seventeen eighteen nineteen".split()
    )
}
TENS = {
    w: 10 * i
    for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)
}
ORDINALS = {
    w: i
    for i, w in enumerate(
        "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
        "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth".split(),
        start=1,
    )
} | {"twentieth": 20, "thirtieth": 30}
UNITS = {
    "milligram": "mg", "milligrams": "mg", "mgs": "mg",
    "microgram": "mcg", "micrograms": "mcg", "ug": "mcg",
    "milliliter": "ml", "milliliters": "ml", "gram": "g", "grams": "g",
}  # fmt: skip
PILLS = {"tablet", "tablets", "capsule", "capsules", "pill", "pills"}
MONTH_NAMES = (
    "january february march april may june july august september october november december"
).split()
FILLERS = {"um", "uh", "erm", "hmm", "mm", "mhm", "ah", "er"}
CONTRACTIONS = [
    (r"\bwon't\b", "will not"),
    (r"\bcan't\b", "can not"),
    (r"\bcannot\b", "can not"),
    (r"n't\b", " not"),
    (r"\bi'm\b", "i am"),
    (r"'ve\b", " have"),
    (r"'re\b", " are"),
    (r"'ll\b", " will"),
    (r"\b(it|that|there|he|she|what|let)'s\b", r"\1 is"),
]


def _merge_numbers(tokens: list[str]) -> list[str]:
    """Turn number words into digits: 'seven point five' -> '7.5'."""
    out: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t not in ONES and t not in TENS:
            out.append(str(ORDINALS[t]) if t in ORDINALS else t)
            i += 1
            continue
        value, i = _read_below_100(tokens, i)
        if t in ONES and 1 <= value < 19 and _is_short_hundreds(tokens, i, out):
            # "one ninety" is 190, "seven fifty" is 750 and "one oh five" is 105.
            rest, i = _read_below_100(tokens, i + (tokens[i] == "oh"))
            value = value * 100 + rest
        elif i < len(tokens) and tokens[i] == "hundred":
            value, i = value * 100, i + 1
            j = i + 1 if i < len(tokens) and tokens[i] == "and" else i
            if j < len(tokens) and (tokens[j] in ONES or tokens[j] in TENS):
                rest, i = _read_below_100(tokens, j)
                value += rest
        elif value in (19, 20) and i < len(tokens) and _starts_two_digits(tokens[i]):
            # Years: "nineteen seventy eight", "twenty twenty six".
            rest, i = _read_below_100(tokens, i)
            value = value * 100 + rest
        if i + 1 < len(tokens) and tokens[i] == "point" and tokens[i + 1] in ONES:
            out.append(f"{value}.{ONES[tokens[i + 1]]}")
            i += 2
        elif tokens[i : i + 3] == ["and", "a", "half"]:
            out.append(f"{value}.5")
            i += 3
        else:
            out.append(str(value))
    return out


def _is_short_hundreds(tokens: list[str], i: int, before: list[str]) -> bool:
    """Whether the number goes on, as in "seven" + "fifty". Not in "march five nineteen eighty"
    (a day and a year) or "one fifty mg tablet" (one tablet of 50 mg)."""
    if i >= len(tokens) or (before and before[-1] in MONTH_NAMES):
        return False
    if tokens[i] == "oh":
        return i + 1 < len(tokens) and 1 <= ONES.get(tokens[i + 1], 0) <= 9
    if not _starts_two_digits(tokens[i]):
        return False
    _, end = _read_below_100(tokens, i)
    return not (tokens[end : end + 1] and tokens[end] in UNITS.values()
                and tokens[end + 1 : end + 2] and tokens[end + 1] in PILLS)  # fmt: skip


def _starts_two_digits(t: str) -> bool:
    return t in TENS or ONES.get(t, 0) >= 10


def _read_below_100(tokens: list[str], i: int) -> tuple[int, int]:
    if tokens[i] in ONES:
        return ONES[tokens[i]], i + 1
    value = TENS[tokens[i]]
    i += 1
    if i < len(tokens):
        t = tokens[i]
        if 1 <= ONES.get(t, 0) <= 9:
            return value + ONES[t], i + 1
        if t in ORDINALS and ORDINALS[t] < 10:
            return value + ORDINALS[t], i + 1
    return value, i


def normalize(text: str) -> list[str]:
    s = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    for pattern, new in CONTRACTIONS:
        s = re.sub(pattern, new, s)
    s = re.sub(r"\b(?:[a-z]\.){2,}", lambda m: m[0].replace(".", ""), s)  # p.o. -> po
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)  # 1,000 -> 1000
    s = re.sub(r"(?:(?<=\s)|^)\.(?=\d)", "0.", s)  # ".5 mg" is not 5 mg
    s = re.sub(r"(\d)(mg|mcg|ml|g|milligrams?|micrograms?)\b", r"\1 \2", s)  # 500mg -> 500 mg
    s = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", s)
    s = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", s)  # keep only decimal points
    s = re.sub(r"[^a-z0-9.']+", " ", s).replace("'", "")
    s = re.sub(r"\b[a-z](?: [a-z]){2,}\b", lambda m: m[0].replace(" ", ""), s)  # m r i -> mri
    tokens = [UNITS.get(t, t) for t in s.split() if t not in FILLERS]
    return _merge_numbers(tokens)
