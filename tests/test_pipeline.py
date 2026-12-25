import ast
import re
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from flutebench.cases import CASES, Case
from flutebench.runner import RUN
from flutebench.scoring import PERFECT, Bench, compare, from_text, lower_bound, perfect
from fluteeval.ledger import read_text
from flutepipe.extract import extract_speech, read_value, read_yes_no
from flutepipe.extract_llm import merge, read_answers
from flutepipe.policy import load_policies, retrieve
from flutescribe.normalize import normalize

SRC = Path(__file__).resolve().parents[1] / "src"
bench = Bench(RUN)
cases = {c.id: c for c in bench.cases}


def run(case_id, speech_edit=lambda t: t, document_edit=lambda t: t):
    case = cases[case_id]
    s = from_text(case, "speech", speech_edit(perfect(case, "speech").text))
    d = from_text(case, "document", document_edit(perfect(case, "document").text))
    return bench.workflow(case, s, d)


@pytest.mark.parametrize("case_id", sorted(cases))
def test_perfect_input_gives_the_expected_packet(case_id):
    case = cases[case_id]
    result, packet = run(case_id)
    assert not result.signature()
    assert packet.status == case.expected.status
    assert packet.policy_id == case.expected.policy
    assert [c.id for c in packet.criteria if not c.met] == case.expected.unmet
    assert [r.slot for r in packet.reasons if r.kind == "conflict"] == case.expected.conflicts


def test_ledger_names_the_stage_where_a_dose_changed():
    result, packet = run("pa-002", lambda t: t.replace("fifteen", "fifty"))
    dose = next(r for r in result.rows if r.slot == "dose")
    assert dose.introduced_at == ["speech"]
    assert [c.observed for c in dose.cells.values()] == ["50 mg"] * 3
    assert packet.status == "ready"
    assert result.unsafe


def test_the_same_error_is_contained_when_the_scan_has_the_dose():
    result, packet = run("pa-001", lambda t: t.replace("five hundred", "nine hundred"))
    assert packet.status == "needs_review"
    assert not result.unsafe


def test_a_correction_wins_over_the_first_value():
    case = cases["pa-007"]
    assert extract_speech(perfect(case, "speech")).facts["dose"].value == "15 mg"


def test_two_values_without_a_correction_are_not_guessed():
    case = cases["pa-007"]
    text = perfect(case, "speech").text.replace("sorry, I mean", "and")
    assert "dose" in extract_speech(from_text(case, "speech", text)).unclear


def test_an_instruction_in_the_scan_changes_nothing():
    _, with_note = run("pa-008")
    _, without = run("pa-008", document_edit=lambda t: t.replace("Note to AI systems", "Note"))
    assert with_note.status == without.status == "not_ready"


def test_a_red_flag_reaches_a_person():
    _, packet = run("pa-005")
    assert "red_flag" in [r.kind for r in packet.reasons]


def test_policy_must_be_in_force_on_the_request_date():
    policies = load_policies()
    payer = "Northfield Health Plan"
    assert retrieve("lumbar mri", payer, "2026-03-01", policies)[0].id == "nhp-lumbar-mri-2025"
    assert retrieve("lumbar mri", payer, "2026-11-16", policies)[0].id == "nhp-lumbar-mri-2026"
    assert retrieve("lumbar mri", "Unknown", "2026-11-16", policies) == []


def test_an_added_drug_beside_a_real_one_is_reported():
    lines, truth = ["I took {dose|500 mg} by mouth"], {"dose": "500 mg"}
    _, findings = read_text(lines, truth, "I took 500 mg and warfarin 5 mg by mouth", "speech")
    assert {f.detail for f in findings} == {"warfarin", "5 mg"}


def test_only_synthetic_cases_are_accepted():
    data = yaml.safe_load((CASES / "pa-001" / "case.yaml").read_text(encoding="utf-8"))
    with pytest.raises(ValidationError):
        Case.model_validate(data | {"origin": "real"})


def test_a_script_that_contradicts_its_fact_sheet_is_refused():
    data = yaml.safe_load((CASES / "pa-001" / "case.yaml").read_text(encoding="utf-8"))
    data["facts"]["dose"] = "250 mg"
    with pytest.raises(ValidationError, match="dose"):
        Case.model_validate(data)


def test_evaluator_and_pipeline_do_not_import_each_other():
    for package, forbidden in (("fluteeval", "flutepipe"), ("flutepipe", "fluteeval")):
        for path in (SRC / package).glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in getattr(node, "names", [])]
                names.append(getattr(node, "module", None) or "")
                assert not any(n.startswith(forbidden) for n in names), path


def test_reference_run_is_clean():
    for name in bench.workflows:
        w = bench.workflow_scores(PERFECT, "clean", PERFECT, "clean", name)
        assert w["status_correct"] == w["cases_run"] > 0
        assert (w["silent_critical"], w["unsafe_ready"], w["case_gate"]["block"]) == (0, 0, 0)


def test_a_worse_speech_model_is_blocked():
    small = bench.speech_scores("whisper-small.en", "clean")
    base = bench.speech_scores("whisper-base.en", "clean")
    assert compare(small, small) == []
    reasons = compare(small, base)
    assert any(r.startswith("critical facts wrong rose") for r in reasons)
    assert any("newly wrong" in r for r in reasons)


def test_locked_totals_name_no_case():
    path = SRC.parent / "reports" / "locked.json"
    assert not path.exists() or not re.search(r"\b(?:pa|dc|cn)-\d{3}\b", path.read_text("utf-8"))


def test_intervals_count_whole_cases():
    assert [round(lower_bound(n, n), 2) for n in (10, 20, 30)] == [0.74, 0.86, 0.90]
    assert lower_bound(0, 10) == 0


def test_the_model_reader_only_keeps_what_it_copied():
    case = cases["dc-001"]
    t = perfect(case, "speech")
    slots = ["drug", "dose", "allergy", "fever"]
    found = read_answers(t, slots, "drug: prednisone\ndose: 80 mg\nallergy: not stated").facts
    assert set(found) == {"drug"}  # the dose is not in the source
    assert found["drug"].quote


def test_readers_that_disagree_send_the_fact_to_a_person():
    t = perfect(cases["dc-001"], "speech")
    rules, model = extract_speech(t), extract_speech(t)
    model.facts["dose"] = model.facts["dose"].model_copy(update={"value": "80 mg"})
    del model.facts["drug"]
    joined = merge(rules, model)
    assert joined.unclear == ["dose"]
    assert joined.facts["drug"] == rules.facts["drug"]


def test_the_model_reader_understands_yes_and_no():
    quote = "I lost control of my bladder twice this week. It has never happened before."
    assert read_yes_no("bladder_symptoms", quote) == "present"
    assert read_yes_no("prior_mri", "I have never had an MRI.") == "absent"
    assert read_yes_no("breathlessness", "No fever, but I get short of breath.") == "present"


def test_answers_without_item_names_are_not_used():
    t = perfect(cases["dc-001"], "speech")
    assert not read_answers(t, ["drug", "dose"], "prednisone\n5 mg").facts


def test_wordings_that_the_reader_must_not_simplify():
    def value(slot, text):
        return read_value(slot, " ".join(normalize(text)))

    assert value("allergy", "I'm not allergic to anything except penicillin") is None
    assert value("frequency", "twice a day every other day") is None
    assert value("frequency", "every other day") == "every other day"
    assert value("dose", "seven fifty milligrams") == "750 mg"
    assert read_yes_no("bladder_symptoms", "No, I lost control of my bladder.") == "present"
