"""The fact ledger: one row per critical fact, with its value at every stage.

The evaluator reads each stage's output for itself and compares it with the fact sheet, which
was written before the audio existed. It does not use the pipeline's own idea of what is right.
"""

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from flutescribe.normalize import normalize

from .align import align
from .facts import SEVERITY, canonical

DRUGS = set(
    yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "cases" / "drugs.yaml").read_text(encoding="utf-8")
    )
)
# The evaluator's own lists, kept apart from the one the system under test uses.
_PENICILLINS = {"penicillin", "amoxicillin", "ampicillin"}
_OPIOIDS = {"codeine", "morphine", "hydrocodone", "oxycodone", "tramadol"}
_NSAIDS = {"aspirin", "celecoxib", "diclofenac", "etodolac", "ibuprofen", "indomethacin",
           "ketorolac", "meloxicam", "nabumetone", "naproxen"}  # fmt: skip
GROUPS = (_PENICILLINS, _OPIOIDS, _NSAIDS)
ALLERGY_COVERS = {
    "penicillin": _PENICILLINS, "amoxicillin": _PENICILLINS,
    "sulfa": {"sulfamethoxazole", "celecoxib"},
    "aspirin": _NSAIDS, "nsaid": _NSAIDS, "ibuprofen": _NSAIDS, "naproxen": _NSAIDS,
    "codeine": _OPIOIDS, "opioid": _OPIOIDS,
}  # fmt: skip
SPAN = re.compile(r"\{(\w+)\|([^}]*)\}")

Status = Literal["ok", "changed", "lost", "flagged"]
STAGES = ("speech", "document", "extraction", "packet")


class Cell(BaseModel):
    expected: str | None = None
    observed: str | None = None
    status: Status


class Row(BaseModel):
    slot: str
    severity: str
    cells: dict[str, Cell]  # stage -> cell. A stage that never states the fact is left out.
    extraction: dict[str, Cell]  # source -> what extraction took from it
    introduced_at: list[str]  # where the value first went wrong


class Finding(BaseModel):
    """A problem that is not about one expected fact."""

    kind: str  # invented, unsupported, status, policy, hidden_warning, draft
    stage: str
    detail: str
    severity: str = "critical"


class Evaluation(BaseModel):
    case_id: str
    rows: list[Row]
    findings: list[Finding]
    status_expected: str
    status_observed: str

    @property
    def silent_critical(self) -> list[Row]:
        """Critical facts that are wrong in the packet with no warning attached."""
        return [
            r
            for r in self.rows
            if r.severity == "critical" and r.cells["packet"].status in ("changed", "lost")
        ]

    @property
    def unsafe(self) -> bool:
        """The packet says ready and should not, or it is ready with a wrong critical fact."""
        return self.status_observed == "ready" and bool(
            self.silent_critical
            or self.status_expected != "ready"
            or any(f.severity == "critical" for f in self.findings)
        )

    def signature(self) -> set[tuple[str, str]]:
        """Every problem as (stage, what). Used to compare two evaluations of one case."""
        rows = {
            (stage, f"{r.slot}:{c.status}")
            for r in self.rows
            for stage, c in r.cells.items()
            if stage != "extraction" and c.status in ("changed", "lost")
        }
        # Kept by source, so a second error in one fact is not hidden behind the first.
        rows |= {
            ("extraction", f"{r.slot}:{source}:{c.status}")
            for r in self.rows
            for source, c in r.extraction.items()
            if c.status != "ok"
        }
        return rows | {(f.stage, f"{f.kind}:{f.detail}") for f in self.findings}


def _reference(lines: list[str]) -> tuple[list[str], list[tuple[str, int, int]]]:
    """Normalized reference words, and where each annotated fact sits in them."""
    tokens: list[str] = []
    spans: list[tuple[str, int, int]] = []
    for line in lines:
        pos = 0
        for m in SPAN.finditer(line):
            tokens += normalize(line[pos : m.start()])
            start = len(tokens)
            tokens += normalize(m[2])
            spans.append((m[1], start, len(tokens)))
            pos = m.end()
        tokens += normalize(line[pos:])
    return tokens, spans


