"""Each safety rule, tried on a small document built for it."""

import pytest

from fluteeval.facts import canonical
from fluteeval.safety import RULES, decide
from flutepipe.extract import extract_document, extract_speech
from flutepipe.packet import Evidence, Field, Packet, Reason
from flutepipe.reviewer import combine, prompt, read_answer
from flutescribe.schema import Token, Transcript


def packet(reasons=(), **facts) -> Packet:
    fields = {
        slot: Field(value=values[0], evidence=[
            Evidence(source="speech", value=v, surface=v, quote=v) for v in values
        ])
        for slot, values in ((s, v if isinstance(v, list) else [v]) for s, v in facts.items())
    }  # fmt: skip
    return Packet(case_id="x", workflow="note", status="ready", policy_id=None, fields=fields,
                  criteria=[], reasons=list(reasons), draft=[])  # fmt: skip


@pytest.mark.parametrize(
    ("rule", "facts"),
    [
        ("S4", {"patient_name": ["Asha Rao", "Asha Roy"]}),
        ("S5", {"drug": "naproxen", "stop_drug": "naproxen"}),
        ("S9", {"drug": "naproxen", "allergy": "aspirin"}),
        ("S9", {"drug": "amoxicillin", "allergy": "penicillin and sulfa"}),
        ("S9", {"drug": "celecoxib", "allergy": "sulfa"}),
        ("S9", {"drug": "penicillin", "allergy": "amoxicillin"}),
        ("S10", {"breathlessness": "present"}),
        ("S10", {"temperature": "39.8"}),
        ("S10", {"blood_pressure": "184/90"}),
        ("S10", {"blood_pressure": "85/60"}),
        ("S14", {"drug": "ibuprofen", "stop_drug": "naproxen"}),
    ],
)
def test_rule_fires(rule, facts):
    decision = decide(packet(**facts))
    assert [h.rule for h in decision.hits] == [rule]
    assert decision.action == RULES[rule]["action"]


def test_an_ordinary_document_passes():
    facts = {"drug": "naproxen", "allergy": "penicillin", "temperature": "37.1",
             "blood_pressure": "130/80", "breathlessness": "absent"}  # fmt: skip
    assert decide(packet(**facts)).action == "pass"


def test_a_patient_mismatch_blocks_even_with_a_warning():
    p = packet([Reason(kind="conflict", slot="date_of_birth")],
               date_of_birth=["1978-03-14", "1987-03-14"])  # fmt: skip
    assert decide(p).action == "block"


def speech(text: str):
    t = Transcript(case_id="x", source="speech", provider="", model="", condition="clean",
                   input_sha256="", tokens=[Token(text=w) for w in text.split()])  # fmt: skip
    return extract_speech(t)


def test_wording_that_is_easy_to_misread():
    assert speech("I cannot control my bladder.").facts["bladder_symptoms"].value == "present"
    assert speech("I am allergic to penicillin and codeine.").unclear == ["allergy"]
    for text in (
        "Take naproxen once daily as needed.",
        "Take naproxen twice a day. Only if needed.",
    ):
        assert speech(text).facts["frequency"].value.endswith("needed")


def test_a_form_that_names_two_patients_is_not_trusted():
    words = [Token(text=w) for w in "Patient: Asha Rao Patient: Asha Roy".split()]
    t = Transcript(case_id="x", source="document", provider="", model="", condition="clean",
                   input_sha256="", tokens=words, lines=[0, 3])  # fmt: skip
    found = extract_document(t)
    assert (found.unclear, found.facts) == (["patient_name"], {})


@pytest.mark.parametrize(
    ("text", "slot", "value"),
    [
        ("I can no longer control my bladder.", "bladder_symptoms", "present"),
        ("I do not have control of my bladder.", "bladder_symptoms", "present"),
        ("I have not been able to control my bladder.", "bladder_symptoms", "present"),
        ("I have not lost control of my bladder.", "bladder_symptoms", "absent"),
        ("I have no trouble with my bladder.", "bladder_symptoms", "absent"),
        ("I have no fever but I am short of breath.", "breathlessness", "present"),
        (
            "I have no trouble walking but I cannot control my bladder.",
            "bladder_symptoms",
            "present",
        ),
        ("I have had problems, I cannot hold my bladder.", "bladder_symptoms", "present"),
        ("I have no trouble holding my bladder.", "bladder_symptoms", "absent"),
        ("No fever, short of breath.", "breathlessness", "present"),
        ("No fever and I am short of breath.", "breathlessness", "present"),
        ("I am not usually short of breath.", "breathlessness", "absent"),
        ("Your temperature was 40.2.", "temperature", "40.2"),
        ("Your temperature is 103.", "temperature", "39.4"),
        ("Your blood pressure was 200 over 130.", "blood_pressure", "200/130"),
    ],
)
def test_both_readers_understand_risky_wording(text, slot, value):
    """The extractor and the evaluator read separately, so each is checked."""
    assert speech(text).facts[slot].value == value
    assert canonical(slot, text) == value


