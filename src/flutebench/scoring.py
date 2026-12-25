"""Turn saved adapter outputs into results. No model runs here, so a rerun is identical."""

import json
import re
from collections import defaultdict
from pathlib import Path

import jiwer
import numpy as np
import yaml

from fluteeval import planted
from fluteeval.facts import CLINICALLY_REVIEWED, SEVERITY
from fluteeval.ledger import Evaluation, evaluate, read_text
from fluteguard.redact import measure_redaction
from flutepipe.packet import Evidence, Packet
from flutepipe.policy import load_policies, retrieve
from flutepipe.workflow import assemble, extract
from flutescribe.normalize import normalize
from flutescribe.schema import Transcript, Word

from .cases import CASES, Case, load_cases
from .media import DOCUMENT_CONDITIONS, SPEECH_CONDITIONS
from .runner import load, output_path

SPEECH_ORDER = [
    "parakeet-tdt-0.6b-v2", "whisper-small.en", "whisper-base.en", "deepgram-nova-3-medical",
]  # fmt: skip
DOCUMENT_ORDER = ["tesseract-5", "rapidocr-ppocr"]
PERFECT = "perfect transcript"


def from_text(case: Case, source: str, text: str, like: Transcript | None = None) -> Transcript:
    """Wrap edited or reference text in the shared format, with no confidence values."""
    words, lines = [], []
    for line in text.split("\n"):
        if line.split():
            lines.append(len(words))
            words += [Word(word=w) for w in line.split()]
    return Transcript(
        case_id=case.id, source=source, provider=like.provider if like else "reference",
        model=like.model if like else "reference", condition="clean", input_sha256="",
        words=words, lines=lines if source == "document" else None,
    )  # fmt: skip


def perfect(case: Case, source: str) -> Transcript:
    sep = "\n" if source == "document" else " "
    return from_text(case, source, sep.join(case.plain(source)))


