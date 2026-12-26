"""Speech adapters. Each one turns 16 kHz mono samples into the shared word list."""

import io
import math
import os
import wave
from pathlib import Path
from typing import Protocol

import numpy as np

from .azure import azure_endpoint
from .schema import Place, Token

RATE = 16000
LONGEST = 28 * RATE


class SpeechAdapter(Protocol):
    name: str
    provider: str
    model: str
    local: bool

    def transcribe(self, samples: np.ndarray) -> list[Token]: ...


class Splitter:
    """Cuts a recording at its silences into pieces of at most 28 seconds."""

    def __init__(self, models: Path):
        import sherpa_onnx

        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(models / "silero_vad.onnx")
        config.silero_vad.threshold = 0.3
        config.silero_vad.min_silence_duration = 0.35
        config.silero_vad.max_speech_duration = 20
        config.sample_rate = RATE
        self._vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=600)

    def __call__(self, samples: np.ndarray):
        window = 512
        self._vad.reset()
        for i in range(0, len(samples) - window, window):
            self._vad.accept_waveform(samples[i : i + window])
        self._vad.flush()
        spans = []
        while not self._vad.empty():
            seg = self._vad.front
            spans.append((seg.start, seg.start + len(seg.samples)))
            self._vad.pop()
        # The detector clips word edges, so keep a little audio on both sides.
        pad = int(0.2 * RATE)
        for a, b in spans:
            a, b = max(0, a - pad), min(len(samples), b + pad)
            # With loud background voices there may be no silence to split at. Whisper drops
            # everything after 30 seconds, so longer pieces are cut before that.
            for start in range(a, b, LONGEST):
                yield start / RATE, samples[start : min(b, start + LONGEST)]


class _LocalSherpa:
    """Shared by the local models: split at silences, then decode each piece."""

    provider = "local (sherpa-onnx)"
    local = True
    recognizer = None

    def __init__(self, models: Path):
        self._split = Splitter(models)

    def transcribe(self, samples: np.ndarray) -> list[Token]:
        words: list[Token] = []
        for offset, piece in self._split(samples):
            stream = self.recognizer.create_stream()
            stream.accept_waveform(RATE, piece)
            self.recognizer.decode_stream(stream)
            words += self._words(stream.result, offset, len(piece) / RATE)
        return words

    def _words(self, result, offset: float, seconds: float) -> list[Token]:
        raise NotImplementedError


class Whisper(_LocalSherpa):
    def __init__(self, models: Path, size: str):
        import sherpa_onnx

        super().__init__(models)
        self.name = f"whisper-{size}"
        self.model = f"openai/whisper-{size} int8"
        p = models / f"sherpa-onnx-whisper-{size}"
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(p / f"{size}-encoder.int8.onnx"),
            decoder=str(p / f"{size}-decoder.int8.onnx"),
            tokens=str(p / f"{size}-tokens.txt"),
            num_threads=2,
        )

    def _words(self, result, offset, seconds):
        # This export reports neither word times nor certainty. Only the segment is known.
        place = Place(seconds=(round(offset, 2), round(offset + seconds, 2)), exact=False)
        return [Token(text=w, place=place) for w in result.text.split()]


class Parakeet(_LocalSherpa):
    name = "parakeet-tdt-0.6b-v2"
    model = "nvidia/parakeet-tdt-0.6b-v2 int8"

    def __init__(self, models: Path):
        import sherpa_onnx

        super().__init__(models)
        p = models / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(p / "encoder.int8.onnx"),
            decoder=str(p / "decoder.int8.onnx"),
            joiner=str(p / "joiner.int8.onnx"),
            tokens=str(p / "tokens.txt"),
            model_type="nemo_transducer",
            num_threads=2,
        )

    def _words(self, result, offset, seconds):
        groups: list[list[int]] = []
        for i, token in enumerate(result.tokens):
            if token.startswith(" ") or not groups:
                groups.append([])
            groups[-1].append(i)
        words = []
        for g in groups:
            text = "".join(result.tokens[i] for i in g).strip()
            if not text:
                continue
            words.append(
                Token(
                    text=text,
                    place=Place(
                        seconds=(
                            round(offset + result.timestamps[g[0]], 2),
                            round(offset + result.timestamps[g[-1]] + result.durations[g[-1]], 2),
                        )
                    ),
                    # A word is only as certain as its least certain piece.
                    certainty=round(math.exp(min(result.ys_log_probs[i] for i in g)), 4),
                )
            )
        return words


