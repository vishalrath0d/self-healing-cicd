"""Verification: did the remediation actually work?

Only retry_workflow has a synchronous verification path in this project
-- poll the same run_id until GitHub reports it completed, then check
whether it passed. That's a real, honest check: "did the retry fix it"
has a real yes/no answer within minutes. open_dependency_pr and
open_escalation_issue hand off to a human (a PR review, an issue) whose
own timeline isn't something this agent should block on synchronously --
their "verification" is just the human's own PR-merge / issue-close
action, outside this project's scope.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from agent.config import Settings
from agent.observer import run_status


@dataclass(frozen=True)
class VerifyResult:
    outcome: str
    """'success', 'failure', or 'timed_out'."""

    seconds_waited: float


def verify_retry(settings: Settings, run_id: str) -> VerifyResult:
    start = time.monotonic()
    while True:
        status, conclusion = run_status(settings, run_id)
        elapsed = time.monotonic() - start
        if status == "completed":
            outcome = "success" if conclusion == "success" else "failure"
            return VerifyResult(outcome=outcome, seconds_waited=elapsed)
        if elapsed >= settings.verify_timeout_seconds:
            return VerifyResult(outcome="timed_out", seconds_waited=elapsed)
        time.sleep(settings.poll_interval_seconds)
