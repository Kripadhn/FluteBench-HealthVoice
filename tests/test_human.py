"""The human-voice score, with a made-up recording in place of the PriMock57 files."""

import numpy as np
import pytest
import soundfile as sf

from flutebench import human
from flutescribe.schema import Token

GRID = """
        intervals [1]:
            xmin = 0
            xmax = 2.0
            text = "I took ibuprofen, 400 milligrams, and I have no fever."
        intervals [2]:
            xmin = 2.0
            xmax = 3.0
            text = "<UNSURE>something about</UNSURE> aspirin"
        intervals [3]:
            xmin = 3.0
            xmax = 3.5
            text = "Okay."
"""


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "audio").mkdir()
    (tmp_path / "transcripts").mkdir()
    for who in ("doctor", "patient"):
        sf.write(tmp_path / "audio" / f"day1_{who}.wav", np.zeros(16000 * 4), 16000)
        (tmp_path / "transcripts" / f"day1_{who}.TextGrid").write_text(GRID)
    return tmp_path


def test_unsure_and_very_short_parts_are_left_out():
    (only,) = human.utterances(GRID)
    assert only[:2] == (0, 2) and "ibuprofen" in only[2]


def test_lost_words_are_counted_by_kind(folder, monkeypatch):
    class Stub:
        def transcribe(self, samples):
            return [Token(text=w) for w in "I took profen 400 mg and I have fever".split()]

    monkeypatch.setitem(human.SPEECH, "whisper-turbo", lambda models: Stub())
    result = human.score(folder, ["whisper-turbo"])
    doctor = result["scores"][0]
    assert result["consultations"] == 1 and doctor["words"] == 10
    assert doctor["word_errors"] == 2
    assert doctor["medicine names lost"] == doctor["medicine names said"] == 1
    assert (doctor["numbers said"], doctor["numbers lost"]) == (1, 0)
    assert (doctor["negative words said"], doctor["negative words lost"]) == (1, 1)


def test_a_missing_download_is_explained(folder, monkeypatch):
    monkeypatch.setitem(human.SPEECH, "whisper-turbo", lambda models: None)
    (folder / "audio" / "day1_doctor.wav").write_text("version https://git-lfs.github.com/spec/v1")
    with pytest.raises(SystemExit, match="git lfs pull"):
        human.score(folder, ["whisper-turbo"])