class Deepgram:
    """Optional cloud comparison. Sends audio out, so synthetic cases only."""

    name = "deepgram-nova-3-medical"
    provider = "deepgram"
    model = "nova-3-medical"
    local = False

    def __init__(self, api_key: str | None = None, client=None):
        import httpx

        self._key = api_key or os.environ["DEEPGRAM_API_KEY"]
        self._client = client or httpx.Client(timeout=120)

    def transcribe(self, samples: np.ndarray) -> list[Token]:
        pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
        response = self._client.post(
            "https://api.deepgram.com/v1/listen",
            params={
                "model": self.model,
                "smart_format": "true",
                "diarize": "true",
                "mip_opt_out": "true",  # do not keep the audio for model training
                "encoding": "linear16",
                "sample_rate": str(RATE),
            },
            headers={"Authorization": f"Token {self._key}", "Content-Type": "audio/raw"},
            content=pcm,
        )
        response.raise_for_status()
        words = response.json()["results"]["channels"][0]["alternatives"][0]["words"]
        return [
            Token(
                text=w.get("punctuated_word", w["word"]),
                place=Place(seconds=(w["start"], w["end"])),
                certainty=w["confidence"],
                voice=str(w["speaker"]) if "speaker" in w else None,
            )
            for w in words
        ]


class AzureSpeech:
    """Optional cloud comparison. Sends audio out, so synthetic cases only.

    Uses the short-audio service, which takes up to 60 seconds at a time and is covered by the
    free allowance. It gives one certainty for each piece and no word times.
    """

    name = "azure-speech"
    provider = "azure"
    model = "azure speech to text, short audio v1"
    local = False

    def __init__(self, models: Path | None, client=None, split=None):
        import httpx

        self._url = azure_endpoint("AZURE_SPEECH_ENDPOINT")
        self._key = os.environ["AZURE_SPEECH_KEY"]
        self._client = client or httpx.Client(timeout=120)
        self._split = split or Splitter(models)

    def transcribe(self, samples: np.ndarray) -> list[Token]:
        tokens: list[Token] = []
        for offset, piece in self._split(samples):
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes((np.clip(piece, -1, 1) * 32767).astype("<i2").tobytes())
            response = self._client.post(
                f"{self._url}/stt/speech/recognition/conversation/cognitiveservices/v1",
                params={"language": "en-US", "format": "detailed", "profanity": "raw"},
                headers={
                    "Ocp-Apim-Subscription-Key": self._key,
                    "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
                    "Accept": "application/json",
                },
                content=buffer.getvalue(),
            )
            response.raise_for_status()
            body = response.json()
            if body["RecognitionStatus"] in ("NoMatch", "InitialSilenceTimeout"):
                continue  # no speech in this piece
            if body["RecognitionStatus"] != "Success":
                raise RuntimeError(f"Azure Speech answered {body['RecognitionStatus']}")
            best = body["NBest"][0]
            seconds = (round(offset, 2), round(offset + len(piece) / RATE, 2))
            place = Place(seconds=seconds, exact=False)
            tokens += [
                Token(text=t, place=place, certainty=best["Confidence"])
                for t in best["Display"].split()
            ]
        return tokens


SPEECH = {
    "whisper-base.en": lambda m: Whisper(m, "base.en"),
    "whisper-small.en": lambda m: Whisper(m, "small.en"),
    "whisper-turbo": lambda m: Whisper(m, "turbo"),
    "parakeet-tdt-0.6b-v2": Parakeet,
    "deepgram-nova-3-medical": lambda m: Deepgram(),
    "azure-speech": AzureSpeech,
}
LOCAL_SPEECH = ("whisper-base.en", "whisper-small.en", "whisper-turbo", "parakeet-tdt-0.6b-v2")
