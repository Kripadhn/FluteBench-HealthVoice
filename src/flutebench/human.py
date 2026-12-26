"""Score the speech models on human voices: PriMock57, 57 mock consultations recorded by clinicians
and people acting as patients (CC BY 4.0, https://github.com/babylonhealth/primock57).

The recordings are not copied into this repository. Clone them with Git LFS, then run
`flutebench human-voices FOLDER`. There is no fact sheet for them, so this measures the words that
most often carry a critical fact: medicine names, numbers and negative words.
"""

import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import yaml
from rapidfuzz.distance import Levenshtein

from fluteeval.facts import NEGATORS
from flutescribe.normalize import normalize
from flutescribe.speech import RATE, SPEECH

from .cases import CASES
from .media import MODELS, load_audio

DRUGS = set(yaml.safe_load((CASES / "drugs.yaml").read_text(encoding="utf-8")))
INTERVAL = re.compile(r'xmin = ([\d.]+)\s+xmax = ([\d.]+)\s+text = "((?:[^"]|"")*)"')
KINDS = {
    "medicine names": lambda w: w in DRUGS,
    "numbers": lambda w: w[0].isdigit(),
    "negative words": lambda w: w in NEGATORS,
}


def utterances(grid: str) -> Iterator[tuple[float, float, list[str]]]:
    """What was said and when. Parts that the transcriber was unsure of are left out."""
    for start, end, text in INTERVAL.findall(grid):
        words = [] if "<" in text else normalize(text.replace('""', '"'))
        if len(words) >= 3:
            yield float(start), float(end), words


def tally(said: list[str], heard: list[str]) -> Counter:
    """Word errors, and how many words of each kind were said and heard."""
    counts = Counter(words=len(said), word_errors=Levenshtein.distance(said, heard))
    kept = set()
    for tag, a, b, *_ in Levenshtein.opcodes(said, heard):
        if tag == "equal":
            kept |= set(range(a, b))
    for kind, belongs in KINDS.items():
        places = [i for i, w in enumerate(said) if belongs(w)]
        counts[f"{kind} said"] += len(places)
        counts[f"{kind} lost"] += sum(i not in kept for i in places)
    return counts


def score(folder: Path, models: list[str], limit: int | None = None) -> dict:
    grids = sorted((folder / "transcripts").glob("*.TextGrid"))
    consultations = sorted({g.stem.rsplit("_", 1)[0] for g in grids})[:limit]
    if not consultations:
        raise SystemExit(f"No transcripts in {folder}. Clone PriMock57 there first.")
    rows = []
    for model in models:
        adapter = SPEECH[model](MODELS)
        totals = {"doctor": Counter(), "patient": Counter()}
        for name in consultations:
            for speaker, counts in totals.items():
                audio = folder / "audio" / f"{name}_{speaker}.wav"
                if audio.stat().st_size < 1000:
                    raise SystemExit(f"{audio.name} is a Git LFS pointer. Run `git lfs pull`.")
                samples = load_audio(audio)
                grid = (folder / "transcripts" / f"{name}_{speaker}.TextGrid").read_text("utf-8")
                for start, end, said in utterances(grid):
                    piece = samples[int(max(0, start - 0.2) * RATE) : int((end + 0.2) * RATE)]
                    heard = normalize(" ".join(t.text for t in adapter.transcribe(piece)))
                    counts.update(tally(said, heard))
            print(model, name, flush=True)
        rows += [{"model": model, "speaker": s, **c} for s, c in totals.items()]
    return {
        "dataset": "PriMock57, CC BY 4.0",
        "consultations": len(consultations),
        "scores": rows,
    }
