"""The pipeline under management.

Not a toy "sleep(1); print('ok')" — this deliberately fails in three
distinct, realistic ways depending on FAILURE_MODE, each producing a real
log signature (a real ModuleNotFoundError, a real KeyError, a real
assertion) that a human on-call engineer would actually see and have to
triage. The self-healing agent in agent/ watches these exact failures and
has to tell them apart from the log text alone, the same way a person
would.
"""
from __future__ import annotations

import os
import random
import sys


def run_flaky_test() -> None:
    """Simulates a genuinely flaky test: fails most of the time, not always.

    This is the case a human (or agent) should learn to just retry --
    there's nothing to fix in the code, the assertion is comparing a
    value that legitimately varies run to run (a race, a timing-sensitive
    check, an test-ordering dependency) and eventually passes on its own.
    """
    observed = random.randint(1, 100)
    assert observed <= 20, (
        f"test_response_within_sla failed: expected <= 20ms, observed {observed}ms "
        f"(intermittent -- passes most runs, this one caught the tail)"
    )


def run_missing_dependency() -> None:
    """Simulates a real missing-package failure.

    Code was written against a package that never made it into
    requirements.txt -- happens constantly when a dependency is added
    locally (already installed from a previous project) and never pinned.
    """
    import totally_not_pinned_anywhere  # noqa: F401  (deliberately absent)


def run_bad_config() -> None:
    """Simulates a real missing/blank required-config failure.

    Distinct from a code bug or a flaky test: the code is correct, the
    environment it's running in is missing a value it needs. The right
    fix is almost never a code change -- it's a human checking secrets/
    config for this environment, which is exactly why remediation for
    this category escalates to a human instead of auto-fixing anything.
    """
    token = os.environ.get("REQUIRED_API_TOKEN", "")
    if not token:
        raise RuntimeError(
            "REQUIRED_API_TOKEN is not set (or blank) for this environment -- "
            "cannot authenticate to the downstream service. Check the "
            "environment's secrets configuration."
        )


def main() -> int:
    mode = os.environ.get("FAILURE_MODE", "none")
    handlers = {
        "flaky_test": run_flaky_test,
        "missing_dependency": run_missing_dependency,
        "bad_config": run_bad_config,
    }
    if mode == "none":
        print("demo pipeline: all checks passed")
        return 0
    handler = handlers.get(mode)
    if handler is None:
        print(f"demo pipeline: unknown FAILURE_MODE {mode!r}, treating as 'none'")
        return 0
    handler()
    print("demo pipeline: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
