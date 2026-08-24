from __future__ import annotations

import os

import pytest


@pytest.fixture
def fixture_log(request) -> str:
    """Load a fixture log by name, e.g. fixture_log('missing_dependency')."""
    def _load(name: str) -> str:
        path = os.path.join(os.path.dirname(__file__), "fixtures", f"{name}.log")
        with open(path, encoding="utf-8") as f:
            return f.read()
    return _load


@pytest.fixture(autouse=True)
def no_real_llm_keys(monkeypatch):
    """Every test runs with zero LLM provider keys set, unless a specific
    test explicitly sets one -- keeps the suite free, offline, and
    deterministic by default, matching this project's own "escalate
    rather than guess with no provider" design."""
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
