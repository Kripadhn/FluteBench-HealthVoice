"""Build the results page from the saved outputs. Static files only."""

import json
import shutil
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from fluteeval import planted
from fluteeval.safety import RULES, decide
from flutepipe.packet import WORKFLOWS
from flutescribe.schema import low_confidence_report

from .cases import ROOT
from .runner import load, output_path
from .scoring import PERFECT, Bench, from_text, operations, perfect

LABELS = {
    "patient_name": "Name", "date_of_birth": "Birth date", "member_id": "Member ID",
    "service": "Service", "symptom_side": "Side", "symptom_duration": "Symptom duration",
    "drug": "Drug", "dose": "Dose", "route": "Route", "frequency": "Frequency",
    "drug_duration": "Drug duration", "therapy": "Therapy", "therapy_duration": "Therapy duration",
    "allergy": "Allergy", "bladder_symptoms": "Loss of bladder control", "prior_mri": "Earlier MRI",
    "straight_leg_raise": "Leg raise test", "stop_drug": "Medicine to stop",
    "follow_up_with": "Follow-up with", "follow_up_in": "Follow-up in",
    "warning_sign": "Warning sign", "warning_action": "What to do", "symptom": "Symptom",
    "fever": "Fever", "breathlessness": "Short of breath", "smoking": "Smoking",
    "temperature": "Temperature", "blood_pressure": "Blood pressure", "diagnosis": "Diagnosis",
}  # fmt: skip
STATUS = {"ready": "Ready", "needs_review": "Needs review", "not_ready": "Not ready"}
REASONS = {
    "conflict": "speech and scan disagree", "unclear": "stated twice with different values",
    "missing": "could not be read", "low_confidence": "the speech model was unsure",
    "red_flag": "Red flag: a clinician must look at this first", "no_policy": "No policy found",
    "allergy_conflict": "The medicine conflicts with a stated allergy",
}  # fmt: skip
CONDITIONS = {"clean": "Clean", "noisy": "Background voices", "phone": "Phone line",
              "quiet": "Low volume", "fax": "Fax quality"}  # fmt: skip


def demo(bench: Bench) -> dict:
    """The worked example: one misheard dose, planted in a perfect transcript of case 2."""
    case = next(c for c in bench.cases if c.id == "pa-002")
    speech, document = perfect(case, "speech"), perfect(case, "document")
    edit = next(e for name, _, e in planted.TEXT_ERRORS if name == "dose misheard")
    bad = from_text(case, "speech", edit(speech.text), speech)
    result, packet = bench.workflow(case, bad, document)
    row = next(r for r in result.rows if r.slot == "dose")
    return {"case": case.id, "row": row, "status": packet.status, "unsafe": result.unsafe}


def case_views(bench: Bench) -> list[dict]:
    views = []
    for case in bench.cases:
        runs = []
        for model in bench.speech:
            if not output_path(bench.run, model, "clean", case.id).exists():
                continue
            speech = load(bench.run, model, "clean", case.id)
            document = perfect(case, "document")
            if case.document:
                document = load(bench.run, bench.documents[0], "clean", case.id)
            with_model = bench.has_answer(speech)
            result, packet = bench.workflow(case, speech, document, model=with_model)
            anchor = f"{case.id}-{model.replace('.', '-')}"
            runs.append({
                "model": model, "anchor": anchor, "result": result, "packet": packet,
                "decision": decide(packet, result), "with_model": with_model,
                "words": speech.tokens,
                "flags": low_confidence_report(speech, f"index.html#{anchor}"),
            })  # fmt: skip
        views.append({"case": case, "runs": runs, "document": document.text if runs else ""})
    return views


def _read(name: str) -> dict | None:
    path = ROOT / "reports" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def build(run: Path, results: dict, out: Path) -> Path:
    bench = Bench(run)
    out.mkdir(parents=True, exist_ok=True)
    for case in bench.cases:
        shutil.copy(case.audio, out / f"{case.id}.ogg")
        if case.document:
            shutil.copy(case.scan, out / f"{case.id}.png")
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["pct"] = lambda v, d=0: f"{100 * v:.{d}f}%"
    page = env.get_template("index.html").render(
        r=results, ops={o["adapter"]: o for o in operations(run)}, demo=demo(bench),
        cases=case_views(bench), label=LABELS, status=STATUS, reason=REASONS, cond=CONDITIONS,
        rules=RULES, workflows=WORKFLOWS, locked=_read("locked"), service=_read("service"),
        privacy=_read("privacy"),
        perfect=PERFECT, document_model=bench.documents[0],
    )  # fmt: skip
    path = out / "index.html"
    path.write_text(page, encoding="utf-8", newline="\n")
    return path


def write_flagged_words(run: Path, out: Path = ROOT / "reports" / "flagged-words") -> int:
    """One JSON file per model with the count, total and link for each uncertain word."""
    bench = Bench(run)
    out.mkdir(parents=True, exist_ok=True)
    written = 0
    for model in bench.speech:
        items = [
            low_confidence_report(
                load(run, model, "clean", c.id), f"index.html#{c.id}-{model.replace('.', '-')}"
            )
            for c in bench.cases
            if output_path(run, model, "clean", c.id).exists()
        ]
        (out / f"{model}.json").write_text(
            json.dumps(items, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
        written += 1
    return written
