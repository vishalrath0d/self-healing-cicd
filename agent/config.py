"""Runtime configuration -- reads env vars, checks the `gh` CLI is usable.

No config file, no framework: this is a small enough project that env
vars plus sane defaults are the honest amount of configuration surface.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field


class GhNotAuthenticated(RuntimeError):
    """Raised when the `gh` CLI is missing or not logged in.

    Every remediation action in this project shells out to the real `gh`
    CLI rather than hand-rolling GitHub REST calls with a raw PAT -- the
    same tool already used to drive this whole class of work, and it
    means auth, retries, and pagination are `gh`'s problem, not ours.
    """


def require_gh_cli() -> None:
    if shutil.which("gh") is None:
        raise GhNotAuthenticated(
            "the `gh` CLI is not installed or not on PATH -- install it "
            "from https://cli.github.com/ before running the agent"
        )
    result = subprocess.run(
        ["gh", "auth", "status"], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise GhNotAuthenticated(
            "`gh auth status` failed -- run `gh auth login` first.\n"
            f"{result.stderr.strip()}"
        )


@dataclass(frozen=True)
class Settings:
    repo: str
    """owner/name of the repo the agent observes and remediates, e.g.
    'vishalrath0d/self-healing-cicd'."""

    workflow_file: str = "demo-pipeline.yml"

    poll_interval_seconds: int = 10
    """How often verify.py polls a rerun's status while waiting for it to
    complete."""

    verify_timeout_seconds: int = 300
    """Give up waiting on a rerun after this long and record the outcome
    as 'timed_out' rather than hanging forever."""

    state_dir: str = "state"
    """Where processed_runs.json and audit_log.jsonl live -- gitignored,
    per-machine, not shared between runs of the agent on different
    hosts. See docs/concepts/02-state-and-idempotency.md."""

    llm_providers: tuple[str, ...] = field(
        default_factory=lambda: _configured_providers()
    )
    """Providers with a real API key set, in the order they'll be tried.
    Empty if none are configured -- see triage.py for what happens then
    (every ambiguous case escalates to a human instead of guessing)."""


def _configured_providers() -> tuple[str, ...]:
    order = []
    if os.environ.get("ANTHROPIC_API_KEY"):
        order.append("anthropic")
    if os.environ.get("OPENAI_API_KEY"):
        order.append("openai")
    if os.environ.get("GEMINI_API_KEY"):
        order.append("gemini")
    return tuple(order)


def load_settings(repo: str) -> Settings:
    return Settings(repo=repo)