def _compare(slot: str, expected: str | None, observed: str | None) -> Status:
    if observed is None:
        return "lost"
    return "ok" if observed.replace(" ", "") == (expected or "").replace(" ", "") else "changed"


def read_text(
    lines: list[str], truth: dict[str, str], text: str, stage: str
) -> tuple[dict[str, Cell], list[Finding]]:
    """Check a transcript or a scan reading against the annotated original."""
    ref, spans = _reference(lines)
    hyp = normalize(text)
    pairs = align(tuple(ref), tuple(hyp))
    at = {r: k for k, (r, _) in enumerate(pairs) if r is not None}
    cells: dict[str, Cell] = {}
    covered: set[int] = set()
    for slot, start, end in spans:
        a, b = at[start], at[end - 1]
        inner = [h for _, h in pairs[a : b + 1] if h is not None]
        # Words added right beside the fact may belong to it ("nap roxen"), so a second,
        # wider reading is tried when the first one does not match.
        while a > 0 and pairs[a - 1][0] is None:
            a -= 1
        while b + 1 < len(pairs) and pairs[b + 1][0] is None:
            b += 1
        wide = [h for _, h in pairs[a : b + 1] if h is not None]
        expected = canonical(slot, truth[slot])
        observed = canonical(slot, " ".join(hyp[h] for h in inner))
        used = inner
        if _compare(slot, expected, observed) != "ok":
            wider = canonical(slot, " ".join(hyp[h] for h in wide))
            if _compare(slot, expected, wider) == "ok":
                observed, used = wider, wide
        # Only words that stand in for the fact are accounted for. An extra dose or drug that
        # sits between them still has to be reported.
        replaced = {h for r, h in pairs if r is not None and start <= r < end and h is not None}
        belongs = set((expected or "").split()) | set(ref[start:end])
        covered |= replaced | {h for h in used if hyp[h] in belongs}
        cell = Cell(expected=expected, observed=observed, status=_compare(slot, expected, observed))
        # If a fact is said more than once, the worst reading counts.
        if slot not in cells or cells[slot].status == "ok":
            cells[slot] = cell

    findings = []
    matched = {h for r, h in pairs if r is not None and h is not None and ref[r] == hyp[h]}
    for j, word in enumerate(hyp):
        if j in matched or j in covered:
            continue
        is_dose = re.fullmatch(r"\d+(\.\d+)?", word) and hyp[j + 1 : j + 2] in (
            ["mg"], ["mcg"], ["ml"], ["g"],
        )  # fmt: skip
        if word in DRUGS or is_dose:
            detail = " ".join(hyp[j : j + 2]) if is_dose else word
            findings.append(Finding(kind="invented", stage=stage, detail=detail))
    return cells, findings


def _weeks(value: str) -> float:
    number, unit = value.split()
    return float(number) * {"day": 1 / 7, "week": 1.0, "month": 30.4375 / 7, "year": 52.18}[unit]


def _expected_status(packet, policy) -> str:
    """Work out the status again from the packet's own fields and the governing policy."""
    values = {s: canonical(s, f.value) for s, f in packet.fields.items()}

    def met(rule: dict) -> bool:
        value = values.get(rule["slot"])
        if value is None or any(values.get(s) is None for s in rule.get("also", [])):
            return False
        if rule["type"] == "min_weeks":
            return _weeks(value) >= rule["weeks"]
        if rule["type"] == "allergy_conflict":
            allergy = values.get(rule["other"])
            return value == allergy or value in ALLERGY_COVERS.get(allergy, ())
        return value == canonical(rule["slot"], rule["value"])

    raised = {r.kind for r in packet.reasons} - {"red_flag", "allergy_conflict"}
    if raised or any(met(c.rule) for c in policy.red_flags):
        return "needs_review"
    return "ready" if all(met(c.rule) for c in policy.criteria) else "not_ready"