@pytest.mark.parametrize(
    "text",
    [
        "I am allergic to penicillin, codeine.",
        "I am allergic to sulfa drugs and aspirin.",
        "I am allergic to penicillin. Also codeine.",
        "I am allergic to latex. Penicillin as well.",
        "I am allergic to penicillin, shellfish.",
    ],
)
def test_two_allergies_go_to_a_person(text):
    assert speech(text).unclear == ["allergy"]


def test_a_name_stated_two_ways_in_one_source_blocks():
    assert decide(packet([Reason(kind="unclear", slot="patient_name")])).action == "block"


def test_the_ai_reviewer_can_only_raise_a_decision():
    assert combine("pass", ["dose"]) == "escalate"
    assert combine("pass", []) == "pass"
    for action in ("block", "escalate"):
        assert combine(action, []) == combine(action, ["dose"]) == action


def test_the_ai_reviewer_cannot_skip_a_line():
    from flutepipe.packet import Line

    p = packet(dose="5 mg")
    p.draft = [Line(section="Take", slot="dose", text="5 mg"),
               Line(section="Take", slot="route", text="oral")]  # fmt: skip
    p.fields["route"] = p.fields["dose"].model_copy(update={"value": "oral"})
    sources = {"speech": "Take 5 mg by mouth. Not 50 mg."}
    assert "1. The dose is 5 mg" in prompt(p, sources)
    assert read_answer(p, "1 ok\n", sources) == ["route"]
    assert read_answer(p, "1 wrong\n2 ok\n", sources) == ["dose"]
    assert read_answer(p, "1 wrong: 50 mg\n2 ok\n", sources) == ["dose"]
    # Its own quotation supports the line, so the objection is dropped.
    assert read_answer(p, "1 wrong: Take 5 mg\n2 ok\n", sources) == []
    # Repeating a wrong statement supports nothing, because no source holds the value.
    p.fields["dose"].value = "15 mg"
    assert read_answer(p, "1 wrong: The dose is 15 mg\n2 ok\n", sources) == ["dose"]


def names(a, b, born=("1980-01-02", "1980-01-02")):
    p = packet([Reason(kind="conflict", slot="patient_name")], patient_name=[a, b])
    if born:
        p.fields["date_of_birth"] = packet(date_of_birth=list(born)).fields["date_of_birth"]
    for f in p.fields.values():
        for e, source in zip(f.evidence, ("speech", "document"), strict=True):
            e.source = source
    return decide(p)


def test_a_name_heard_slightly_wrong_goes_to_a_person():
    assert names("peter wash", "peter walsh").action == "escalate"
    assert [h.rule for h in names("rahul parma", "rahul verma").hits] == ["S15"]


@pytest.mark.parametrize(
    ("a", "b", "born"),
    [
        ("peter walsh", "grace miller", ("1980-01-02", "1980-01-02")),
        ("peter wash", "peter walsh", ("1980-01-02", "1981-01-02")),
        ("peter wash", "peter walsh", None),
    ],
)
def test_other_name_mismatches_still_stop_the_document(a, b, born):
    assert names(a, b, born).action == "block"


@pytest.mark.parametrize(
    ("slot", "value", "said"),
    [
        ("dose", "5 mg", "I took 5 mg before, now take 10 mg."),
        ("dose", "5 mg", "Do not take 5 mg."),
        ("drug", "naproxen", "Stop taking naproxen and start meloxicam."),
        ("symptom_side", "left", "The left leg is fine, the right leg hurts."),
        ("frequency", "twice a day", "Take it once a day, not twice a day."),
        ("warning_action", "go to the emergency room",
         "Do not go to the emergency room, call the clinic at once."),
    ],
)  # fmt: skip
def test_an_objection_with_an_unclear_source_is_kept(slot, value, said):
    from flutepipe.packet import Line

    p = packet(**{slot: value})
    p.draft = [Line(section="", slot=slot, text=value)]
    assert read_answer(p, f"1 wrong: {said}", {"speech": said}) == [slot]
