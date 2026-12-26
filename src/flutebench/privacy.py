"""Score the redactor on hard examples: patterns alone, the local model alone, and both."""

from pathlib import Path

import yaml

from fluteguard.redact import measure_examples, redact
from fluteguard.redact_llm import LocalRedactor, remove_found

from .ai_runs import EXTRACTOR_FILE
from .cases import CASES


def _totals(lines: list[str], redactor) -> dict:
    """Totals only. An unseen line must not be shown, or it stops being unseen."""
    counts = measure_examples(lines, redactor)["right_of_total"]
    kept = counts.pop("keep", [0, 0])
    return {
        "identifiers": sum(total for _, total in counts.values()),
        "removed": sum(right for right, _ in counts.values()),
        "clinical_facts": kept[1],
        "clinical_facts_kept": kept[0],
        "removed_by_kind": {kind: f"{right} of {total}" for kind, (right, total) in counts.items()},
    }


def score(unseen: Path | None, threads: int = 4) -> dict:
    model = LocalRedactor(EXTRACTOR_FILE, threads)
    result = {"model": model.name}
    for name, path in (("open", CASES / "privacy.yaml"), ("unseen", unseen)):
        if path is None:
            continue
        lines = yaml.safe_load(path.read_text(encoding="utf-8"))
        answers: dict[str, str] = {}

        def alone(text: str, answers=answers) -> str:
            answers[text] = model.answer(text)
            return remove_found(text, answers[text])

        def both(text: str, answers=answers) -> str:
            return redact(remove_found(text, answers[text]))

        result[name] = {
            "patterns": _totals(lines, redact),
            "model": _totals(lines, alone),
            "both": _totals(lines, both),
        }
    return result
