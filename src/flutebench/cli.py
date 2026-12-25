"""Command line: flutebench <command>."""

import argparse
import functools
import http.server
import json
import sys
from pathlib import Path

from .cases import ROOT, load_cases
from .runner import RUN, run_documents, run_speech

RESULTS = ROOT / "reports" / "results.json"
SITE = ROOT / "build" / "site"


def _score(run: Path) -> dict:
    from .report import write_flagged_words
    from .scoring import Bench, dump

    results = Bench(run).results()
    for w in results["workflow"]:  # rebuilt for the page, and too large to keep here
        del w["evaluations"]
    RESULTS.parent.mkdir(exist_ok=True)
    RESULTS.write_text(dump(results), encoding="utf-8", newline="\n")
    write_flagged_words(run)
    return results


def _print_gate(results: dict) -> None:
    for c in results["gate"]["checks"]:
        mark = "PASS" if c["passed"] else "FAIL"
        print(f"{mark}  {c['check']}: {c['value']} (limit {c['rule']} {c['limit']})")


def main(argv: list[str] | None = None) -> int:
    from flutescribe.documents import DOCUMENTS, LOCAL_DOCUMENTS
    from flutescribe.speech import LOCAL_SPEECH, SPEECH

    parser = argparse.ArgumentParser(prog="flutebench")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check that every case agrees with its fact sheet")
    sub.add_parser("build-cases", help="create the synthetic recordings and scans again")
    t = sub.add_parser("transcribe", help="run the models and save their outputs")
    t.add_argument("--models", nargs="+", default=[*LOCAL_DOCUMENTS, *LOCAL_SPEECH],
                   choices=[*DOCUMENTS, *SPEECH])  # fmt: skip
    t.add_argument("--conditions", nargs="+")
    t.add_argument("--budget-usd", type=float, default=0.0, help="stop before spending more")
    sub.add_parser("score", help="score the saved outputs")
    sub.add_parser("gate", help="score, then fail if any release check fails")
    sub.add_parser("report", help="build the results page")
    d = sub.add_parser("demo", help="score, build the page and serve it")
    d.add_argument("--port", type=int, default=8000)
    d.add_argument("--host", default="127.0.0.1")
    r = sub.add_parser("review", help="open the review screen on this computer")
    r.add_argument("--port", type=int, default=8100)
    r.add_argument("--workers", type=int, default=2)
    r.add_argument("--data", type=Path, default=ROOT / "build" / "review.sqlite3")
    for name in ("transcribe", "score", "gate", "report", "demo"):
        sub.choices[name].add_argument("--run", type=Path, default=RUN)
    args = parser.parse_args(argv)

    if args.command == "check":
        for case in load_cases():
            print(f"{case.id}  {len(case.facts)} facts  {case.expected.status:13} {case.title}")
    elif args.command == "build-cases":
        from .media import build_audio, build_scan

        for case in load_cases():
            build_audio(case)
            build_scan(case)
            print(case.id)
    elif args.command == "transcribe":
        from .media import DOCUMENT_CONDITIONS, SPEECH_CONDITIONS

        for name in args.models:
            known = DOCUMENT_CONDITIONS if name in DOCUMENTS else SPEECH_CONDITIONS
            wanted = [c for c in known if not args.conditions or c in args.conditions]
            print(f"{name}: {', '.join(wanted)}")
            if name in DOCUMENTS:
                run_documents(name, wanted, args.run, args.budget_usd)
            else:
                run_speech(name, wanted, args.run, args.budget_usd)
    elif args.command in ("score", "gate"):
        results = _score(args.run)
        _print_gate(results)
        if args.command == "gate" and not results["gate"]["passed"]:
            return 1
    elif args.command == "review":
        import secrets

        import uvicorn

        from fluteapp.api import create
        from fluteapp.store import Store

        token = secrets.token_urlsafe(24)
        app = create(Store(args.data), args.workers, {token: ("reviewer", "reviewer")})
        print(f"Open http://localhost:{args.port}/#token={token} (Ctrl+C stops it)", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    elif args.command in ("report", "demo"):
        from .report import build

        results = (
            _score(args.run)
            if args.command == "demo"
            else json.loads(RESULTS.read_text(encoding="utf-8"))
        )
        print(build(args.run, results, SITE))
        if args.command == "demo":
            print(f"Open http://localhost:{args.port} (Ctrl+C stops it)", flush=True)
            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=SITE)
            http.server.ThreadingHTTPServer((args.host, args.port), handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
