"""Workers: take a job, draft the document, apply the safety rules, save the result."""

import copy
import os
import threading
import time
import uuid

import yaml

from flutebench.ai_runs import saved_concerns, with_model
from flutebench.cases import CASES, load_cases
from flutebench.runner import RUN, load, output_path
from fluteeval.facts import SEVERITY
from fluteeval.safety import RULES, decide
from fluteeval.safety import VERSION as RULES_VERSION
from flutepipe.extract import Extraction, Found, read_value
from flutepipe.extract_llm import YES_NO
from flutepipe.packet import WORKFLOWS, Evidence, Field, Packet, build_packet
from flutepipe.policy import load_policies
from flutepipe.reviewer import LABEL, combine
from flutepipe.workflow import assemble, extract
from flutescribe.normalize import normalize
from flutescribe.schema import Transcript

from .store import Store

# The first model with a saved output is used, so a missing one does not stop the work.
SPEECH_CHOICES = ("whisper-small.en", "parakeet-tdt-0.6b-v2", "whisper-base.en")
SCAN_CHOICES = ("tesseract-5", "rapidocr-ppocr")
_cases = {c.id: c for c in load_cases()}
_policies = load_policies()
FHIR: dict[str, str] = yaml.safe_load((CASES / "fhir-map.yaml").read_text(encoding="utf-8"))


class NoTranscript(Exception):
    pass


def cases() -> dict:
    return _cases


def _first(case_id: str, choices: tuple[str, ...]) -> tuple[Transcript, dict | None]:
    blocked = set(filter(None, os.environ.get("FLUTE_BLOCK", "").split(",")))
    for name in choices:
        if name not in blocked and output_path(RUN, name, "clean", case_id).exists():
            switch = None if name == choices[0] else {"wanted": choices[0], "used": name}
            return load(RUN, name, "clean", case_id), switch
    raise NoTranscript


def draft(case_id: str) -> dict:
    """The whole workflow for one case. It never reads the fact sheet's answers."""
    case = _cases[case_id]
    speech, switch = _first(case_id, SPEECH_CHOICES)
    sources, switches = {"speech": speech}, [switch]
    if case.document:
        sources["document"], switch = _first(case_id, SCAN_CHOICES)
        switches.append(switch)
    extractions = [
        with_model(RUN, e, sources[e.source], case.workflow)
        for e in extract(speech, sources.get("document"), case.workflow)
    ]
    packet = assemble(case.id, case.workflow, case.payer, case.request_date, extractions, _policies)
    concerns = saved_concerns(RUN, packet, {k: t.text for k, t in sources.items()})
    return describe(packet) | {
        "title": case.title,
        "workflow": WORKFLOWS[case.workflow]["title"],
        "output": WORKFLOWS[case.workflow]["output"],
        "models": {k: t.model for k, t in sources.items()},
        "switches": [s for s in switches if s],
        "text": {k: t.text for k, t in sources.items()},
        "ai_review": None if concerns is None else {"label": LABEL, "concerns": concerns},
        "settled": {},
        "first_evidence": {
            s: [e.model_dump() for e in f.evidence] for s, f in packet.fields.items()
        },
        "closed": None,
    }


def describe(packet: Packet) -> dict:
    decision = decide(packet)
    return {
        "packet": packet.model_dump(),
        "severity": {slot: SEVERITY[slot] for slot in SEVERITY},
        "action": decision.action,
        "rules_version": RULES_VERSION,
        "hits": [h.model_dump() | {"name": RULES[h.rule]["name"], "action": RULES[h.rule]["action"]}
                 for h in decision.hits],
    }  # fmt: skip


class NotAllowed(Exception):
    """The reviewer asked for something the rules do not permit. The text is shown to them."""


def open_slots(result: dict) -> list[str]:
    """Facts that still need a person: named by a safety rule or questioned by the AI reviewer."""
    packet = result["packet"]
    slots = {h["about"] for h in result["hits"] if h["about"] in SEVERITY}
    if result["ai_review"]:
        slots |= set(result["ai_review"]["concerns"])
    order = [s for part in WORKFLOWS[packet["workflow"]]["sections"].values() for s in part]
    return [s for s in order if s in slots and s not in result["settled"]]