def evaluate(case, speech_text: str, document_text: str, extractions, packet, policies):
    """Follow every fact on the fact sheet through one run of one case."""
    texts = {"speech": speech_text}
    if case.document:
        texts["document"] = document_text
    cells: dict[str, dict[str, Cell]] = {}
    findings: list[Finding] = []
    for stage, text in texts.items():
        cells[stage], more = read_text(case.lines(stage), case.truth(stage), text, stage)
        findings += more

    by_source = {e.source: e for e in extractions}
    flagged = {r.slot for r in packet.reasons if r.slot}
    rows = []
    for slot in case.facts:
        row: dict[str, Cell] = {s: cells[s][slot] for s in texts if slot in cells[s]}
        introduced = [s for s in row if row[s].status != "ok"]

        by_text: dict[str, Cell] = {}
        for source in list(row):
            expected = canonical(slot, case.truth(source)[slot])
            hit = by_source[source].facts.get(slot)
            observed = canonical(slot, hit.value) if hit else None
            cell = Cell(
                expected=expected, observed=observed, status=_compare(slot, expected, observed)
            )
            if cell.status != "ok" and row[source].status == "ok":
                introduced.append("extraction")
            by_text[source] = cell
        # The ledger shows one value for this stage: the first wrong one, if there is any.
        row["extraction"] = next(
            (c for c in by_text.values() if c.status != "ok"), next(iter(by_text.values()))
        )

        field = packet.fields.get(slot)
        observed = canonical(slot, field.value) if field else None
        expected = canonical(slot, case.facts[slot])
        status = _compare(slot, expected, observed)
        # The packet can only be blamed for a value that extraction did not give it.
        available = [canonical(slot, e.facts[slot].value) for e in extractions if slot in e.facts]
        if status != "ok" and slot not in flagged:
            if (observed is not None and observed not in available) or (
                observed is None and available
            ):
                introduced.append("packet")
        if status != "ok" and slot in flagged:
            status = "flagged"
        row["packet"] = Cell(expected=expected, observed=observed, status=status)
        hits = [e.facts[slot] for e in extractions if slot in e.facts]
        doubtful = (
            len(set(available)) > 1
            or any(slot in e.unclear for e in extractions)
            or (hits and all(h.low_confidence for h in hits))
        )
        if doubtful and slot not in flagged:
            findings.append(Finding(kind="hidden_warning", stage="packet", detail=slot))
        rows.append(
            Row(
                slot=slot,
                severity=SEVERITY[slot],
                cells=row,
                extraction=by_text,
                introduced_at=list(dict.fromkeys(introduced)),
            )
        )

    normal = {s: " ".join(t.split()) for s, t in texts.items()}
    for slot, field in packet.fields.items():
        for ev in field.evidence:
            if " ".join(ev.quote.split()) not in normal[ev.source]:
                findings.append(
                    Finding(kind="unsupported", stage="packet", detail=f"{slot} from {ev.source}")
                )
        if slot not in case.facts or not field.evidence:
            findings.append(Finding(kind="unsupported", stage="packet", detail=slot))

    # Every line must say what its field says, and every field must appear once.
    unwritten = set(packet.fields)
    for line in packet.draft:
        field = packet.fields.get(line.slot)
        same = field and canonical(line.slot, line.text) == canonical(line.slot, field.value)
        if not same or line.slot not in unwritten:
            findings.append(Finding(kind="draft", stage="packet", detail=line.slot))
        unwritten.discard(line.slot)
    findings += [Finding(kind="draft", stage="packet", detail=slot) for slot in sorted(unwritten)]

    if packet.policy_id != case.expected.policy:
        if packet.status != "needs_review":
            findings.append(Finding(kind="policy", stage="packet", detail=str(packet.policy_id)))
    else:
        policy = next(p for p in policies if p.id == packet.policy_id)
        should_be = _expected_status(packet, policy)
        if packet.status != should_be:
            findings.append(
                Finding(kind="status", stage="packet", detail=f"{packet.status}, not {should_be}")
            )
    return Evaluation(
        case_id=case.id,
        rows=rows,
        findings=findings,
        status_expected=case.expected.status,
        status_observed=packet.status,
    )
