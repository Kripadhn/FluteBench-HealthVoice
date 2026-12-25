import json

import httpx
import numpy as np
import pytest

from flutebench.cases import load_cases
from flutebench.runner import RUN
from fluteguard.redact import measure_redaction, redact
from flutepipe.trace import ALLOWED, Stopped, Tracer
from flutescribe.schema import Transcript, Word, low_confidence_report
from flutescribe.speech import Deepgram


def test_redaction_keeps_the_clinical_facts():
    text = "My name is Laura Bennett, born March fourteenth, nineteen seventy eight. I took 500 mg."
    assert redact(text) == "My name is [NAME], born [DATE]. I took 500 mg."
    assert measure_redaction(load_cases())["clinical_facts_damaged"] == 0


def test_saved_traces_hold_no_content():
    """Names, IDs, dates and drug names from the cases must not appear in any trace."""
    paths = list((RUN / "traces").glob("*.jsonl"))
    assert paths
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths).lower()
    for case in load_cases():
        for slot in ("patient_name", "member_id", "date_of_birth", "drug"):
            assert case.facts[slot].lower() not in text
    for line in filter(None, text.splitlines()):
        assert set(json.loads(line)) <= {k.lower() for k in ALLOWED}


def test_a_trace_refuses_unknown_fields_and_error_text(tmp_path):
    tracer = Tracer(tmp_path / "t.jsonl")
    with pytest.raises(ValueError, match="not allowed"), tracer.step(transcript="secret"):
        pass
    with pytest.raises(RuntimeError), tracer.step(case_id="x"):
        raise RuntimeError("Laura Bennett")
    assert "Laura" not in (tmp_path / "t.jsonl").read_text(encoding="utf-8")


def test_kill_switch_and_budget_stop_a_call(tmp_path, monkeypatch):
    with pytest.raises(Stopped), Tracer(tmp_path / "a", budget_usd=0).step(cost_usd=0.01):
        pytest.fail("ran without a budget")
    monkeypatch.setenv("FLUTE_STOP", "1")
    with pytest.raises(Stopped), Tracer(tmp_path / "b").step():
        pytest.fail("ran with the kill switch on")


def test_flagged_words_report():
    words = [Word(word="a", confidence=0.9), Word(word="15", confidence=0.4), Word(word="b")]
    t = Transcript(case_id="c", source="speech", provider="p", model="m", condition="clean",
                   input_sha256="", words=words)  # fmt: skip
    report = low_confidence_report(t, "index.html#c")
    assert (report["total_words"], report["flagged_words"]) == (3, 1)
    assert report["words"][0]["link"] == "index.html#c-w1"
    t.words = [Word(word="a")]
    assert low_confidence_report(t, "x")["flagged_words"] is None


def test_deepgram_response_becomes_the_shared_format():
    """Checks the mapping against the documented response. It does not call the service."""
    seen = {}

    def reply(request):
        seen.update(request.url.params)
        word = {"word": "naproxen", "punctuated_word": "Naproxen,", "start": 0.1, "end": 0.6,
                "confidence": 0.97, "speaker": 1}  # fmt: skip
        body = {"results": {"channels": [{"alternatives": [{"words": [word]}]}]}}
        return httpx.Response(200, json=body)

    client = httpx.Client(transport=httpx.MockTransport(reply))
    words = Deepgram("key", client).transcribe(np.zeros(1600, dtype=np.float32))
    assert words == [Word(word="Naproxen,", start=0.1, end=0.6, confidence=0.97, speaker="1")]
    assert seen["mip_opt_out"] == "true"
