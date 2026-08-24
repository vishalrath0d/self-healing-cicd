from __future__ import annotations

import pytest

from agent.config import Settings
from agent.triage import (
    FAST_CONFIDENCE_THRESHOLD,
    classify,
    fast_classify,
    llm_classify,
)


def test_fast_classify_missing_dependency(fixture_log):
    result = fast_classify(fixture_log("missing_dependency"))
    assert result is not None
    assert result.category == "missing_dependency"
    assert result.confidence >= FAST_CONFIDENCE_THRESHOLD
    assert "totally_not_pinned_anywhere" in result.evidence


def test_fast_classify_bad_config(fixture_log):
    result = fast_classify(fixture_log("bad_config"))
    assert result is not None
    assert result.category == "bad_config"
    assert result.confidence >= FAST_CONFIDENCE_THRESHOLD


def test_fast_classify_flaky_strong_evidence(fixture_log):
    result = fast_classify(fixture_log("flaky_test_strong"))
    assert result is not None
    assert result.category == "flaky_test"
    assert result.confidence >= FAST_CONFIDENCE_THRESHOLD


def test_fast_classify_ambiguous_assertion_is_low_confidence(fixture_log):
    """A bare AssertionError with no flaky-specific evidence must NOT be
    treated as a confident verdict -- this is the case that's supposed
    to fall through to the LLM stage."""
    result = fast_classify(fixture_log("ambiguous_assertion"))
    assert result is not None
    assert result.confidence < FAST_CONFIDENCE_THRESHOLD


def test_fast_classify_no_match_returns_none(fixture_log):
    assert fast_classify(fixture_log("truly_unknown")) is None


def test_classify_uses_fast_result_when_confident(fixture_log):
    settings = Settings(repo="owner/repo")
    result = classify(fixture_log("missing_dependency"), settings)
    assert result.method == "fast"
    assert result.category == "missing_dependency"


def test_classify_falls_through_to_llm_when_ambiguous_and_no_provider(fixture_log):
    settings = Settings(repo="owner/repo")
    assert settings.llm_providers == ()  # no keys set, per conftest autouse fixture
    result = classify(fixture_log("ambiguous_assertion"), settings)
    assert result.method == "no-provider"
    assert result.category == "unknown"


def test_classify_truly_unknown_with_no_provider_escalates(fixture_log):
    settings = Settings(repo="owner/repo")
    result = classify(fixture_log("truly_unknown"), settings)
    assert result.category == "unknown"
    assert result.confidence == 0.0


def test_llm_classify_with_no_provider_never_calls_network(fixture_log):
    settings = Settings(repo="owner/repo")
    result = llm_classify(fixture_log("truly_unknown"), settings)
    assert result.method == "no-provider"
    assert result.category == "unknown"


@pytest.mark.parametrize("bad_category", ["totally-invalid", "", "FLAKY_TEST"])
def test_triage_result_rejects_out_of_allow_list_category(bad_category):
    from agent.triage import TriageResult

    with pytest.raises(ValueError):
        TriageResult(
            category=bad_category,
            confidence=0.5,
            reasoning="x",
            evidence="x",
            method="fast",
        )


@pytest.mark.parametrize("bad_confidence", [-0.1, 1.1, 2.0])
def test_triage_result_rejects_out_of_range_confidence(bad_confidence):
    from agent.triage import TriageResult

    with pytest.raises(ValueError):
        TriageResult(
            category="unknown",
            confidence=bad_confidence,
            reasoning="x",
            evidence="x",
            method="fast",
        )
