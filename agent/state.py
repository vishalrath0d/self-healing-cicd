"""Local, per-machine state: which runs have already been processed, and
the audit trail of every triage/remediation/verification decision made.

Not a database -- two JSON files under settings.state_dir, gitignored.
This is genuinely enough for what this project needs (a single agent
process, one repo, no concurrent instances) and matches the "state
survives a restart" bar without pulling in infrastructure a portfolio
demo doesn't need. See docs/concepts/02-state-and-idempotency.md for why
this is a real design choice, not a shortcut.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class AuditEntry:
    timestamp: str
    run_id: str
    run_url: str
    triage_category: str
    triage_confidence: float
    triage_method: str
    triage_reasoning: str
    remediation_action: str
    remediation_detail: str
    verification_outcome: str


def _processed_path(state_dir: str) -> str:
    return os.path.join(state_dir, "processed_runs.json")


def _audit_path(state_dir: str) -> str:
    return os.path.join(state_dir, "audit_log.jsonl")


def load_processed_runs(state_dir: str) -> set[str]:
    path = _processed_path(state_dir)
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as f:
        return set(json.load(f))


def mark_processed(state_dir: str, run_id: str) -> None:
    os.makedirs(state_dir, exist_ok=True)
    processed = load_processed_runs(state_dir)
    processed.add(run_id)
    with open(_processed_path(state_dir), "w", encoding="utf-8") as f:
        json.dump(sorted(processed), f, indent=2)


def append_audit_entry(state_dir: str, entry: AuditEntry) -> None:
    os.makedirs(state_dir, exist_ok=True)
    with open(_audit_path(state_dir), "a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(entry)) + "\n")


def new_audit_entry(**kwargs) -> AuditEntry:
    return AuditEntry(timestamp=datetime.now(timezone.utc).isoformat(), **kwargs)
