import pytest

from fluteeval.facts import canonical
from flutescribe.normalize import normalize


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Five hundred milligrams", "500 mg"),
        ("500mg", "500 mg"),
        ("two hundred and fifty milligrams", "250 mg"),
        ("seven point five mg", "7.5 mg"),
        ("seven and a half milligrams", "7.5 mg"),
        ("1,000 mg.", "1000 mg"),
        ("March fourteenth, nineteen seventy eight", "march 14 1978"),
        ("October 8th, 1990", "october 8 1990"),
        ("September second", "september 2"),
        ("Um, I haven't, uh, had an M.R.I.", "i have not had an mri"),
        ("M R I", "mri"),
        ("fifteen", "15"),
        ("fifty", "50"),
        ("Take .5 mg", "take 0.5 mg"),
        ("seven fifty milligrams", "750 mg"),
        ("one ninety over ninety five", "190 over 95"),
        ("one oh five over seventy", "105 over 70"),
        ("March five nineteen seventy eight", "march 5 1978"),
        ("one fifty milligram tablet", "1 50 mg tablet"),
    ],
)
def test_normalize(text, expected):
    assert " ".join(normalize(text)) == expected


@pytest.mark.parametrize(
    ("slot", "a", "b"),
    [
        ("dose", "fifteen milligrams", "15 mg"),
        ("frequency", "twice a day", "two times daily"),
        ("route", "by mouth", "Oral"),
        ("date_of_birth", "March fourteenth, nineteen seventy eight", "03/14/1978"),
        ("allergy", "No, I have no drug allergies", "None"),
        ("bladder_symptoms", "I have not lost control of my bladder", "no bladder problems"),
        ("bladder_symptoms", "I cannot control my bladder", "I lost control of my bladder"),
        ("dose", "1 g", "1000 mg"),
        ("allergy", "I am allergic to penicillins", "Penicillin"),
    ],
)
def test_same_meaning(slot, a, b):
    assert canonical(slot, a) == canonical(slot, b) is not None


@pytest.mark.parametrize(
    ("slot", "a", "b"),
    [
        ("dose", "15 mg", "50 mg"),
        ("dose", "15 mg", "15 mcg"),
        ("frequency", "once a day", "twice a day"),
        ("symptom_side", "left", "right"),
        (
            "bladder_symptoms",
            "I have not lost control of my bladder",
            "I lost control of my bladder",
        ),
        ("symptom_duration", "5 weeks", "5 months"),
        ("frequency", "5 times daily", "once daily"),
        ("frequency", "once daily as needed", "once daily"),
    ],
)
def test_different_meaning(slot, a, b):
    assert canonical(slot, a) != canonical(slot, b)


# Found by the fourth AI review of the rules.
@pytest.mark.parametrize(
    ("slot", "text", "expected"),
    [
        ("allergy", "I'm not allergic to anything except penicillin", "penicillin"),
        ("allergy", "no known drug allergies", "none"),
        ("bladder_symptoms", "No, I lost control of my bladder", "present"),
        ("bladder_symptoms", "No, I have not lost control of my bladder", "absent"),
        ("prior_mri", "Nobody has done an MRI", "absent"),
        ("frequency", "twice a day every other day", None),
        ("frequency", "every other day", "every 2 days"),
        ("symptom_side", "my left leg, right here", "left"),
        ("symptom_side", "left and right", "both"),
    ],
)
def test_wordings_that_were_misread(slot, text, expected):
    assert canonical(slot, text) == expected
