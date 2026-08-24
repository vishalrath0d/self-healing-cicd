"""These tests are the real point of this module's design: prove the
allow-list can't be bypassed. No test here lets a category reach any
`gh`/`git` call other than the one it's explicitly mapped to.

subprocess.run is patched throughout -- these are unit tests of the
*routing* logic, not integration tests against a real GitHub repo (that
coverage lives in docs/next/next.md's "real end-to-end run" verification,
done once by hand against the real demo repo, the same way ai-ml-llm-ops
verifies its own live-run claims)."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from agent import remediation
from agent.config import Settings
from agent.triage import TriageResult


def _fake_completed(stdout: str = "") -> MagicMock:
    m = MagicMock()
    m.stdout = stdout
    return m


@pytest.fixture
def settings() -> Settings:
    return Settings(repo="owner/repo")


def test_category_to_action_covers_every_allowed_category():
    from agent.triage import ALLOWED_CATEGORIES

    assert set(remediation.CATEGORY_TO_ACTION.keys()) == set(ALLOWED_CATEGORIES)


def test_flaky_test_only_triggers_retry(monkeypatch, settings):
    calls = []
    monkeypatch.setattr(
        remediation.subprocess, "run",
        lambda cmd, **kw: calls.append(cmd) or _fake_completed(),
    )
    triage = TriageResult(
        category="flaky_test", confidence=0.95, reasoning="r", evidence="e", method="fast"
    )
    result = remediation.dispatch(settings, "123", "https://example/run/123", triage)

    assert result.action == "retry_workflow"
    assert len(calls) == 1
    assert calls[0][:3] == ["gh", "run", "rerun"]


def test_missing_dependency_only_opens_pr_never_retries_or_issues(monkeypatch, tmp_path, settings):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "demo_app").mkdir()
    (tmp_path / "demo_app" / "requirements.txt").write_text("# empty\n")

    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:2] == ["gh", "pr"]:
            return _fake_completed(stdout="https://github.com/owner/repo/pull/7\n")
        return _fake_completed()

    monkeypatch.setattr(remediation.subprocess, "run", fake_run)

    triage = TriageResult(
        category="missing_dependency",
        confidence=0.95,
        reasoning="r",
        evidence="ModuleNotFoundError: No module named 'fakepkg'",
        method="fast",
    )
    result = remediation.dispatch(settings, "123", "https://example/run/123", triage)

    assert result.action == "open_dependency_pr"
    assert result.detail == "https://github.com/owner/repo/pull/7"
    gh_calls = [c for c in calls if c[0] == "gh"]
    assert all(c[:2] == ["gh", "pr"] for c in gh_calls), gh_calls
    assert not any(c[:3] == ["gh", "run", "rerun"] for c in calls)
    assert not any(c[:3] == ["gh", "issue", "create"] for c in calls)

    written = (tmp_path / "demo_app" / "requirements.txt").read_text()
    assert "fakepkg" in written


def test_bad_config_only_opens_issue_never_auto_fixes(monkeypatch, settings):
    calls = []

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return _fake_completed(stdout="https://github.com/owner/repo/issues/9\n")

    monkeypatch.setattr(remediation.subprocess, "run", fake_run)

    triage = TriageResult(
        category="bad_config", confidence=0.9, reasoning="r", evidence="e", method="fast"
    )
    result = remediation.dispatch(settings, "123", "https://example/run/123", triage)

    assert result.action == "open_escalation_issue"
    assert len(calls) == 1
    assert calls[0][:3] == ["gh", "issue", "create"]


def test_unknown_only_opens_issue(monkeypatch, settings):
    calls = []
    monkeypatch.setattr(
        remediation.subprocess, "run",
        lambda cmd, **kw: calls.append(cmd) or _fake_completed(stdout="url\n"),
    )
    triage = TriageResult(
        category="unknown", confidence=0.0, reasoning="r", evidence="", method="no-provider"
    )
    result = remediation.dispatch(settings, "123", "https://example/run/123", triage)

    assert result.action == "open_escalation_issue"
    assert calls[0][:3] == ["gh", "issue", "create"]
