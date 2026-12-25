"""The shared output format for every speech and document adapter."""

from pydantic import BaseModel


class Word(BaseModel):
    word: str
    # None means the provider does not report it. It is never guessed.
    start: float | None = None
    end: float | None = None
    confidence: float | None = None
    speaker: str | None = None


class Transcript(BaseModel):
    case_id: str
    source: str  # "speech" or "document"
    provider: str
    model: str
    condition: str
    input_sha256: str
    words: list[Word]
    # Document adapters keep line breaks, because forms are read line by line.
    lines: list[int] | None = None  # index of the first word of each line

    @property
    def text(self) -> str:
        if not self.lines:
            return " ".join(w.word for w in self.words)
        bounds = [*self.lines, len(self.words)]
        return "\n".join(
            " ".join(w.word for w in self.words[a:b])
            for a, b in zip(bounds, bounds[1:], strict=False)
        )


def low_confidence_report(t: Transcript, link: str, threshold: float = 0.7) -> dict:
    """Count, total and link for each word below the threshold."""
    known = [w for w in t.words if w.confidence is not None]
    flagged = [
        {
            "index": i,
            "word": w.word,
            "confidence": round(w.confidence, 3),
            "start": w.start,
            "link": f"{link}-w{i}",
        }
        for i, w in enumerate(t.words)
        if w.confidence is not None and w.confidence < threshold
    ]
    return {
        "case_id": t.case_id,
        "provider": t.provider,
        "model": t.model,
        "condition": t.condition,
        "threshold": threshold,
        "confidence_available": bool(known),
        "total_words": len(t.words),
        "flagged_words": len(flagged) if known else None,
        "words": flagged,
    }
