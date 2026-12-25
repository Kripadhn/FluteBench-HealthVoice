"""The fixed order of steps for workflow A: extract, find the policy, build the packet."""

from flutescribe.schema import Transcript

from .extract import Extraction, extract_document, extract_speech
from .packet import Packet, build_packet
from .policy import Policy, retrieve


def extract(speech: Transcript, document: Transcript) -> list[Extraction]:
    return [extract_speech(speech), extract_document(document)]


def assemble(
    case_id: str, payer: str, date: str, extractions: list[Extraction], policies: list[Policy]
) -> Packet:
    services = [e.facts["service"].value for e in extractions if "service" in e.facts]
    ranked = retrieve(services[0], payer, date, policies) if services else []
    return build_packet(case_id, extractions, ranked[0] if ranked else None)
