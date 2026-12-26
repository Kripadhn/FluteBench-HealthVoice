"""Run the local language models and save their answers. Scoring reads only the saved answers."""

import json
import time
from hashlib import sha256
from pathlib import Path

from flutepipe.extract import Extraction
from flutepipe.extract_llm import LocalExtractor, merge, read_answers
from flutepipe.packet import Packet, required
from flutepipe.reviewer import LocalReviewer, prompt, read_answer
from flutescribe.schema import Transcript

from .cases import Case
from .media import MODELS

REVIEWER_FILE = MODELS / "granite-4.0-micro-q4_k_m.gguf"
EXTRACTOR_FILE = MODELS / "qwen3-4b-instruct-2507-q4_k_m.gguf"


def answer_path(run: Path, kind: str, t: Transcript) -> Path:
    return run / kind / t.model.replace("/", "_") / t.condition / f"{t.case_id}.json"


def saved(run: Path, kind: str, t: Transcript) -> dict | None:
    """The saved answer, but only if it was given for exactly this text."""
    path = answer_path(run, kind, t)
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if data["text"] == t.text else None


def save_answer(run: Path, kind: str, t: Transcript, **data) -> None:
    path = answer_path(run, kind, t)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"text": t.text, **data}, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def with_model(run: Path, rules: Extraction, t: Transcript, workflow: str) -> Extraction:
    """The rules' facts joined with the model's, if the model has read this text."""
    answer = saved(run, "extraction", t)
    if answer is None:
        return rules
    return merge(rules, read_answers(t, required(workflow), answer["answer"]))


def run_extractor(run: Path, work: list[tuple[Case, Transcript]], threads: int = 4) -> None:
    model = LocalExtractor(EXTRACTOR_FILE, threads)
    for case, t in work:
        if saved(run, "extraction", t):
            continue
        start = time.perf_counter()
        answer = model.answer(t, case.workflow)
        seconds = round(time.perf_counter() - start, 1)
        save_answer(run, "extraction", t, model=model.name, seconds=seconds, answer=answer)
        print(f"{case.id} {t.source} {seconds}s", flush=True)


# AI review. A review is found again by the exact question that was asked.


def _review_path(run: Path, packet: Packet, sources: dict[str, str]) -> Path:
    digest = sha256(prompt(packet, sources).encode()).hexdigest()[:16]
    return run / "ai-review" / f"{packet.case_id}-{digest}.json"


def saved_concerns(run: Path, packet: Packet, sources: dict[str, str]) -> list[str] | None:
    path = _review_path(run, packet, sources)
    if not path.exists():
        return None
    return read_answer(packet, json.loads(path.read_text(encoding="utf-8"))["answer"], sources)


def run_reviewer(run: Path, work: list[tuple[Packet, dict[str, str]]], threads: int = 4) -> None:
    model = LocalReviewer(REVIEWER_FILE, threads)
    (run / "ai-review").mkdir(parents=True, exist_ok=True)
    for packet, sources in work:
        path = _review_path(run, packet, sources)
        if path.exists():
            continue
        start = time.perf_counter()
        answer = model.answer(packet, sources)
        seconds = round(time.perf_counter() - start, 1)
        text = json.dumps({"model": model.name, "seconds": seconds, "answer": answer}) + "\n"
        path.write_text(text, encoding="utf-8", newline="\n")
        print(f"{packet.case_id} {seconds}s", flush=True)
