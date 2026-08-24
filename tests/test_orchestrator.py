"""Orchestrator tests: every collaborator (observer, triage, remediation,
verify) is monkeypatched to a fake -- this is a unit test of the wiring
and the escalate-after-failed-retry policy, not another integration test
(that's the live run documented in the README)."""
from __future__ import annotations

from agent import observer, orchestrator, remediation, triage, verify
from agent.config import Settings
from agent.observer import FailedRun
from agent.remediation import RemediationResult
from agent.triage import TriageResult
from agent.verify import VerifyResult


def _settings(tmp_path) -> Settings:
    return Settings(repo="owner/repo", state_dir=str(tmp_path / "state"))


def _fake_run(run_id="1") -> FailedRun:
    return FailedRun(
        run_id=run_id, conclusion="failure", head_branch="main",
        event="workflow_dispatch", url=f"https://example/run/{run_id}",
        created_at="2026-08-24T00:00:00Z",
    )


def test_successful_retry_does_not_escalate(monkeypatch, tmp_path):
    settings = _settings(tmp_path)
    monkeypatch.setattr(observer, "list_failed_runs", lambda s: [_fake_run("1")])
    monkeypatch.setattr(observer, "fetch_failed_log", lambda s, rid: "log text")
    monkeypatch.setattr(
        triage, "classify",
        lambda log, s: TriageResult("flaky_test", 0.95, "r", "e", "fast"),
    )
    monkeypatch.setattr(
        remediation, "dispatch",
        lambda s, rid, url, t: RemediationResult("retry_workflow", "reran run 1"),
    )
    monkeypatch.setattr(verify, "verify_retry", lambda s, rid: VerifyResult("success", 5.0))

    escalate_calls = []
    monkeypatch.setattr(
        remediation, "escalate_after_failed_retry",
        lambda *a, **kw: escalate_calls.append((a, kw)),
    )

    outcomes = orchestrator.run_once(settings)

    assert len(outcomes) == 1
    assert outcomes[0].verification_outcome == "success"
    assert escalate_calls == []  # must NOT escalate when the retry worked


def test_failed_retry_escalates_exactly_once(monkeypatch, tmp_path):
    settings = _settings(tmp_path)
    monkeypatch.setattr(observer, "list_failed_runs", lambda s: [_fake_run("2")])
    monkeypatch.setattr(observer, "fetch_failed_log", lambda s, rid: "log text")
    monkeypatch.setattr(
        triage, "classify",
        lambda log, s: TriageResult("flaky_test", 0.95, "r", "e", "fast"),
    )
    monkeypatch.setattr(
        remediation, "dispatch",
        lambda s, rid, url, t: RemediationResult("retry_workflow", "reran run 2"),
    )
    monkeypatch.setattr(verify, "verify_retry", lambda s, rid: VerifyResult("failure", 5.0))

    escalate_calls = []

    def fake_escalate(s, run_id, run_url, t, outcome):
        escalate_calls.append((run_id, outcome))
        return RemediationResult("open_escalation_issue", "https://example/issues/1")

    monkeypatch.setattr(remediation, "escalate_after_failed_retry", fake_escalate)

    outcomes = orchestrator.run_once(settings)

    assert len(outcomes) == 1
    assert outcomes[0].verification_outcome == "failure"
    assert escalate_calls == [("2", "failure")]
    assert "escalated" in outcomes[0].remediation.detail


def test_already_processed_run_is_skipped(monkeypatch, tmp_path):
    settings = _settings(tmp_path)
    calls = []
    monkeypatch.setattr(observer, "list_failed_runs", lambda s: [_fake_run("3")])
    monkeypatch.setattr(
        observer, "fetch_failed_log",
        lambda s, rid: calls.append(rid) or "log text",
    )
    monkeypatch.setattr(
        triage, "classify",
        lambda log, s: TriageResult("unknown", 0.0, "r", "e", "no-provider"),
    )
    monkeypatch.setattr(
        remediation, "dispatch",
        lambda s, rid, url, t: RemediationResult("open_escalation_issue", "url"),
    )

    orchestrator.run_once(settings)  # first pass: processes run 3
    orchestrator.run_once(settings)  # second pass: should skip it

    assert calls == ["3"]  # fetch_failed_log only called once, not twice
