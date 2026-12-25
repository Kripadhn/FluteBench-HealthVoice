"""Speed, load and recovery on this computer. Results go to reports/service.json.

The numbers describe one machine and a short test. They show that the design works, not how a
hosted service would behave.
"""

import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import numpy as np

from flutebench.cases import load_cases

from .store import Store

TOKEN = "load-test-token-for-this-run-only"
SERVE = """
import sys, uvicorn
from pathlib import Path
from fluteapp.api import create
from fluteapp.store import Store
app = create(Store(Path(sys.argv[1])), 0, {sys.argv[3]: ("tester", "reviewer")})
uvicorn.run(app, port=int(sys.argv[2]), log_level="error")
"""
WORK = """
import sys
from pathlib import Path
from fluteapp.store import Store
from fluteapp.work import run_one
print("ready", flush=True)
sys.stdin.readline()
store = Store(Path(sys.argv[1]), hold_seconds=float(sys.argv[3]))
while store.counts().get("waiting") or store.counts().get("working"):
    run_one(store, sys.argv[2], float(sys.argv[4]))
"""


def _python(code: str, *args) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", code, *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )


def _p(values: list[float], q: float) -> float:
    return round(float(np.percentile(values, q)), 3)


def _fill(store: Store, count: int) -> list[str]:
    ids = [c.id for c in load_cases()]
    return [store.add(ids[n % len(ids)], f"load-{n:05}") for n in range(count)]


def throughput(folder: Path, workers: int, jobs: int = 40, wait: float = 0.25) -> float:
    """Jobs per second. `wait` stands in for a model call, which is where real time goes."""
    path = folder / f"w{workers}.sqlite3"
    store = Store(path)
    _fill(store, jobs)
    crew = [_python(WORK, path, f"w{n}", 30, wait) for n in range(workers)]
    for p in crew:
        p.stdout.readline()
    start = time.perf_counter()
    for p in crew:
        p.stdin.write(b"go\n")
        p.stdin.flush()
    for p in crew:
        p.wait(timeout=120)
    took = time.perf_counter() - start
    assert store.counts() == {"done": jobs}
    return jobs / took


def killed_worker(folder: Path, jobs: int = 20) -> dict:
    """Kill a worker process in the middle of a job, and let another one finish."""
    path = folder / "kill.sqlite3"
    store = Store(path)
    ids = _fill(store, jobs)
    first = _python(WORK, path, "first", 1, 0.3)
    first.stdout.readline()
    first.stdin.write(b"go\n")
    first.stdin.flush()
    while store.counts().get("done", 0) < 3 or not store.counts().get("working"):
        time.sleep(0.02)
    first.send_signal(signal.SIGKILL)
    first.wait()
    held = store.counts().get("working", 0)
    second = _python(WORK, path, "second", 1, 0.01)
    second.stdout.readline()
    second.stdin.write(b"go\n")
    second.stdin.flush()
    second.wait(timeout=60)
    drafts = [sum(h["action"] == "drafted" for h in store.history(i)) for i in ids]
    return {
        "jobs": jobs, "held_when_killed": held, "finished": store.counts().get("done", 0),
        "lost": drafts.count(0), "repeated": sum(d > 1 for d in drafts),
    }  # fmt: skip


async def _users(url: str, ids: list[str], count: int, seconds: float) -> dict[str, list[float]]:
    times: dict[str, list[float]] = {"list": [], "document": []}
    end = time.perf_counter() + seconds
    limits = httpx.Limits(max_connections=count)
    async with httpx.AsyncClient(base_url=url, timeout=30, limits=limits,
                                 headers={"Authorization": f"Bearer {TOKEN}"}) as web:  # fmt: skip

        async def user(n: int) -> None:
            await asyncio.sleep(n / count)  # people do not all arrive at once
            while time.perf_counter() < end:
                for kind, path in (
                    ("list", "/api/jobs"),
                    ("document", f"/api/jobs/{ids[n % len(ids)]}"),
                ):
                    start = time.perf_counter()
                    (await web.get(path)).raise_for_status()
                    times[kind].append(time.perf_counter() - start)
                    await asyncio.sleep(1)  # reading

        await asyncio.gather(*(user(n) for n in range(count)))
    return times


def screens(folder: Path, users: int = 100, seconds: float = 15) -> dict:
    path, port = folder / "web.sqlite3", 8199
    ids = _fill(Store(path), 100)
    crew = _python(WORK, path, "w", 30, 0)
    crew.communicate(b"go\n", timeout=60)
    server = _python(SERVE, path, port, TOKEN)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                httpx.get(f"{url}/healthz").raise_for_status()
                break
            except httpx.HTTPError:
                time.sleep(0.1)
        times = asyncio.run(_users(url, ids, users, seconds))
    finally:
        server.terminate()
        server.wait()
    return {
        "users": users,
        "requests": sum(map(len, times.values())),
        **{f"{k}_p50_s": _p(v, 50) for k, v in times.items()},
        **{f"{k}_p95_s": _p(v, 95) for k, v in times.items()},
    }


def run(out: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        one, two = throughput(folder, 1), throughput(folder, 2)
        result = {
            "machine": f"{os.cpu_count()} processor cores, no graphics card",
            "screens": screens(folder),
            "workers": {"one_per_s": round(one, 2), "two_per_s": round(two, 2),
                        "gain": round(two / one, 2)},
            "killed_worker": killed_worker(folder),
        }  # fmt: skip
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    return result
