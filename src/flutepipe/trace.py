"""One record per step. A trace holds ids, hashes, sizes and timings, never content."""

import hashlib
import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


class Stopped(RuntimeError):
    """The kill switch is on, or the budget is spent."""


ALLOWED = {
    "trace_id", "case_id", "stage", "adapter", "condition", "started_at", "ms",
    "audio_seconds", "input_sha256", "output_sha256", "cost_usd", "attempts", "status", "error",
}  # fmt: skip


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Tracer:
    def __init__(self, path: Path, budget_usd: float = 0.0):
        self.path = path
        self.budget_usd = budget_usd
        self.spent_usd = 0.0
        path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def check(self, next_cost_usd: float = 0.0) -> None:
        if os.environ.get("FLUTE_STOP") == "1":
            raise Stopped("FLUTE_STOP=1 is set")
        if self.spent_usd + next_cost_usd > self.budget_usd:
            raise Stopped(f"budget of ${self.budget_usd:.2f} would be exceeded")

    @contextmanager
    def step(self, **fields):
        """Record a step whether it works or fails. The error type is kept, not its text,
        because an error message can quote its input."""
        record = {"started_at": time.time(), "status": "ok", "cost_usd": 0.0} | fields
        self.check(record["cost_usd"])
        start = time.perf_counter()
        try:
            yield record
        except Exception as e:
            record["status"], record["error"] = "failed", type(e).__name__
            raise
        finally:
            record["ms"] = round((time.perf_counter() - start) * 1000, 1)
            self.spent_usd += record["cost_usd"]
            unknown = set(record) - ALLOWED
            if unknown:
                raise ValueError(f"fields not allowed in a trace: {sorted(unknown)}")
            with self.path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(record, sort_keys=True) + "\n")
