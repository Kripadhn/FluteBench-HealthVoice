"""Test cases. The correct facts are written first, then the conversation and scan."""

import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from fluteeval.facts import SLOTS, canonical

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "cases"
LOCKED = Path(os.environ.get("FLUTE_LOCKED", ROOT / "locked"))

SPAN = re.compile(r"\{(\w+)\|([^}]*)\}")


class Expected(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ready", "needs_review", "not_ready"]
    policy: str
    unmet: list[str] = []
    conflicts: list[str] = []


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    title: str
    origin: Literal["synthetic"]  # the only origin the first version accepts
    tests: str
    payer: str = ""
    workflow: Literal["prior_auth", "discharge", "note"] = "prior_auth"
    split: Literal["development", "locked"] = "development"
    accent: Literal["american", "indian"] = "american"
    request_date: str
    voices: dict[str, int | str]  # Piper LibriTTS-R number, or VCTK speaker name
    facts: dict[str, str]
    # Facts the scan states differently on purpose.
    document_facts: dict[str, str] = {}
    script: list[str]
    document: list[str]
    expected: Expected

    @model_validator(mode="after")
    def _spans_match_facts(self) -> "Case":
        for source, lines in (("speech", self.script), ("document", self.document)):
            truth = self.truth(source)
            for line in lines:
                for slot, surface in SPAN.findall(line):
                    if slot not in SLOTS or slot not in truth:
                        raise ValueError(f"{self.id}: unknown fact '{slot}'")
                    got, want = canonical(slot, surface), canonical(slot, truth[slot])
                    if got is None or got != want:
                        raise ValueError(
                            f"{self.id} {source}: '{surface}' reads as {got}, "
                            f"but the fact sheet says {slot} = {want}"
                        )
        missing = set(self.facts) - self.slots_in("speech") - self.slots_in("document")
        if missing:
            raise ValueError(f"{self.id}: facts never stated: {sorted(missing)}")
        return self

    def truth(self, source: str) -> dict[str, str]:
        return self.facts | self.document_facts if source == "document" else self.facts

    def lines(self, source: str) -> list[str]:
        """Annotated lines, without the speaker prefix."""
        if source == "document":
            return self.document
        return [line.split(":", 1)[1].strip() for line in self.script]

    def plain(self, source: str) -> list[str]:
        return [SPAN.sub(r"\2", line) for line in self.lines(source)]

    def slots_in(self, source: str) -> set[str]:
        return {slot for line in self.lines(source) for slot, _ in SPAN.findall(line)}

    @property
    def folder(self) -> Path:
        return (LOCKED if self.split == "locked" else CASES) / self.id

    @property
    def audio(self) -> Path:
        return self.folder / "audio.ogg"

    @property
    def scan(self) -> Path:
        return self.folder / "scan.png"


def load_cases(split: str = "development", workflow: str | None = None) -> list[Case]:
    """Locked cases live outside the repository, in the folder named by FLUTE_LOCKED."""
    folder = LOCKED if split == "locked" else CASES
    cases = [
        Case.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")))
        for p in sorted(folder.glob("*/case.yaml"))
    ]
    return [c for c in cases if workflow in (None, c.workflow)]