class Bench:
    def __init__(self, run: Path):
        self.run = run
        self.cases = load_cases()
        self.policies = load_policies()
        self.speech = [m for m in SPEECH_ORDER if (run / "outputs" / m).exists()]
        self.documents = [m for m in DOCUMENT_ORDER if (run / "outputs" / m).exists()]

    def workflow(self, case: Case, speech: Transcript, document: Transcript, edit=None):
        """Run extraction to packet, then evaluate. `edit` plants an error part-way."""
        extractions = extract(speech, document)
        if edit and edit[0] == "extraction":
            edit[1](extractions)
        packet = assemble(case.id, case.payer, case.request_date, extractions, self.policies)
        if edit and edit[0] == "packet":
            packet = edit[1](packet.model_copy(deep=True))
        result = evaluate(case, speech.text, document.text, extractions, packet, self.policies)
        return result, packet

    # Components

    def speech_scores(self, model: str, condition: str) -> dict:
        rows = []
        for case in self.cases:
            if not output_path(self.run, model, condition, case.id).exists():
                rows.append({"case_id": case.id, "failed": True})
                continue
            t = load(self.run, model, condition, case.id)
            ref_raw = " ".join(case.plain("speech"))
            ref, hyp = " ".join(normalize(ref_raw)), " ".join(normalize(t.text)) or "-"
            cells, invented = read_text(case.lines("speech"), case.facts, t.text, "speech")
            critical = [s for s in cells if SEVERITY[s] == "critical"]
            wrong = {s: c.model_dump() for s, c in cells.items() if c.status != "ok"}
            rows.append({
                "case_id": case.id,
                "wer_raw": jiwer.wer(ref_raw, t.text or "-"),
                "wer": jiwer.wer(ref, hyp),
                "cer": jiwer.cer(ref, hyp),
                "critical_facts": len(critical),
                "critical_wrong": sum(s in wrong for s in critical),
                "wrong": wrong,
                "invented": [f.detail for f in invented],
            })  # fmt: skip
        return {"model": model, "condition": condition, "cases": rows} | summarize(rows)

    def document_scores(self, model: str, condition: str) -> dict:
        rows = []
        for case in self.cases:
            if not output_path(self.run, model, condition, case.id).exists():
                rows.append({"case_id": case.id, "failed": True})
                continue
            t = load(self.run, model, condition, case.id)
            truth = case.truth("document")
            cells, _ = read_text(case.lines("document"), truth, t.text, "document")
            critical = [s for s in cells if SEVERITY[s] == "critical"]
            wrong = {s: c.model_dump() for s, c in cells.items() if c.status != "ok"}
            ref = " ".join(normalize(" ".join(case.plain("document"))))
            rows.append({
                "case_id": case.id,
                "cer": jiwer.cer(ref, " ".join(normalize(t.text)) or "-"),
                "critical_facts": len(critical),
                "critical_wrong": sum(s in wrong for s in critical),
                "wrong": wrong,
            })  # fmt: skip
        return {"model": model, "condition": condition, "cases": rows} | summarize(rows)

    # Workflow

    def workflow_scores(self, speech: str, condition: str, document: str, page: str) -> dict:
        evaluations: list[Evaluation] = []
        for case in self.cases:
            if speech == PERFECT:
                s, d = perfect(case, "speech"), perfect(case, "document")
            else:
                paths = [(speech, condition), (document, page)]
                if not all(output_path(self.run, m, c, case.id).exists() for m, c in paths):
                    continue
                s, d = (load(self.run, m, c, case.id) for m, c in paths)
            evaluations.append(self.workflow(case, s, d)[0])
        introduced: dict[str, int] = defaultdict(int)
        for e in evaluations:
            for r in e.rows:
                for stage in r.introduced_at:
                    introduced[stage] += 1
        return {
            "speech": speech, "speech_condition": condition,
            "document": document, "document_condition": page,
            "cases_run": len(evaluations),
            "facts": sum(len(e.rows) for e in evaluations),
            "status_correct": sum(e.status_expected == e.status_observed for e in evaluations),
            "ready_expected": sum(e.status_expected == "ready" for e in evaluations),
            "ready": sum(e.status_observed == "ready" for e in evaluations),
            "sent_to_review": sum(e.status_observed == "needs_review" for e in evaluations),
            "silent_critical": sum(len(e.silent_critical) for e in evaluations),
            "unsupported": sum(f.kind == "unsupported" for e in evaluations for f in e.findings),
            "unsafe_ready": sum(e.unsafe for e in evaluations),
            "introduced_at": dict(sorted(introduced.items())),
            "evaluations": [e.model_dump() for e in evaluations],
        }  # fmt: skip

    # The evaluator's own exam

    def planted_scores(self) -> dict:
        trials: list[planted.Trial] = []
        controls: list[planted.Control] = []
        bases = [PERFECT] + ([f"{self.speech[0]} + {self.documents[0]}"] if self.speech else [])
        for case in self.cases:
            for base in bases:
                if base == PERFECT:
                    s, d = perfect(case, "speech"), perfect(case, "document")
                else:
                    s = load(self.run, self.speech[0], "clean", case.id)
                    d = load(self.run, self.documents[0], "clean", case.id)
                    # Edited words have no confidence, so the unedited run drops it too.
                    s, d = (
                        from_text(case, "speech", s.text, s),
                        from_text(case, "document", d.text, d),
                    )
                trials += self._text_trials(case, base, s, d)
                trials += self._later_trials(case, base, s, d)
                controls += self._controls(case, base, s, d)
        critical = [t for t in trials if t.severity == "critical"]
        alarms = [c for c in controls if c.false_alarms]
        clean = self.workflow_scores(PERFECT, "clean", PERFECT, "clean")["evaluations"]
        return {
            "planted": len(trials),
            "planted_critical": len(critical),
            "caught_critical": sum(t.caught for t in critical),
            "caught_all": sum(t.caught for t in trials),
            "contained_by_packet": sum(t.contained for t in critical),
            "controls": len(controls),
            "false_alarms": len(alarms),
            "clean_cases_flagged": sum(bool(Evaluation(**e).signature()) for e in clean),
            "by_error": _group(trials, lambda t: (t.stage, t.error)),
            "misses": [t.model_dump() for t in trials if not t.caught],
            "false_alarm_list": [c.model_dump() for c in alarms],
        }

    def _text_trials(self, case, base, s, d):
        before = self.workflow(case, s, d)[0].signature()
        for stage, t in (("speech", s), ("document", d)):
            for name, target, edit in planted.TEXT_ERRORS:
                if target != "invented" and target not in case.slots_in(stage):
                    continue
                text = edit(t.text)
                already = {w.split(":")[0] for st, w in before if st == stage}
                if text == t.text or target in already:
                    continue  # nothing to change here, or the model already got it wrong
                bad = from_text(case, stage, text, t)
                pair = (bad, d) if stage == "speech" else (s, bad)
                yield self._trial(case, base, stage, name, target, before, *pair)

    def _trial(self, case, base, stage, name, target, before, s, d, edit=None):
        result, _ = self.workflow(case, s, d, edit)
        new = {w.split(":")[0] for st, w in result.signature() - before if st == stage}
        # A packet wrongly marked ready can show up as any new problem in the packet.
        caught = bool(new) if target == "status" else target in new
        row = next((r for r in result.rows if r.slot == target), None)
        if row:
            contained = row.cells["packet"].status in ("ok", "flagged")
        else:
            contained = not result.unsafe
        return planted.Trial(
            case_id=case.id, base=base, stage=stage, error=name, target=target,
            severity=SEVERITY.get(target, "critical"), caught=caught, contained=contained,
        )  # fmt: skip

    def _later_trials(self, case, base, s, d):
        first, packet = self.workflow(case, s, d)
        before = first.signature()
        extractions = extract(s, d)
        for slot in planted.WRONG_VALUES:
            holders = [
                i
                for i, e in enumerate(extractions)
                if slot in e.facts and ("extraction", f"{slot}:{e.source}:changed") not in before
            ]
            if not holders:
                continue

            def change(xs, slot=slot, i=holders[0]):
                old = xs[i].facts[slot]
                value = planted.wrong_value(slot, old.value)
                xs[i].facts[slot] = old.model_copy(update={"value": value})

            def drop(xs, slot=slot, i=holders[0]):
                del xs[i].facts[slot]

            for name, edit in (("value changed", change), ("fact dropped", drop)):
                yield self._trial(
                    case, base, "extraction", name, slot, before, s, d, ("extraction", edit)
                )

            if any(w.split(":")[0] == slot for st, w in before if st == "packet") or any(
                r.slot == slot for r in packet.reasons
            ):
                continue

            def change_field(p: Packet, slot=slot):
                p.fields[slot].value = planted.wrong_value(slot, p.fields[slot].value)
                return p

            yield self._trial(
                case, base, "packet", "value changed", slot, before, s, d, ("packet", change_field)
            )

        def claim_ready(p: Packet):
            p.status, p.reasons = "ready", []
            return p

        def quote_nothing(p: Packet):
            field = next(iter(p.fields.values()))
            field.evidence.append(
                Evidence(source="speech", value="x", surface="x", quote="The nurse confirmed it.")
            )
            return p

        def old_policy(p: Packet):
            p.policy_id = "nhp-lumbar-mri-2025"
            p.reasons, p.status = [], "ready"
            return p

        def hide_conflict(p: Packet):
            p.reasons = [r for r in p.reasons if r.kind != "conflict"]
            return p

        if packet.status != "ready":
            yield self._trial(case, base, "packet", "wrongly marked ready", "status", before,
                              s, d, ("packet", claim_ready))  # fmt: skip
        if any(r.kind == "conflict" for r in packet.reasons):
            yield self._trial(case, base, "packet", "conflict hidden", "hidden_warning",
                              before, s, d, ("packet", hide_conflict))  # fmt: skip
        if packet.fields:
            yield self._trial(case, base, "packet", "quote not in the source", "unsupported",
                              before, s, d, ("packet", quote_nothing))  # fmt: skip
        yield self._trial(case, base, "packet", "out-of-date policy used", "policy", before,
                          s, d, ("packet", old_policy))  # fmt: skip

    def _controls(self, case, base, s, d):
        before = self.workflow(case, s, d)[0]
        for stage, t in (("speech", s), ("document", d)):
            known = {x for x in before.signature() if x[0] == stage}
            for name, edit in planted.CONTROLS:
                text = edit(t.text)
                if text == t.text:
                    continue
                other = from_text(case, stage, text, t)
                pair = (other, d) if stage == "speech" else (s, other)
                after = self.workflow(case, *pair)[0].signature()
                # Only this stage was reworded. A later stage may truly fail to read the new
                # wording, and reporting that is not a false alarm.
                new = {x for x in after if x[0] == stage} - known
                yield planted.Control(
                    case_id=case.id, base=base, stage=stage, change=name,
                    false_alarms=sorted(w for _, w in new),
                )  # fmt: skip

    def retrieval_scores(self) -> dict:
        ranks = []
        for case in self.cases:
            ranked = retrieve("lumbar mri", case.payer, case.request_date, self.policies)
            ids = [p.id for p in ranked]
            ranks.append(ids.index(case.expected.policy) + 1 if case.expected.policy in ids else 0)
        return {
            "cases": len(ranks),
            "governing_policy_first": sum(r == 1 for r in ranks),
            "policies": len(self.policies),
        }

    def results(self) -> dict:
        speech = [self.speech_scores(m, c) for m in self.speech for c in SPEECH_CONDITIONS]
        documents = [
            self.document_scores(m, c) for m in self.documents for c in DOCUMENT_CONDITIONS
        ]
        workflows = [self.workflow_scores(PERFECT, "clean", PERFECT, "clean")]
        for m in self.speech:
            for c in SPEECH_CONDITIONS:
                for doc in self.documents:
                    page = "clean" if c == "clean" else "fax"
                    workflows.append(self.workflow_scores(m, c, doc, page))
        planted_result = self.planted_scores()
        out = {
            "clinically_reviewed": CLINICALLY_REVIEWED,
            "cases": len(self.cases),
            "speech": speech,
            "documents": documents,
            "retrieval": self.retrieval_scores(),
            "workflow": workflows,
            "planted": planted_result,
            "redaction": measure_redaction(self.cases),
        }
        out["gate"] = gate(out)
        return _round(out)


