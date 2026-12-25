"""The fixed order of steps for every workflow: extract, find the rulebook, build the document."""

from flutescribe.schema import Transcript

from .extract import Extraction, extract_document, extract_speech
from .packet import Packet, build_packet, required
from .policy import Policy, retrieve


def extract(
    speech: Transcript, document: Transcript | None, workflow: str = "prior_auth"
) -> list[Extraction]:
    found = [extract_speech(speech)]
    if document is not None:
        found.append(extract_document(document))
    wanted = set(required(workflow))
    for e in found:
        e.facts = {slot: f for slot, f in e.facts.items() if slot in wanted}
        e.unclear = [slot for slot in e.unclear if slot in wanted]
    return found


def assemble(
    case_id: str,
    workflow: str,
    payer: str,
    date: str,
    extractions: list[Extraction],
    policies: list[Policy],
) -> Packet:
    query = workflow
    if workflow == "prior_auth":
        query = next((e.facts["service"].value for e in extractions if "service" in e.facts), "")
    ranked = retrieve(query, payer, date, policies, workflow) if query else []
    return build_packet(case_id, workflow, extractions, ranked[0] if ranked else None)
