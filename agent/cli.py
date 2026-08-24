"""Command-line entry point.

    python -m agent.cli trigger-failure --repo OWNER/NAME --mode missing_dependency
    python -m agent.cli run-once        --repo OWNER/NAME
    python -m agent.cli watch           --repo OWNER/NAME [--interval 30]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time

from agent.config import Settings, load_settings, require_gh_cli


def _cmd_trigger_failure(settings: Settings, mode: str) -> int:
    subprocess.run(
        [
            "gh", "workflow", "run", settings.workflow_file,
            "--repo", settings.repo,
            "-f", f"failure_mode={mode}",
        ],
        check=True,
    )
    print(f"dispatched {settings.workflow_file} on {settings.repo} with failure_mode={mode}")
    return 0


def _cmd_run_once(settings: Settings) -> int:
    from agent.orchestrator import run_once

    outcomes = run_once(settings)
    if not outcomes:
        print("no new failed runs to process")
        return 0
    for outcome in outcomes:
        print(
            f"run {outcome.run_id}: "
            f"triage={outcome.triage.category} "
            f"(confidence={outcome.triage.confidence:.2f}, method={outcome.triage.method}) "
            f"-> action={outcome.remediation.action} ({outcome.remediation.detail}) "
            f"-> verified={outcome.verification_outcome}"
        )
    return 0


def _cmd_watch(settings: Settings, interval: int) -> int:
    print(f"watching {settings.repo} every {interval}s -- Ctrl+C to stop")
    while True:
        _cmd_run_once(settings)
        time.sleep(interval)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent")
    parser.add_argument("--repo", required=True, help="owner/name of the repo to operate on")
    sub = parser.add_subparsers(dest="command", required=True)

    trigger = sub.add_parser("trigger-failure", help="dispatch the demo pipeline with a chosen failure mode")
    trigger.add_argument(
        "--mode", required=True,
        choices=["none", "flaky_test", "missing_dependency", "bad_config"],
    )

    sub.add_parser("run-once", help="process any currently-failed runs once")

    watch = sub.add_parser("watch", help="poll and process failed runs continuously")
    watch.add_argument("--interval", type=int, default=30)

    args = parser.parse_args(argv)
    require_gh_cli()
    settings = load_settings(args.repo)

    if args.command == "trigger-failure":
        return _cmd_trigger_failure(settings, args.mode)
    if args.command == "run-once":
        return _cmd_run_once(settings)
    if args.command == "watch":
        return _cmd_watch(settings, args.interval)
    raise AssertionError(f"unreachable command {args.command!r}")  # pragma: no cover


if __name__ == "__main__":
    sys.exit(main())
