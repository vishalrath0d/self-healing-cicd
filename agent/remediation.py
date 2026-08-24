"""Remediation: the ONLY place in this project that mutates anything.

Deliberately a short, explicit allow-list -- not "let the model decide
what git/gh commands to run." Every category maps to exactly one
function below, every function does exactly one narrow thing, and
nothing here accepts arbitrary model output as a command to execute.
This is the actual security point from the self-healing-CI research this
project is based on: "ensure the AI agent has limited, specific write
access... rather than unrestricted admin rights." The model only ever
picks a category (triage.py); this module decides what a category is
allowed to do.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone

from agent.config import Settings
from agent.triage import TriageResult

CATEGORY_TO_ACTION = {
    "flaky_test": "retry_workflow",
    "missing_dependency": "open_dependency_pr",
    "bad_config": "open_escalation_issue",
    "unknown": "open_escalation_issue",
}
"""The entire allow-list. bad_config and unknown both escalate rather
than auto-fix -- deliberately: a missing/blank secret or config value is
almost never safely fixable by an agent (it doesn't know the *correct*
value, only that one is missing), so the safe action is telling a human,
not guessing."""


@dataclass(frozen=True)
class RemediationResult:
    action: str
    detail: str
    """Human-readable: the PR URL, issue URL, or 'reran run <id>'."""


def dispatch(
    settings: Settings, run_id: str, run_url: str, triage: TriageResult
) -> RemediationResult:
    action = CATEGORY_TO_ACTION[triage.category]
    if action == "retry_workflow":
        return retry_workflow(settings, run_id)
    if action == "open_dependency_pr":
        return open_dependency_pr(settings, run_id, run_url, triage)
    if action == "open_escalation_issue":
        return open_escalation_issue(settings, run_id, run_url, triage)
    raise AssertionError(f"unreachable: action {action!r} not implemented")  # pragma: no cover


def retry_workflow(settings: Settings, run_id: str) -> RemediationResult:
    """gh run rerun -- reruns the failed jobs of the SAME run (new
    attempt, same run_id), which is why verify.py polls run_id again
    rather than needing a new one back from this call."""
    subprocess.run(
        ["gh", "run", "rerun", run_id, "--repo", settings.repo, "--failed"],
        check=True,
        capture_output=True,
        text=True,
    )
    return RemediationResult(action="retry_workflow", detail=f"reran failed jobs of run {run_id}")


_MODULE_NAME_RE = re.compile(r"No module named '([\w.]+)'")


def open_dependency_pr(
    settings: Settings, run_id: str, run_url: str, triage: TriageResult
) -> RemediationResult:
    """Adds the missing package name to demo_app/requirements.txt on a
    fresh branch and opens a PR -- does NOT merge it. A human still
    reviews and merges; this only does the mechanical "here's the
    obvious fix" part, matching the source research's "creating
    automated pull requests with repairs," not "auto-merging" them."""
    m = _MODULE_NAME_RE.search(triage.evidence)
    module_name = m.group(1) if m else "UNKNOWN_MODULE"

    branch = f"agent/pin-{module_name}-{run_id}"
    subprocess.run(["git", "fetch", "origin", "main"], check=True, capture_output=True)
    subprocess.run(["git", "checkout", "-B", branch, "origin/main"], check=True, capture_output=True)

    req_path = "demo_app/requirements.txt"
    with open(req_path, "a", encoding="utf-8") as f:
        f.write(f"\n{module_name}  # added by self-healing-cicd agent, run {run_id}\n")

    subprocess.run(["git", "add", req_path], check=True, capture_output=True)
    subprocess.run(
        [
            "git", "commit", "-m",
            f"agent: pin missing dependency '{module_name}'\n\n"
            f"Triggered by failed run {run_url}. Evidence: {triage.evidence}\n\n"
            "Opened automatically by self-healing-cicd's remediation stage -- "
            "review before merging, this is a mechanical fix, not a verified one.",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(["git", "push", "-u", "origin", branch], check=True, capture_output=True)

    pr = subprocess.run(
        [
            "gh", "pr", "create",
            "--repo", settings.repo,
            "--head", branch,
            "--base", "main",
            "--title", f"agent: pin missing dependency '{module_name}'",
            "--body",
            f"Opened automatically by the self-healing-cicd agent.\n\n"
            f"- Triggering run: {run_url}\n"
            f"- Triage category: `{triage.category}` (confidence {triage.confidence:.2f}, "
            f"method `{triage.method}`)\n"
            f"- Reasoning: {triage.reasoning}\n"
            f"- Evidence: `{triage.evidence}`\n\n"
            "This is a mechanical fix (the module name pinned with no version "
            "constraint) -- review before merging.",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    pr_url = pr.stdout.strip()
    return RemediationResult(action="open_dependency_pr", detail=pr_url)


def open_escalation_issue(
    settings: Settings,
    run_id: str,
    run_url: str,
    triage: TriageResult,
    extra_note: str = "",
) -> RemediationResult:
    """No code change, no (further) retry -- just a clearly-written issue
    a human can act on. This is the safe default for anything the agent
    isn't confident enough (or isn't allowed) to fix itself, and also
    where a retry_workflow attempt lands if it didn't actually fix
    things -- see escalate_after_failed_retry below."""
    timestamp = datetime.now(timezone.utc).isoformat()
    if extra_note:
        category_note = extra_note
    elif triage.category == "bad_config":
        category_note = (
            "This category is never auto-remediated by design -- a missing/blank "
            "config value needs a human to supply the correct one, the agent only "
            "knows one is missing.\n"
        )
    else:
        category_note = (
            "Confidence was below the threshold to act automatically -- "
            "needs a human look.\n"
        )
    issue = subprocess.run(
        [
            "gh", "issue", "create",
            "--repo", settings.repo,
            "--title", f"[self-healing-cicd] escalation: run {run_id} ({triage.category})",
            "--body",
            f"Opened automatically by the self-healing-cicd agent at {timestamp}.\n\n"
            f"- Triggering run: {run_url}\n"
            f"- Triage category: `{triage.category}` (confidence {triage.confidence:.2f}, "
            f"method `{triage.method}`)\n"
            f"- Reasoning: {triage.reasoning}\n"
            f"- Evidence: `{triage.evidence}`\n\n"
            + category_note,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    issue_url = issue.stdout.strip()
    return RemediationResult(action="open_escalation_issue", detail=issue_url)


def escalate_after_failed_retry(
    settings: Settings, run_id: str, run_url: str, triage: TriageResult, verify_outcome: str
) -> RemediationResult:
    """Called by the orchestrator, not by dispatch()'s allow-list, when a
    retry_workflow attempt didn't actually fix the run (verify_outcome is
    'failure' or 'timed_out'). Matches the source design this project is
    based on: "auto-retry... if a test fails persistently, flag it and
    move on rather than blocking the entire pipeline" -- one automatic
    retry is attempted, not an unbounded loop, and a still-failing run
    always ends up in front of a human."""
    note = (
        f"An automatic retry was already attempted and did **not** fix this -- "
        f"the rerun's own outcome was `{verify_outcome}`. Not retrying again "
        "automatically (this project retries once, not forever) -- needs a human "
        "look, since a test that fails even on retry is either genuinely broken, "
        "or flaky enough that a single retry isn't a reliable fix.\n"
    )
    return open_escalation_issue(settings, run_id, run_url, triage, extra_note=note)
