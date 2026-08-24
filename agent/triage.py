"""Triage: turn a raw failure log into a (category, confidence, evidence).

Two stages, on purpose -- this mirrors the same "cheap deterministic
check first, LLM only for what's actually ambiguous" split used
throughout ai-ml-llm-ops's guardrails/online-eval design, applied here to
log triage instead of chat moderation:

1. fast_classify() -- regex against known failure signatures. Free,
   instant, and correctly confident for the cases this project actually
   injects (a real ModuleNotFoundError, a real missing-config
   RuntimeError, our own flaky-test's own evidence string). Most
   real-world CI failures ARE one of a small number of recurring
   shapes -- burning an LLM call on every single one is wasteful when a
   regex already knows the answer.

2. llm_classify() -- only reached when fast_classify isn't confident.
   This is the genuinely ambiguous case: a bare AssertionError could be a
   real regression or a flaky test, and telling those apart from the log
   text alone needs actual judgment, not pattern matching. If no LLM
   provider is configured, this stage doesn't guess -- it returns
   "unknown" and lets remediation.py route to a human. See
   docs/concepts/01-why-two-stage-triage.md for the fuller reasoning.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass

from agent.config import Settings

ALLOWED_CATEGORIES = ("flaky_test", "missing_dependency", "bad_config", "unknown")

FAST_CONFIDENCE_THRESHOLD = 0.8
"""Below this, fast_classify's guess isn't trusted on its own -- falls
through to the LLM stage instead of acting on a shaky regex match."""


@dataclass(frozen=True)
class TriageResult:
    category: str
    confidence: float
    reasoning: str
    evidence: str
    method: str
    """'fast' or 'llm' or 'no-provider' -- which stage actually produced
    this result, kept in the audit log so the two paths' real accuracy
    can be compared later (see tests/test_triage.py)."""

    def __post_init__(self) -> None:
        if self.category not in ALLOWED_CATEGORIES:
            raise ValueError(f"category {self.category!r} not in {ALLOWED_CATEGORIES}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence {self.confidence!r} out of [0, 1]")


_MISSING_DEP_RE = re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'")
_BAD_CONFIG_RE = re.compile(
    r"RuntimeError:.*\b(not set|is not set|missing required|required.*(?:env|config|secret))\b",
    re.IGNORECASE,
)
_FLAKY_STRONG_RE = re.compile(r"intermittent -- passes most runs", re.IGNORECASE)
_ASSERTION_RE = re.compile(r"AssertionError")


def fast_classify(log_text: str) -> TriageResult | None:
    """Regex pass. Returns None (not "unknown") when nothing matches at
    all, so the caller knows to try the LLM stage rather than treating a
    non-match as a confident "unknown" verdict."""
    m = _MISSING_DEP_RE.search(log_text)
    if m:
        return TriageResult(
            category="missing_dependency",
            confidence=0.95,
            reasoning=f"log contains a real ModuleNotFoundError for '{m.group(1)}'",
            evidence=m.group(0),
            method="fast",
        )

    m = _BAD_CONFIG_RE.search(log_text)
    if m:
        return TriageResult(
            category="bad_config",
            confidence=0.9,
            reasoning="log contains a RuntimeError describing missing/blank required configuration",
            evidence=m.group(0),
            method="fast",
        )

    if _FLAKY_STRONG_RE.search(log_text):
        return TriageResult(
            category="flaky_test",
            confidence=0.95,
            reasoning="assertion failure carries its own 'intermittent' evidence string",
            evidence=_FLAKY_STRONG_RE.search(log_text).group(0),
            method="fast",
        )

    m = _ASSERTION_RE.search(log_text)
    if m:
        # A bare AssertionError, no corroborating "this is flaky" evidence.
        # Deliberately LOW confidence -- this could just as easily be a
        # real regression as a flaky test, and guessing wrong here means
        # either retrying a real bug forever or escalating a harmless
        # flake unnecessarily. Below FAST_CONFIDENCE_THRESHOLD on purpose
        # so the caller falls through to the LLM stage.
        return TriageResult(
            category="flaky_test",
            confidence=0.4,
            reasoning="bare AssertionError with no flaky-specific evidence -- ambiguous",
            evidence=m.group(0),
            method="fast",
        )

    return None


_TRIAGE_PROMPT = """You are triaging a CI/CD pipeline failure log for a self-healing \
automation agent. Read the log excerpt below and classify it into EXACTLY ONE of \
these categories: flaky_test, missing_dependency, bad_config, unknown.

