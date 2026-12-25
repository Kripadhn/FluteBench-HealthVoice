"""Each safety rule, tried on a small document built for it."""

import pytest

from fluteeval.safety import RULES, decide
from flutepipe.extract import extract_speech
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
    assert speech("Take naproxen once daily as needed.").facts["frequency"].value.endswith("needed")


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
    assert "1. Take / dose: 5 mg" in prompt(p, {"speech": "Take 5 mg."})
    assert read_answer(p, "1 ok\n") == ["route"]
    assert read_answer(p, "1 wrong\n2 ok\n") == ["dose"]