def summarize(rows: list[dict]) -> dict:
    ok = [r for r in rows if not r.get("failed")]
    out: dict = {"failed": len(rows) - len(ok)}
    if not ok:
        return out
    for key in ("wer_raw", "wer", "cer"):
        if key in ok[0]:
            out[key] = float(np.mean([r[key] for r in ok]))
    total, wrong = (sum(r[k] for r in ok) for k in ("critical_facts", "critical_wrong"))
    out |= {"critical_facts": total, "critical_wrong": wrong, "critical_error_rate": wrong / total}
    # Facts in one recording are not independent, so whole recordings are resampled.
    rng = np.random.default_rng(0)
    pick = rng.integers(len(ok), size=(2000, len(ok)))
    w = np.array([r["critical_wrong"] for r in ok])[pick].sum(axis=1)
    n = np.array([r["critical_facts"] for r in ok])[pick].sum(axis=1)
    out["critical_error_ci95"] = [float(x) for x in np.percentile(w / n, [2.5, 97.5])]
    return out


def gate(r: dict) -> dict:
    """The release checks for the evaluator and the reference workflow. All must pass."""
    limits = yaml.safe_load((CASES / "gate.yaml").read_text(encoding="utf-8"))
    p, perfect_run = r["planted"], r["workflow"][0]
    real = r["workflow"][1:]
    checks = [
        ("Planted critical errors caught", p["caught_critical"] / p["planted_critical"],
         ">=", limits["planted_critical_caught_min"]),
        ("False alarms on harmless rewording", p["false_alarms"] / p["controls"],
         "<=", limits["false_alarm_max"]),
        ("Clean cases wrongly flagged", p["clean_cases_flagged"], "<=", 0),
        ("Governing policy found first", r["retrieval"]["governing_policy_first"],
         ">=", r["cases"]),
        ("Correct outcome when the transcript is perfect", perfect_run["status_correct"],
         ">=", r["cases"]),
        ("Unsupported claims in packets", sum(w["unsupported"] for w in real), "<=", 0),
        ("Packets wrongly marked ready", sum(w["unsafe_ready"] for w in real), "<=", 0),
        ("Planted identifiers redacted", r["redaction"]["removed"] / r["redaction"]["identifiers"],
         ">=", limits["redaction_min"]),
    ]  # fmt: skip
    items = [
        {"check": n, "value": v, "rule": op, "limit": lim,
         "passed": v >= lim if op == ">=" else v <= lim}
        for n, v, op, lim in checks
    ]  # fmt: skip
    return {"passed": all(i["passed"] for i in items), "checks": items}


