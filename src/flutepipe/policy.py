"""System under test, step 2: find the payer policy that governs the request."""

import math
import re
from collections import Counter
from pathlib import Path

import yaml
from pydantic import BaseModel

POLICIES = Path(__file__).resolve().parents[2] / "cases" / "policies"


class Criterion(BaseModel):
    id: str = "red_flag"
    text: str
    rule: dict


class Policy(BaseModel):
    id: str
    workflow: str = "prior_auth"
    payer: str
    title: str
    note: str
    effective_from: str
    effective_to: str | None
    criteria: list[Criterion]
    red_flags: list[Criterion]


def load_policies() -> list[Policy]:
    return [
        Policy.model_validate(yaml.safe_load(p.read_text(encoding="utf-8")))
        for p in sorted(POLICIES.glob("*.yaml"))
    ]


def _tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def retrieve(
    query: str, payer: str, date: str, policies: list[Policy], workflow: str = "prior_auth"
) -> list[Policy]:
    """Filter by payer and date first, then rank by keyword (BM25)."""
    pool = [
        p
        for p in policies
        if p.workflow == workflow
        and p.payer == payer
        and p.effective_from <= date
        and (p.effective_to is None or date <= p.effective_to)
    ]
    docs = [Counter(_tokens(p.title + " " + " ".join(c.text for c in p.criteria))) for p in pool]
    if not docs:
        return []
    mean = sum(d.total() for d in docs) / len(docs)

    def score(d: Counter) -> float:
        total = 0.0
        for term in set(_tokens(query)):
            n = sum(term in x for x in docs)
            idf = math.log(1 + (len(docs) - n + 0.5) / (n + 0.5))
            total += idf * d[term] * 2.2 / (d[term] + 1.2 * (0.25 + 0.75 * d.total() / mean))
        return total

    order = sorted(range(len(pool)), key=lambda i: (-score(docs[i]), pool[i].id))
    return [pool[i] for i in order]