Respond with ONLY a JSON object, no other text, matching this shape:
{{"category": "...", "confidence": 0.0-1.0, "reasoning": "...", "evidence": "the exact log line(s) that justify this"}}

Rules:
- "unknown" is correct and expected when the log doesn't clearly fit the other three \
categories -- do not force a fit. A low-confidence guess is worse than an honest \
"unknown", because this triage feeds an automation system that takes real actions \
based on your answer.
- confidence should reflect how certain you actually are, not be inflated.

Log excerpt:
---
{log_excerpt}
---
"""

_MAX_LOG_CHARS_FOR_LLM = 4000
"""Failed-step logs are usually short, but cap it so a runaway log
doesn't blow the prompt budget -- keep the tail, since the actual error
is almost always at the end of a CI log, not the start."""


def llm_classify(log_text: str, settings: Settings) -> TriageResult:
    if not settings.llm_providers:
        return TriageResult(
            category="unknown",
            confidence=0.0,
            reasoning="no LLM provider configured (ANTHROPIC_API_KEY / OPENAI_API_KEY / "
            "GEMINI_API_KEY all unset) -- escalating rather than guessing",
            evidence="",
            method="no-provider",
        )

    excerpt = log_text[-_MAX_LOG_CHARS_FOR_LLM:]
    prompt = _TRIAGE_PROMPT.format(log_excerpt=excerpt)

    last_error: Exception | None = None
    for provider in settings.llm_providers:
        try:
            raw = _call_provider(provider, prompt)
            parsed = _parse_llm_json(raw)
            return TriageResult(
                category=parsed["category"],
                confidence=float(parsed["confidence"]),
                reasoning=parsed["reasoning"],
                evidence=parsed.get("evidence", ""),
                method="llm",
            )
        except Exception as exc:  # noqa: BLE001 -- fall through to next provider
            last_error = exc
            continue

    return TriageResult(
        category="unknown",
        confidence=0.0,
        reasoning=f"all configured LLM providers failed ({last_error}) -- escalating",
        evidence="",
        method="no-provider",
    )


def _parse_llm_json(raw: str) -> dict:
    # Models occasionally wrap JSON in a code fence despite instructions
    # not to -- strip it rather than failing triage over formatting.
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[len("json"):]
    parsed = json.loads(text.strip())
    if parsed.get("category") not in ALLOWED_CATEGORIES:
        raise ValueError(f"model returned an out-of-allow-list category: {parsed!r}")
    return parsed


def _call_provider(provider: str, prompt: str) -> str:
    if provider == "anthropic":
        return _call_anthropic(prompt)
    if provider == "openai":
        return _call_openai(prompt)
    if provider == "gemini":
        return _call_gemini(prompt)
    raise ValueError(f"unknown provider {provider!r}")


def _call_anthropic(prompt: str) -> str:
    body = json.dumps(
        {
            "model": "claude-3-5-haiku-latest",
            "max_tokens": 512,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "content-type": "application/json",
            "x-api-key": os.environ["ANTHROPIC_API_KEY"],
            "anthropic-version": "2023-06-01",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())
    return data["content"][0]["text"]


def _call_openai(prompt: str) -> str:
    body = json.dumps(
        {
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
        }
    ).encode()
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=body,
        headers={
            "content-type": "application/json",
            "authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())
    return data["choices"][0]["message"]["content"]


def _call_gemini(prompt: str) -> str:
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode()
    api_key = os.environ["GEMINI_API_KEY"]
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.0-flash:generateContent?key={api_key}"
    )
    req = urllib.request.Request(
        url, data=body, headers={"content-type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())
    return data["candidates"][0]["content"]["parts"][0]["text"]


def classify(log_text: str, settings: Settings) -> TriageResult:
    """The one entry point orchestrator.py calls: fast pass first, LLM
    only if the fast pass wasn't confident."""
    fast = fast_classify(log_text)
    if fast is not None and fast.confidence >= FAST_CONFIDENCE_THRESHOLD:
        return fast
    try:
        return llm_classify(log_text, settings)
    except urllib.error.URLError as exc:
        return TriageResult(
            category="unknown",
            confidence=0.0,
            reasoning=f"LLM call failed at the network layer ({exc}) -- escalating",
            evidence="",
            method="no-provider",
        )
