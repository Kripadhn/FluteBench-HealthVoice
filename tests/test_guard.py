import json
import re
import time

import httpx
import numpy as np
import pytest
import yaml
from PIL import Image

from flutebench.cases import CASES, load_cases
from flutebench.runner import RUN, load
from fluteguard.redact import measure_examples, measure_redaction, redact
from fluteguard.redact_llm import remove_found
from flutepipe.trace import ALLOWED, Stopped, Tracer
from flutescribe.documents import AzureRead, GeminiRead
from flutescribe.schema import Place, Token, Transcript, low_confidence_report
from flutescribe.speech import AzureSpeech, Deepgram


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
            assert slot not in case.facts or case.facts[slot].lower() not in text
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
    words = [Token(text="a", certainty=0.9), Token(text="15", certainty=0.4), Token(text="b")]
    t = Transcript(case_id="c", source="speech", provider="p", model="m", condition="clean",
                   input_sha256="", tokens=words)  # fmt: skip
    report = low_confidence_report(t, "index.html#c")
    assert (report["total_words"], report["flagged_words"]) == (3, 1)
    assert report["words"][0]["link"] == "index.html#c-w1"
    t.tokens = [Token(text="a")]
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
    assert words == [
        Token(text="Naproxen,", place=Place(seconds=(0.1, 0.6)), certainty=0.97, voice="1")
    ]
    assert seen["mip_opt_out"] == "true"


@pytest.fixture
def azure(monkeypatch):
    for kind in ("SPEECH", "DOCUMENT"):
        monkeypatch.setenv(f"AZURE_{kind}_ENDPOINT", "https://demo.cognitiveservices.azure.com/")
        monkeypatch.setenv(f"AZURE_{kind}_KEY", "key")


def test_azure_speech_response_becomes_the_shared_format(azure):
    """Checks the mapping against the documented response. It does not call the service."""
    answers = [
        {
            "RecognitionStatus": "Success",
            "NBest": [{"Confidence": 0.9, "Display": "Naproxen, 500"}],
        },
        {"RecognitionStatus": "NoMatch"},
    ]
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=answers.pop(0)))
    )
    pieces = [(0.0, np.zeros(16000)), (2.0, np.zeros(16000))]
    tokens = AzureSpeech(None, client, lambda s: pieces).transcribe(np.zeros(1))
    place = Place(seconds=(0.0, 1.0), exact=False)
    assert tokens == [
        Token(text="Naproxen,", place=place, certainty=0.9),
        Token(text="500", place=place, certainty=0.9),
    ]


def _azure_read(address, status="succeeded"):
    word = {"content": "Naproxen", "polygon": [1, 2, 9, 2, 9, 5, 1, 5], "confidence": 0.8,
            "span": {"offset": 0, "length": 8}}  # fmt: skip
    page = {"words": [word], "lines": [{"spans": [{"offset": 0, "length": 8}]}]}

    def reply(request):
        if request.method == "POST":
            return httpx.Response(202, headers={"Operation-Location": address})
        return httpx.Response(200, json={"status": status, "analyzeResult": {"pages": [page]}})

    client = httpx.Client(transport=httpx.MockTransport(reply))
    return AzureRead(client, wait=0).read(Image.new("L", (10, 10)))


def test_azure_read_response_becomes_the_shared_format(azure):
    tokens, lines = _azure_read("https://demo.cognitiveservices.azure.com/result/1")
    assert tokens == [Token(text="Naproxen", place=Place(box=(1, 2, 9, 5)), certainty=0.8)]
    assert lines == [0]


def test_gemini_response_becomes_the_shared_format(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "key")
    answer = {"finishReason": "STOP", "content": {"parts": [{"text": "Dose: 5 mg\n\nRoute: oral"}]}}
    reply = httpx.MockTransport(lambda r: httpx.Response(200, json={"candidates": [answer]}))
    tokens, lines = GeminiRead(httpx.Client(transport=reply)).read(Image.new("L", (10, 10)))
    assert [t.text for t in tokens] == ["Dose:", "5", "mg", "Route:", "oral"]
    assert lines == [0, 3]
    answer["finishReason"] = "MAX_TOKENS"
    with pytest.raises(RuntimeError):
        GeminiRead(httpx.Client(transport=reply)).read(Image.new("L", (10, 10)))


def test_azure_key_only_goes_to_azure(azure, monkeypatch):
    with pytest.raises(RuntimeError):
        _azure_read("https://elsewhere.example/result/1")
    monkeypatch.setenv("AZURE_DOCUMENT_ENDPOINT", "https://elsewhere.example")
    with pytest.raises(ValueError):
        AzureRead()


def test_open_privacy_examples():
    lines = yaml.safe_load((CASES / "privacy.yaml").read_text(encoding="utf-8"))
    assert measure_examples(lines)["failed"] == []


def test_a_partly_removed_name_counts_as_missed(monkeypatch):
    monkeypatch.setattr("fluteguard.redact.redact", lambda text: text.replace("Laura", "[NAME]"))
    assert measure_examples(["I saw {name|Laura Bennett}."])["failed"]


def test_no_patient_name_is_left_in_the_saved_transcripts():
    for case in load_cases():
        # Speech models under every condition, and scans of clean and fax quality.
        for path in (RUN / "outputs").glob(f"*/*/{case.id}.json"):
            cleaned = redact(load(RUN, path.parts[-3], path.parts[-2], case.id).text)
            for word in case.facts["patient_name"].split():
                assert not re.search(rf"\b{word}\b", cleaned, re.I), path


def test_redaction_is_fast_on_long_text():
    start = time.perf_counter()
    redact("one two three four five, June 5 19. " * 500 + "Laura " * 2000 + "7 " * 3000)
    assert time.perf_counter() - start < 5


def test_the_model_pass_only_removes_what_is_in_the_text():
    text = "Is that Omar Haddad? Yes, Omar speaking. It is a long story, Doctor. I took 20 mg."
    answer = "NAME: omar haddad\nNAME: Doctor\nID: 999\nMEDICINE: 20 mg\nI cannot help."
    cleaned = remove_found(text, answer)
    assert (
        cleaned == "Is that [NAME]? Yes, Omar speaking. It is a long story, Doctor. I took 20 mg."
    )
    assert "Omar" not in remove_found(text, "NAME: Omar Haddad")
