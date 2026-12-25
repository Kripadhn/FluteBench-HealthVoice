"""The shared output format for every speech and document adapter."""

from pydantic import BaseModel


class Place(BaseModel):
    """Where in the source a piece of text came from, so a person can check it."""

    seconds: tuple[float, float] | None = None  # in a recording
    box: tuple[int, int, int, int] | None = None  # on a page: left, top, right, bottom
    exact: bool = True  # False if only the surrounding segment or line is known

    @staticmethod
    def around(places: "list[Place | None]") -> "Place | None":
        """The smallest place that holds all of these."""
        known = [p for p in places if p]
        times = [p.seconds for p in known if p.seconds]
        boxes = [p.box for p in known if p.box]
        if not known:
            return None
        return Place(
            seconds=(min(t[0] for t in times), max(t[1] for t in times)) if times else None,
            box=(
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
            if boxes
            else None,
            exact=all(p.exact for p in known),
        )


class Token(BaseModel):
    """One piece of text. Anything the model does not report stays empty, never guessed."""

    text: str
    place: Place | None = None
    certainty: float | None = None  # 0 to 1, on the model's own scale
    voice: str | None = None  # which speaker, if the model separates them


class Transcript(BaseModel):
    case_id: str
    source: str  # "speech" or "document"
    provider: str
    model: str
    condition: str
    input_sha256: str
    tokens: list[Token]
    # Document adapters keep line breaks, because forms are read line by line.
    lines: list[int] | None = None  # index of the first word of each line

    @property
    def text(self) -> str:
        if not self.lines:
            return " ".join(w.text for w in self.tokens)
        bounds = [*self.lines, len(self.tokens)]
        return "\n".join(
            " ".join(w.text for w in self.tokens[a:b])
            for a, b in zip(bounds, bounds[1:], strict=False)
        )


def low_confidence_report(t: Transcript, link: str, threshold: float = 0.7) -> dict:
    """Count, total and link for each word below the threshold."""
    known = [w for w in t.tokens if w.certainty is not None]
    flagged = [
        {
            "index": i,
            "word": w.text,
            "certainty": round(w.certainty, 3),
            "place": w.place.model_dump(exclude_none=True) if w.place else None,
            "link": f"{link}-w{i}",
        }
        for i, w in enumerate(t.tokens)
        if w.certainty is not None and w.certainty < threshold
    ]
    return {
        "case_id": t.case_id,
        "provider": t.provider,
        "model": t.model,
        "condition": t.condition,
        "threshold": threshold,
        "certainty_available": bool(known),
        "total_words": len(t.tokens),
        "flagged_words": len(flagged) if known else None,
        "words": flagged,
    }
