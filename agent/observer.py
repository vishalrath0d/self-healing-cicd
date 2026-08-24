"""Observer: finds failed runs of the managed workflow, fetches their logs.

Every function here shells out to the real `gh` CLI against the real
GitHub Actions API for `settings.repo` -- there is no synthetic run list
or canned log fixture in the code path the agent actually runs (fixtures
exist only under tests/fixtures/, used explicitly by the unit tests for
triage.py, never by this module).
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass

from agent.config import Settings


@dataclass(frozen=True)
class FailedRun:
    run_id: str
    conclusion: str
    head_branch: str
    event: str
    url: str
    created_at: str


def list_failed_runs(settings: Settings, limit: int = 20) -> list[FailedRun]:
    """Real `gh run list` for the managed workflow, failures only."""
    result = subprocess.run(
        [
            "gh", "run", "list",
            "--repo", settings.repo,
            "--workflow", settings.workflow_file,
            "--status", "failure",
            "--limit", str(limit),
            "--json", "databaseId,conclusion,headBranch,event,url,createdAt",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    rows = json.loads(result.stdout)
    return [
        FailedRun(
            run_id=str(row["databaseId"]),
            conclusion=row["conclusion"],
            head_branch=row["headBranch"],
            event=row["event"],
            url=row["url"],
            created_at=row["createdAt"],
        )
        for row in rows
    ]


def fetch_failed_log(settings: Settings, run_id: str) -> str:
    """Real `gh run view --log-failed` -- just the failed step's own log
    lines, not the whole run's log (which includes checkout/setup noise
    the triage step doesn't need and would waste tokens on)."""
    result = subprocess.run(
        ["gh", "run", "view", run_id, "--repo", settings.repo, "--log-failed"],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def run_status(settings: Settings, run_id: str) -> tuple[str, str]:
    """(status, conclusion) for a run, e.g. ('completed', 'success')."""
    result = subprocess.run(
        [
            "gh", "run", "view", run_id,
            "--repo", settings.repo,
            "--json", "status,conclusion",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    row = json.loads(result.stdout)
    return row["status"], row.get("conclusion") or ""
