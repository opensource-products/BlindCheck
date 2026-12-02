"""`blindcheck` command line."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _print_verdict(markdown: str) -> None:
    print("\n" + "─" * 78)
    print(markdown)
    print("─" * 78)


def cmd_demo(args) -> int:
    from .local import evaluate_case, list_cases, write_results

    cases = list_cases(args.path)
    if not cases:
        print(f"No cases found under {args.path}", file=sys.stderr)
        return 2
    results = []
    for case in cases:
        print(f"\n=== {case.name} ===")
        res = evaluate_case(case, mode=args.mode, offline=not args.online, echo=print if not args.quiet else None)
        results.append(res)
        if len(cases) == 1 or args.verbose:
            _print_verdict(res.verdict.markdown)
        expected = res.meta.get("expected")
        tag = "" if not expected else (" ✓ expected" if expected == res.verdict.status.value
                                       else f" ✗ expected {expected}")
        print(f"→ {res.verdict.status.value.upper()}{tag}")
    if args.out:
        csv_path = write_results(results, args.out)
        print(f"\nResults written to {csv_path} and {Path(args.out) / 'summary.md'}")
    if len(cases) > 1:
        ok = sum(1 for r in results if r.meta.get("expected") == r.verdict.status.value)
        print(f"\n{ok}/{len(results)} verdicts matched the expected outcome")
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    uvicorn.run("blindcheck.app:app", host=args.host, port=args.port, reload=False)
    return 0


def cmd_worker(_args) -> int:
    from .jobs import start_worker
    from .logging_setup import setup_logging

    setup_logging()
    start_worker()
    return 0


def cmd_run(args) -> int:
    from .runner_client import run

    try:
        result = run(server=args.server, repo=args.repo, pr_number=args.pr, head_sha=args.sha, project=args.project,
                     api_key=os.environ.get("BLINDCHECK_API_KEY"), audience=args.audience,
                     timeout_s=args.timeout, python=args.python, wait_s=args.wait)
    except Exception as exc:  # an outage must not turn the customer's CI red when --never-fail is set
        print(f"Blindcheck runner: {exc}", file=sys.stderr)
        return 0 if args.never_fail else 1
    if args.fail_on_fail and result.get("status") == "fail":
        return 1
    return 0


def cmd_init_db(_args) -> int:
    from .db import init_db

    init_db()
    print("database ready")
    return 0


def cmd_gen_key(_args) -> int:
    from cryptography.fernet import Fernet

    print(Fernet.generate_key().decode())
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="blindcheck", description="Independent verifier for AI coding agents")
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("demo", help="run the full pipeline on a local case (or a folder of cases)")
    d.add_argument("path", nargs="?", default="phase0/cases")
    d.add_argument("--mode", choices=["auto", "concierge"], default="auto",
                   help="auto: interpreter + generated tests; concierge: hand-written acceptance tests")
    d.add_argument("--online", action="store_true", help="query PyPI in the dependency checker")
    d.add_argument("--out", help="write results.csv, summary.md and verdicts/ here")
    d.add_argument("--verbose", "-v", action="store_true", help="print every verdict")
    d.add_argument("--quiet", "-q", action="store_true", help="hide pipeline steps")
    d.set_defaults(func=cmd_demo)

    c = sub.add_parser("concierge", help="Phase 0: run hand-written acceptance tests on all cases")
    c.add_argument("path", nargs="?", default="phase0/cases")
    c.add_argument("--out", default="phase0/results")
    c.add_argument("--online", action="store_true")
    c.add_argument("--verbose", "-v", action="store_true")
    c.add_argument("--quiet", "-q", action="store_true", default=True)
    c.set_defaults(func=cmd_demo, mode="concierge")

    s = sub.add_parser("serve", help="run the webhook + runner API server")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_serve)

    sub.add_parser("worker", help="run an RQ worker (BLINDCHECK_QUEUE=rq)").set_defaults(func=cmd_worker)
    sub.add_parser("init-db", help="create database tables").set_defaults(func=cmd_init_db)
    sub.add_parser("gen-key", help="print a new vault encryption key").set_defaults(func=cmd_gen_key)

    r = sub.add_parser("run", help="CI runner: fetch hidden tests, run them, report back")
    r.add_argument("--server", required=True)
    r.add_argument("--repo", required=True)
    r.add_argument("--pr", type=int, required=True)
    r.add_argument("--sha", required=True)
    r.add_argument("--project", default=".")
    r.add_argument("--audience", default="blindcheck")
    r.add_argument("--timeout", type=int, default=300, help="seconds per pytest run")
    r.add_argument("--wait", type=int, default=1200, help="seconds to wait for hidden tests to be generated")
    r.add_argument("--python", help="interpreter with the project's dependencies (default: this one)")
    r.add_argument("--fail-on-fail", action="store_true", help="exit 1 when the verdict is fail")
    r.add_argument("--never-fail", action="store_true", help="exit 0 even if the runner itself errors")
    r.set_defaults(func=cmd_run)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
