"""Who has checked the severity and safety rules.

An AI review and a clinician's review are different things and are never shown as the same. A
review counts only for the exact text it read: if a rule file changes, the review lapses.
"""

import hashlib
from typing import Literal

import yaml
from pydantic import BaseModel

from .cases import CASES

RULE_FILES = ("severity.yaml", "safety-rules.yaml", "drug-classes.yaml")


class Review(BaseModel):
    reviewer_type: Literal["ai", "clinician"]
    reviewer: str  # model name, or the clinician's name and role
    date: str
    rules_sha256: str
    outcome: Literal["accepted", "changes requested"]
    summary: str
    concerns: list[str] = []


def rules_hash() -> str:
    h = hashlib.sha256()
    for name in RULE_FILES:
        h.update((CASES / name).read_text(encoding="utf-8").encode())
    return h.hexdigest()


def load_reviews() -> list[Review]:
    path = CASES / "review.yaml"
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    return [Review.model_validate(r) for r in data]


def label() -> str:
    current = [r for r in load_reviews() if r.rules_sha256 == rules_hash()]
    if any(r.reviewer_type == "clinician" and r.outcome == "accepted" for r in current):
        return "Rules reviewed by a clinician"
    if any(r.reviewer_type == "ai" for r in current):
        return "AI-reviewed, not clinically reviewed"
    return "Not reviewed"
