"""Ties the four stages together: Observer -> Triage -> Remediation ->
Verification, for every not-yet-processed failed run of the managed
workflow, once per call to run_once()."""
from __future__ import annotations

from dataclasses import dataclass

from agent import observer, remediation, state, triage, verify
from agent.config import Settings


@dataclass(frozen=True)
class RunOutcome:
    run_id: str
    triage: triage.TriageResult
    remediation: remediation.RemediationResult
    verification_outcome: str


def run_once(settings: Settings) -> list[RunOutcome]:
    processed = state.load_processed_runs(settings.state_dir)
    outcomes: list[RunOutcome] = []

    for run in observer.list_failed_runs(settings):
        if run.run_id in processed:
            continue

        log_text = observer.fetch_failed_log(settings, run.run_id)
        triage_result = triage.classify(log_text, settings)
        remediation_result = remediation.dispatch(
            settings, run.run_id, run.url, triage_result
        )

        if remediation_result.action == "retry_workflow":
            verify_result = verify.verify_retry(settings, run.run_id)
            verification_outcome = verify_result.outcome
            if verification_outcome != "success":
                # The retry didn't fix it -- escalate rather than retry
                # again or silently give up. See
                # remediation.escalate_after_failed_retry's docstring.
                escalation = remediation.escalate_after_failed_retry(
                    settings, run.run_id, run.url, triage_result, verification_outcome
                )
                remediation_result = remediation.RemediationResult(
                    action=remediation_result.action,
                    detail=f"{remediation_result.detail}; retry did not fix it, "
                    f"escalated at {escalation.detail}",
                )
        else:
            # PR / issue handoffs to a human aren't verified synchronously
            # -- see verify.py's module docstring for why.
            verification_outcome = "pending_human_review"

        state.append_audit_entry(
            settings.state_dir,
            state.new_audit_entry(
                run_id=run.run_id,
                run_url=run.url,
                triage_category=triage_result.category,
                triage_confidence=triage_result.confidence,
                triage_method=triage_result.method,
                triage_reasoning=triage_result.reasoning,
                remediation_action=remediation_result.action,
                remediation_detail=remediation_result.detail,
                verification_outcome=verification_outcome,
            ),
        )
        state.mark_processed(settings.state_dir, run.run_id)

        outcomes.append(
            RunOutcome(
                run_id=run.run_id,
                triage=triage_result,
                remediation=remediation_result,
                verification_outcome=verification_outcome,
            )
        )

    return outcomes