def settle(result: dict, slot: str, value: str | None, why: str, who: str) -> dict:
    """A person confirms a fact (no value) or corrects it. Rules are applied again afterwards."""
    result = copy.deepcopy(result)
    if result["closed"]:
        raise NotAllowed("This document is already closed.")
    packet = Packet.model_validate(result["packet"])
    if slot not in {s for part in WORKFLOWS[packet.workflow]["sections"].values() for s in part}:
        raise NotAllowed("This document has no such fact.")
    field = packet.fields.get(slot)
    if value is None:
        if field is None:
            raise NotAllowed("There is no value to confirm. Enter one instead.")
        if any(h["about"] == slot and h["action"] == "block" for h in result["hits"]):
            raise NotAllowed("A safety rule blocks this value. It can be corrected, not confirmed.")
        value = field.value
    else:
        known = ("present", "absent") if slot in YES_NO else None
        words = " ".join(normalize(value))
        value = (words if words in known else None) if known else read_value(slot, words)
        if value is None:
            raise NotAllowed("That does not read as a value for this fact.")
    if not why.strip():
        raise NotAllowed("Say what you checked.")
    evidence = Evidence(source="reviewer", value=value, surface=value, quote=why.strip())
    settled = result["settled"] | {slot: {"value": value, "why": why.strip(), "who": who}}
    fields = packet.fields | {slot: Field(value=value, evidence=[evidence])}
    fresh = rebuild(packet, fields, set(settled))
    return result | describe(fresh) | {"settled": settled}


def rebuild(packet: Packet, fields: dict[str, Field], settled: set[str]) -> Packet:
    """Write the document again from the settled facts and check the rulebook again."""
    source = Extraction(source="reviewer")
    for slot, f in fields.items():
        source.facts[slot] = Found(value=f.value, surface=f.value, quote=f.evidence[0].quote)
    policy = next((p for p in _policies if p.id == packet.policy_id), None)
    if policy is None and "service" in fields:
        case = _cases[packet.case_id]
        source_only = assemble(
            case.id, case.workflow, case.payer, case.request_date, [source], _policies
        )
        policy = next((p for p in _policies if p.id == source_only.policy_id), None)
    fresh = build_packet(packet.case_id, packet.workflow, [source], policy)
    kept = [r for r in packet.reasons if r.slot and r.slot not in settled]
    fresh.fields = {s: fields[s] for s in fresh.fields}
    fresh.reasons = kept + [r for r in fresh.reasons if r.slot is None]
    if fresh.reasons:
        fresh.status = "needs_review"
    return fresh


def provenance(result: dict) -> list[dict]:
    """One row for each fact and source: where it came from, what was done with it, and by whom.

    After a correction the first draft's evidence stays beside it, so nothing is hidden.
    """
    packet, rows = result["packet"], []
    for slot, field in packet["fields"].items():
        decided = result["settled"].get(slot)
        evidence = result["first_evidence"].get(slot, [])
        if decided:
            evidence = evidence + field["evidence"]
        ai = result["ai_review"]
        for e in evidence:
            rows.append({
                "fact_id": f"{packet['case_id']}/{slot}",
                "source_id": f"{packet['case_id']}/{e['source']}",
                "place": e["place"],
                "quote": e["quote"],
                "raw_value": e["surface"],
                "normalized_value": e["value"],
                "final_value": field["value"],
                "model": result["models"].get(e["source"], "person"),
                "rules_version": result["rules_version"],
                "rule_results": [h["rule"] for h in result["hits"] if h["about"] == slot],
                "ai_reviewer_questioned": slot in ai["concerns"] if ai else None,
                "reviewer_decision": decided,
                "fhir_name": FHIR[slot],
            })  # fmt: skip
    return rows


def close(result: dict, outcome: str, who: str) -> dict:
    """Finish the review. "accepted" is refused while anything is open or blocked."""
    if result["closed"]:
        raise NotAllowed("This document is already closed.")
    if outcome == "accepted":
        if waiting := open_slots(result):
            raise NotAllowed(f"{len(waiting)} facts still need your decision.")
        if any(h["action"] == "block" for h in result["hits"]):
            raise NotAllowed("A safety rule still blocks this document.")
    return result | {"closed": {"outcome": outcome, "who": who, "at": time.time()}}


def final_action(result: dict) -> str:
    concerns = (result["ai_review"] or {}).get("concerns", [])
    return combine(result["action"], [c for c in concerns if c not in result["settled"]])


class Workers:
    """Threads in this process. More processes can share the same store."""

    def __init__(self, store: Store, count: int = 2, delay: float = 0.0):
        self.store, self.delay, self._stop = store, delay, threading.Event()
        self.threads = [threading.Thread(target=self._run, daemon=True) for _ in range(count)]

    def start(self) -> None:
        for t in self.threads:
            t.start()

    def stop(self) -> None:
        self._stop.set()
        for t in self.threads:
            t.join(timeout=10)

    def _run(self) -> None:
        name = uuid.uuid4().hex[:8]
        while not self._stop.is_set():
            if os.environ.get("FLUTE_STOP") == "1" or not run_one(self.store, name, self.delay):
                self._stop.wait(0.2)


def run_one(store: Store, worker: str, delay: float = 0.0) -> bool:
    job = store.take(worker)
    if job is None:
        return False
    try:
        time.sleep(delay)  # used by the load test to stand in for a model call
        store.finish(job["id"], worker, draft(job["case_id"]))
    except Exception as e:
        store.fail(job["id"], worker, type(e).__name__)
    return True
