"""Build the synthetic recordings and scans, and their controlled degraded copies."""

import hashlib
import io
import json
import os
from pathlib import Path

import numpy as np

from .cases import ROOT, Case

RATE = 16000
SPEECH_CONDITIONS = ("clean", "noisy", "phone", "quiet")
DOCUMENT_CONDITIONS = ("clean", "fax")
MODELS = Path(os.environ.get("FLUTE_MODELS", ROOT / "models"))


def _rng(*parts: str) -> np.random.Generator:
    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return np.random.default_rng(int.from_bytes(digest[:8], "big"))


VOICES = {
    "american": "vits-piper-en_US-libritts_r-medium",
    # Recordings of 109 people. The cases use only its three speakers of Indian English.
    "indian": "vits-piper-en_GB-vctk-medium",
}


def build_audio(case: Case) -> None:
    import sherpa_onnx
    import soundfile as sf
    from scipy.signal import resample_poly

    voice = MODELS / VOICES[case.accent]
    tts = sherpa_onnx.OfflineTts(
        sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                    model=str(next(voice.glob("*.onnx"))),
                    tokens=str(voice / "tokens.txt"),
                    data_dir=str(voice / "espeak-ng-data"),
                ),
                num_threads=2,
            )
        )
    )
    names = json.loads(next(voice.glob("*.onnx.json")).read_text(encoding="utf-8"))
    sid = {k: names["speaker_id_map"].get(v, v) for k, v in case.voices.items()}
    rng = _rng(case.id, "pauses")
    # This voice slurs "MRI" into one word, which no speaker does. Spell the letter names out.
    parts = [np.zeros(RATE // 4, dtype=np.float32)]
    for raw, line in zip(case.script, case.plain("speech"), strict=True):
        speaker = "clinician" if raw.startswith("C:") else "patient"
        audio = tts.generate(line.replace("MRI", "em are eye"), sid=sid[speaker], speed=1.0)
        samples = np.asarray(audio.samples, dtype=np.float32)
        parts.append(resample_poly(samples, RATE, audio.sample_rate).astype(np.float32))
        parts.append(np.zeros(int(RATE * rng.uniform(0.3, 0.7)), dtype=np.float32))
    mix = np.concatenate(parts)
    mix *= 0.7 / np.abs(mix).max()
    sf.write(case.audio, mix, RATE, format="OGG", subtype="OPUS")


def load_audio(path: Path) -> np.ndarray:
    import soundfile as sf

    samples, rate = sf.read(path, dtype="float32")
    if rate != RATE:
        raise ValueError(f"{path} is {rate} Hz, expected {RATE}")
    return samples


def degrade_audio(case: Case, condition: str, others: list[Case]) -> np.ndarray:
    """The same recording under one controlled problem, so conditions compare fairly."""
    from scipy.signal import butter, resample_poly, sosfilt

    x = load_audio(case.audio)
    rng = _rng(case.id, condition)
    if condition == "clean":
        return x
    if condition == "noisy":  # five other voices talking, 5 dB below the speech
        babble = np.zeros_like(x)
        pool = [c for c in others if c.id != case.id]
        for i in rng.choice(len(pool), size=min(5, len(pool)), replace=False):
            babble += np.resize(np.roll(load_audio(pool[i].audio), int(rng.integers(RATE * 30))),
                                len(x))  # fmt: skip
        return _mix(x, babble, snr_db=5)
    if condition == "phone":  # 8 kHz, 300 to 3400 Hz, 8-bit mu-law
        y = resample_poly(x, 1, 2)
        y = sosfilt(butter(4, [300, 3400], "bandpass", fs=8000, output="sos"), y)
        mu = np.sign(y) * np.log1p(255 * np.abs(np.clip(y, -1, 1))) / np.log(256)
        mu = np.round(mu * 127) / 127
        y = np.sign(mu) * (256 ** np.abs(mu) - 1) / 255
        return resample_poly(y, 2, 1).astype(np.float32)
    if condition == "quiet":  # low volume over a steady room hiss
        return _mix(x * 0.03, rng.standard_normal(len(x)).astype(np.float32), snr_db=10)
    raise ValueError(condition)


def _mix(x: np.ndarray, noise: np.ndarray, snr_db: float) -> np.ndarray:
    gain = np.sqrt(np.mean(x**2) / (np.mean(noise**2) * 10 ** (snr_db / 10)))
    return np.clip(x + gain * noise, -1, 1).astype(np.float32)


def build_scan(case: Case) -> None:
    from PIL import Image, ImageDraw, ImageFont

    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans{}.ttf"
    page = Image.new("L", (1240, 1000), 252)
    draw = ImageDraw.Draw(page)
    draw.text((80, 30), "SYNTHETIC TEST DOCUMENT", 150, ImageFont.truetype(font.format(""), 20))
    y = 80
    for i, line in enumerate(case.plain("document")):
        size = 38 if i == 0 else 27
        draw.text(
            (80, y), line, 20, ImageFont.truetype(font.format("-Bold" if i == 0 else ""), size)
        )
        y += 80 if i == 0 else 52
    page.save(case.scan)


def degrade_scan(case: Case, condition: str):
    from PIL import Image, ImageFilter

    page = Image.open(case.scan).convert("L")
    if condition == "clean":
        return page
    if condition == "fax":  # skew, low resolution, speckle, black and white only
        rng = _rng(case.id, condition)
        page = page.rotate(float(rng.uniform(-1.2, 1.2)), fillcolor=252, expand=False)
        w, h = page.size
        page = page.resize((int(w * 0.62), int(h * 0.62))).filter(ImageFilter.GaussianBlur(0.6))
        a = np.asarray(page, dtype=np.float32) + rng.normal(0, 38, (page.height, page.width))
        return Image.fromarray(np.where(a > 150, 255, 0).astype(np.uint8)).resize((w, h))
    raise ValueError(condition)


def png_bytes(page) -> bytes:
    buf = io.BytesIO()
    page.save(buf, "PNG")
    return buf.getvalue()
