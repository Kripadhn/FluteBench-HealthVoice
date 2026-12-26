"""Command line: flutebench <command>."""

import argparse
import functools
import http.server
import json
import sys
from pathlib import Path

from .cases import CASES, ROOT, load_cases
from .runner import LOCKED_RUN, RUN, load, run_documents, run_speech

RESULTS = ROOT / "reports" / "results.json"
SITE = ROOT / "build" / "site"
PRIVACY = ROOT / "reports" / "privacy.json"
HUMAN = ROOT / "reports" / "human.json"
LOCKED_TOTALS = ROOT / "reports" / "locked.json"
SERVICE = ROOT / "reports" / "service.json"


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


def _score_locked() -> dict:
    """Score the cases that no rule was written for. Only totals are kept, never a case."""
    from .scoring import Bench, dump, totals_only

    totals = totals_only(Bench(LOCKED_RUN, "locked").results())
    LOCKED_TOTALS.write_text(dump(totals), encoding="utf-8", newline="\n")
    return totals


def _clean_outputs(split: str) -> list:
    """Each case's clean transcript and scan from the first model of each kind."""
    from .scoring import Bench

    run = LOCKED_RUN if split == "locked" else RUN
    bench = Bench(run, split)
    work = [(c, load(run, bench.main_speech, "clean", c.id)) for c in bench.cases]
    return work + [
        (c, load(run, bench.documents[0], "clean", c.id)) for c in bench.cases if c.document
    ]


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
    h = sub.add_parser("human-voices", help="score the speech models on PriMock57 recordings")
    h.add_argument("folder", type=Path)
    h.add_argument("--models", nargs="+", default=["whisper-turbo"], choices=LOCAL_SPEECH)
    h.add_argument("--limit", type=int, help="use only the first consultations")
    q = sub.add_parser("redact-test", help="score the redactor, alone and with the local model")
    q.add_argument("--unseen", type=Path, help="a second file of examples, for totals only")
    q.add_argument("--threads", type=int, default=4)
    sub.add_parser("write-cases", help="write the generated cases again from their fact sheets")
    x = sub.add_parser("read", help="let the local language model extract the facts")
    x.add_argument("--threads", type=int, default=4)
    v = sub.add_parser("ai-review", help="let a different local model review the documents")
    v.add_argument("--threads", type=int, default=4)
    sub.add_parser("service-test", help="measure speed, load and recovery of the review service")
    sub.add_parser("score-locked", help="score the locked cases and keep only the totals")
    sub.add_parser("score", help="score the saved outputs")
    m = sub.add_parser("compare", help="fail if a new speech model is worse than the old one")
    m.add_argument("old")
    m.add_argument("new")
    m.add_argument("--condition", default="clean")
    sub.add_parser("gate", help="score, then fail if any release check fails")
    sub.add_parser("report", help="build the results page")
    d = sub.add_parser("demo", help="build the results page and serve it")
    d.add_argument("--port", type=int, default=8000)
    d.add_argument("--host", default="127.0.0.1")
    r = sub.add_parser("review", help="open the review screen on this computer")
    r.add_argument("--port", type=int, default=8100)
    r.add_argument("--host", default="127.0.0.1", help="change only inside a container")
    r.add_argument("--workers", type=int, default=2)
    r.add_argument("--data", type=Path, default=ROOT / "build" / "review.sqlite3")
    for name in ("build-cases", "transcribe", "read", "ai-review"):
        sub.choices[name].add_argument(
            "--split", choices=["development", "locked"], default="development"
        )
    for name in ("transcribe", "score", "gate", "report", "demo"):
        sub.choices[name].add_argument("--run", type=Path, default=RUN)
    args = parser.parse_args(argv)

    if args.command == "check":
        for case in load_cases():
            print(f"{case.id}  {len(case.facts)} facts  {case.expected.status:13} {case.title}")
    elif args.command == "build-cases":
        from .media import build_audio, build_scan

        for case in load_cases(args.split):
            build_audio(case)
            if case.document:
                build_scan(case)
            print(case.id)
    elif args.command == "write-cases":
        from .interview import write_all

        write_all(CASES)
    elif args.command == "human-voices":
        from .human import score
        from .scoring import dump

        text = dump(score(args.folder, args.models, args.limit))
        HUMAN.write_text(text, encoding="utf-8", newline="\n")
        print(HUMAN)
    elif args.command == "redact-test":
        from .privacy import score
        from .scoring import dump

        PRIVACY.write_text(dump(score(args.unseen, args.threads)), encoding="utf-8", newline="\n")
        print(PRIVACY)
    elif args.command == "read":
        from .ai_runs import run_extractor

        run = LOCKED_RUN if args.split == "locked" else RUN
        run_extractor(run, _clean_outputs(args.split), args.threads)
    elif args.command == "ai-review":
        from .ai_runs import run_reviewer
        from .scoring import Bench

        run = LOCKED_RUN if args.split == "locked" else RUN
        bench = Bench(run, args.split)
        exam = [(packet, sources) for packet, sources, _ in bench.review_exam()]
        drafted = bench.drafted_documents() if args.split == "development" else []
        run_reviewer(run, exam + drafted, args.threads)
    elif args.command == "service-test":
        from fluteapp.quality import run as service_test

        print(json.dumps(service_test(SERVICE), indent=1))
    elif args.command == "score-locked":
        _score_locked()
        print(LOCKED_TOTALS)
    elif args.command == "transcribe":
        from .media import DOCUMENT_CONDITIONS, SPEECH_CONDITIONS

        for name in args.models:
            known = DOCUMENT_CONDITIONS if name in DOCUMENTS else SPEECH_CONDITIONS
            wanted = [c for c in known if not args.conditions or c in args.conditions]
            print(f"{name}: {', '.join(wanted)}")
            run = LOCKED_RUN if args.split == "locked" else args.run
            call = run_documents if name in DOCUMENTS else run_speech
            call(name, wanted, run, args.budget_usd, args.split)
    elif args.command == "compare":
        from .scoring import Bench, compare

        bench = Bench(RUN)
        reasons = compare(*(bench.speech_scores(m, args.condition) for m in (args.old, args.new)))
        print("\n".join(["Blocked:", *reasons]) if reasons else "May replace the old model.")
        return 1 if reasons else 0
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
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    elif args.command in ("report", "demo"):
        from .report import build

        # `gate` scores the saved outputs again, and CI fails if the saved results differ.
        print(build(args.run, json.loads(RESULTS.read_text(encoding="utf-8")), SITE))
        if args.command == "demo":
            print(f"Open http://localhost:{args.port} (Ctrl+C stops it)", flush=True)
            handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=SITE)
            http.server.ThreadingHTTPServer((args.host, args.port), handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
