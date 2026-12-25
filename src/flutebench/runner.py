"""Run the adapters and save their raw outputs. Scoring reads only these saved files."""

import json
import time
from pathlib import Path

import yaml

from flutepipe.trace import Stopped, Tracer, sha256
from flutescribe.schema import Transcript

from . import media
from .cases import CASES, ROOT, load_cases

RUN = ROOT / "runs" / "baseline"


def output_path(run: Path, adapter: str, condition: str, case_id: str) -> Path:
    return run / "outputs" / adapter / condition / f"{case_id}.json"


def save(run: Path, adapter: str, t: Transcript) -> None:
    path = output_path(run, adapter, t.condition, t.case_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(t.model_dump(exclude_none=True), ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def load(run: Path, adapter: str, condition: str, case_id: str) -> Transcript:
    return Transcript.model_validate_json(
        output_path(run, adapter, condition, case_id).read_text(encoding="utf-8")
    )


def _attempt(tracer: Tracer, call, tries: int = 3, **fields):
    for attempt in range(1, tries + 1):
        try:
            with tracer.step(attempts=attempt, **fields) as record:
                result = call()
                record["output_sha256"] = sha256(repr(result).encode())
                return result
        except Stopped:
            raise
        except Exception as e:
            print(f"  {fields['adapter']} {fields['case_id']} failed: {type(e).__name__}")
            if attempt < tries:
                time.sleep(attempt)
    return None  # recorded as a failure, and the run goes on


def run_speech(name: str, conditions, run: Path = RUN, budget_usd: float = 0.0) -> None:
    from flutescribe.speech import SPEECH

    adapter = SPEECH[name](media.MODELS)
    cases = load_cases()
    prices = yaml.safe_load((CASES / "prices.yaml").read_text(encoding="utf-8"))[
        "usd_per_audio_minute"
    ]
    tracer = Tracer(run / "traces" / f"{name}.jsonl", budget_usd)
    for condition in conditions:
        for case in cases:
            samples = media.degrade_audio(case, condition, cases)
            digest, seconds = sha256(samples.tobytes()), len(samples) / media.RATE
            words = _attempt(
                tracer,
                lambda s=samples: adapter.transcribe(s),
                trace_id=tracer.new_id(), case_id=case.id, stage="speech", adapter=name,
                condition=condition, audio_seconds=round(seconds, 2), input_sha256=digest,
                cost_usd=round(prices[name] * seconds / 60, 6),
            )  # fmt: skip
            if words is not None:
                save(run, name, Transcript(
                    case_id=case.id, source="speech", provider=adapter.provider,
                    model=adapter.model, condition=condition, input_sha256=digest, words=words,
                ))  # fmt: skip


def run_documents(name: str, conditions, run: Path = RUN) -> None:
    from flutescribe.documents import DOCUMENTS

    adapter = DOCUMENTS[name]()
    tracer = Tracer(run / "traces" / f"{name}.jsonl")
    for condition in conditions:
        for case in load_cases():
            page = media.degrade_scan(case, condition)
            digest = sha256(page.tobytes())
            result = _attempt(
                tracer, lambda p=page: adapter.read(p),
                trace_id=tracer.new_id(), case_id=case.id, stage="document", adapter=name,
                condition=condition, input_sha256=digest,
            )  # fmt: skip
            if result is not None:
                save(run, name, Transcript(
                    case_id=case.id, source="document", provider=adapter.provider,
                    model=adapter.model, condition=condition, input_sha256=digest,
                    words=result[0], lines=result[1],
                ))  # fmt: skip