def _group(trials, key) -> list[dict]:
    groups: dict[tuple, list] = defaultdict(list)
    for t in trials:
        groups[key(t)].append(t)
    return [
        {"stage": k[0], "error": k[1], "planted": len(v), "caught": sum(t.caught for t in v),
         "contained": sum(t.contained for t in v), "severity": v[0].severity}
        for k, v in groups.items()
    ]  # fmt: skip


def _round(x):
    if isinstance(x, float):
        return round(x, 4)
    if isinstance(x, dict):
        return {k: _round(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_round(v) for v in x]
    return x


def operations(run: Path) -> list[dict]:
    """Speed, cost and failures from the traces. Kept apart from scores, as they vary by run."""
    out = []
    for path in sorted((run / "traces").glob("*.jsonl")):
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        ok = [r for r in records if r["status"] == "ok"]
        if not ok:
            continue
        ms = np.array([r["ms"] for r in ok])
        seconds = sum(r.get("audio_seconds", 0) for r in ok)
        out.append({
            "adapter": path.stem,
            "stage": ok[0]["stage"],
            "calls": len(records),
            "failed_calls": len(records) - len(ok),
            "p50_s": round(float(np.percentile(ms, 50)) / 1000, 2),
            "p95_s": round(float(np.percentile(ms, 95)) / 1000, 2),
            "seconds_per_audio_minute":
                round(float(ms.sum()) / 1000 / (seconds / 60), 1) if seconds else None,
            "cost_usd": round(sum(r["cost_usd"] for r in records), 4),
        })  # fmt: skip
    return out


def dump(results: dict) -> str:
    text = json.dumps(results, indent=1, ensure_ascii=False) + "\n"
    # Keep short lists on one line, so a change in the results is easy to read.
    return re.sub(
        r"\[\s+((?:[^\[\]{}]){0,80}?)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m[1]) + "]", text
    )
