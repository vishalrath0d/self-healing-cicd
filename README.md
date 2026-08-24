# Self-healing CI/CD — an AIOps remediation agent

A small agent that watches a real GitHub Actions pipeline, reads a real failed
run's logs, decides what kind of failure it is, and takes one of a short,
explicit list of allowed actions — retry, open a dependency-fix PR, or escalate
to a human — then verifies whether that action actually worked. Everything in
this repo runs against the real GitHub Actions API via the `gh` CLI; nothing
in the code path the agent actually runs is mocked or simulated.

This is deliberately narrow in scope: one pipeline, three failure categories,
three remediation actions. The point isn't breadth, it's that every piece of
the loop — detect, classify, act, verify — is real and independently checkable,
which is a different (and harder) bar than a slide describing the same idea.

### Contents
- [Why this exists](#why-this-exists)
- [Architecture](#architecture)
- [The two-stage triage design](#the-two-stage-triage-design)
- [The remediation allow-list](#the-remediation-allow-list)
- [Quick start](#quick-start)
- [Verified: a real end-to-end run](#verified-a-real-end-to-end-run)
- [Known limitations](#known-limitations--honesty-notes)

## Why this exists

Most "AI-driven CI/CD healing" write-ups describe the idea and stop: an
Observer watches for failures, a Triage Agent reads logs with an LLM, a
Remediation Toolkit applies pre-approved fixes, Verification re-runs before
declaring victory. The idea is good. This project builds the actual loop
against a real pipeline instead of describing it — including the parts that
only show up once you run it for real, like a retried flaky test failing
*again* and needing a second, different kind of action.

## Architecture

```mermaid
flowchart TB
    subgraph Managed["Managed pipeline (this repo's own GitHub Actions)"]
        Demo["demo-pipeline.yml\nworkflow_dispatch(failure_mode)"]
        App["demo_app/main.py\n3 real injectable failure modes"]
    end

    subgraph Agent["agent/ -- the self-healing loop"]
        Observer["Observer\ngh run list / gh run view --log-failed"]
        Triage["Triage\nfast regex pass -> LLM escalation\nfor genuinely ambiguous cases"]
        Remediation["Remediation\nshort, explicit allow-list"]
        Verify["Verify\npoll the retried run for a real outcome"]
    end

    GH["Real GitHub Actions API\n(via the gh CLI)"]

    Demo --> App
    Demo -->|"real run, real logs"| GH
    Observer -->|"gh run list --status failure"| GH
    Observer -->|"gh run view --log-failed"| GH
    Observer --> Triage
    Triage -->|"category, confidence, evidence"| Remediation
    Remediation -->|"retry_workflow"| GH
    Remediation -->|"open_dependency_pr"| GH
    Remediation -->|"open_escalation_issue"| GH
    Remediation -->|"only after retry_workflow"| Verify
    Verify -->|"poll status/conclusion"| GH
    Verify -->|"if still failing"| Remediation
```

**The loop, in order:** a failed run of `demo-pipeline.yml` appears in
`gh run list`. Observer pulls its `--log-failed` output. Triage classifies it
into `flaky_test` / `missing_dependency` / `bad_config` / `unknown`.
Remediation maps that category to exactly one real action. If the action was
a retry, Verify polls the same run until it completes and checks whether it
actually passed this time — if it didn't, Remediation escalates to a human
instead of retrying again or silently giving up (see
["Verified"](#verified-a-real-end-to-end-run) below for this happening for
real, live).

## The two-stage triage design

`agent/triage.py` doesn't send every log straight to an LLM. It mirrors the
same "cheap deterministic check first, model only for what's actually
ambiguous" split used in `ai-ml-llm-ops`'s guardrails/online-eval design,
applied here to log triage instead of chat moderation:

1. **`fast_classify()`** — regex against known failure signatures. Free,
   instant, and correctly confident for the shapes this project actually
   produces: a real `ModuleNotFoundError`, a real "required config missing"
   `RuntimeError`, this project's own flaky test's own evidence string. Most
   real CI failures genuinely are one of a small number of recurring shapes —
   burning an LLM call on every single one is wasteful when a regex already
   knows the answer.

2. **`llm_classify()`** — only reached when the fast pass isn't confident
   (below `FAST_CONFIDENCE_THRESHOLD = 0.8`). A bare `AssertionError` with no
   corroborating evidence is genuinely ambiguous — it could be a real
   regression or a flaky test, and telling those apart from the log text
   alone needs actual judgment. If no `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` /
   `GEMINI_API_KEY` is set, this stage doesn't guess: it returns `unknown`
   with confidence `0.0` and lets remediation route to a human. Free-by-default
   the same way `ai-ml-llm-ops` is — the difference is this project's honest
   answer to "no LLM key configured" is *escalate everything ambiguous*,
   not *pretend an offline model can do the job just as well*.

`tests/fixtures/` has one log per case, including the genuinely ambiguous one
(`ambiguous_assertion.log` — a real-looking assertion with no flaky-specific
evidence) and one that matches nothing (`truly_unknown.log` — an OOM-killed
build step) — `tests/test_triage.py` asserts the fast pass gets low
confidence or `None` on both, exactly as designed.

## The remediation allow-list

`agent/remediation.py`'s entire behavior is one dict:

| Category | Action | What it actually does |
|---|---|---|
| `flaky_test` | `retry_workflow` | `gh run rerun --failed` on the same run |
| `missing_dependency` | `open_dependency_pr` | New branch, appends the missing module to `demo_app/requirements.txt`, opens a PR — never merges it |
| `bad_config` | `open_escalation_issue` | Opens an issue, makes no code change |
| `unknown` | `open_escalation_issue` | Opens an issue, makes no code change |

This is the actual security point from the self-healing-CI/CD research this
project is based on: *"ensure the AI agent has limited, specific write access
to the repository... rather than unrestricted admin rights."* The model (or
the regex) only ever picks a *category* — `remediation.py` decides what a
category is allowed to do, and nothing in this project lets model output
become a shell command. `tests/test_remediation.py` proves this directly:
every test asserts a category's dispatch call reaches *only* its one mapped
`gh`/`git` call, never another.

`bad_config` and `unknown` both escalate rather than auto-fix — deliberately.
A missing or blank secret/config value is almost never safely fixable by an
agent, because the agent only knows a value is *missing*, not what the
*correct* value is. The safe action is telling a human, not guessing.

**One more policy, found by actually running this, not designed up front:**
a single `retry_workflow` isn't guaranteed to fix a flaky test — see
["Verified"](#verified-a-real-end-to-end-run) below, where a live retry
failed again. `agent/orchestrator.py` checks the retry's own outcome and, if
it's still failing, calls `remediation.escalate_after_failed_retry()` — one
automatic retry is attempted, not an unbounded loop, and a still-failing run
always ends up in front of a human rather than looping forever or going
silent.

## Quick start

Requires the `gh` CLI, authenticated (`gh auth login`) with push access to
whatever repo you point it at — this agent mutates a real repo (opens real
PRs/issues, reruns real workflows), so don't point it at anything you don't
own.

```bash
git clone https://github.com/vishalrath0d/self-healing-cicd
cd self-healing-cicd
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# Produce a real failure to triage:
.venv/bin/python -m agent.cli --repo YOUR_OWNER/self-healing-cicd \
    trigger-failure --mode missing_dependency

# Wait for it to fail (gh run list --repo YOUR_OWNER/self-healing-cicd),
# then process it:
.venv/bin/python -m agent.cli --repo YOUR_OWNER/self-healing-cicd run-once
```

`--mode` accepts `none` / `flaky_test` / `missing_dependency` / `bad_config`.
`watch --interval 30` polls continuously instead of processing once.

Set `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` to enable the
LLM escalation stage for genuinely ambiguous failures — entirely optional,
see [the triage design](#the-two-stage-triage-design) above for what happens
with none set.

```bash
.venv/bin/python -m pytest tests/ -v   # 23 tests, all offline, no LLM key needed
```

## Verified: a real end-to-end run

All three remediation paths were run for real against this repo's own live
GitHub Actions, not simulated:

- **`flaky_test`** — triggered run
  [`32711446409`](https://github.com/vishalrath0d/self-healing-cicd/actions/runs/32711446409),
  triaged `flaky_test` (confidence 0.95, fast path), retried via
  `gh run rerun --failed`. The retry **also failed** — a real, honest
  consequence of this failure mode's actual ~80% per-attempt failure rate,
  not a bug — which triggered the escalate-after-failed-retry policy and
  opened [issue #2](https://github.com/vishalrath0d/self-healing-cicd/issues/2).
- **`missing_dependency`** — triggered run
  [`32711685310`](https://github.com/vishalrath0d/self-healing-cicd/actions/runs/32711685310),
  triaged `missing_dependency` (confidence 0.95, fast path, correctly
  extracted the module name from a real `ModuleNotFoundError`), opened a real
  PR: [#1](https://github.com/vishalrath0d/self-healing-cicd/pull/1) — actual
  new branch, actual commit, actual `demo_app/requirements.txt` diff.
- **`bad_config`** — triggered run
  [`32711822268`](https://github.com/vishalrath0d/self-healing-cicd/actions/runs/32711822268),
  triaged `bad_config` (confidence 0.90, fast path), escalated directly with
  no auto-fix attempted:
  [issue #3](https://github.com/vishalrath0d/self-healing-cicd/issues/3).

All three ran with zero LLM provider key set — every triage decision above
came from the regex fast pass, which is exactly the case this project's
design expects to be the common one. The PR and both issues are left open in
the repo as the actual evidence, not screenshots.

**A real bug this project's own CI caught on its first run**: `test.yml`'s
bare `pytest tests/ -v` failed with `ModuleNotFoundError: No module named
'agent'` ([run `32713053877`](https://github.com/vishalrath0d/self-healing-cicd/actions/runs/32713053877)) —
it had only ever been run locally as `python -m pytest`, which implicitly
adds the working directory to `sys.path`; bare `pytest` doesn't. Fixed with
`pyproject.toml`'s `[tool.pytest.ini_options] pythonpath = ["."]`, reproduced
the failure locally with a bare `pytest` invocation first, confirmed the fix,
then verified the real CI run went green
([run `32713171312`](https://github.com/vishalrath0d/self-healing-cicd/actions/runs/32713171312)).

## Known limitations / honesty notes

- **Single-repo, single-workflow scope.** `agent/config.py`'s `Settings` takes
  one `repo` and one `workflow_file` — this project proves the loop works,
  it doesn't (yet) fan out across many repos/workflows.
- **`open_dependency_pr` runs `git checkout -B` in the agent's own working
  directory.** Confirmed live: after opening PR #1, the local clone was left
  checked out on the new `agent/pin-...` branch, not `main` — a real side
  effect of running the agent from inside the same clone it's remediating.
  Fine for this portfolio demo (a human runs `git checkout main` afterward,
  as was done here); a production deployment would run the agent from a
  dedicated, disposable clone instead.
- **State is local, per-machine JSON** (`state/processed_runs.json`,
  `state/audit_log.jsonl`, both gitignored) — fine for one agent process
  against one repo, not designed for multiple concurrent agent instances.
- **The regex fast pass is intentionally narrow.** It's tuned to this
  project's own three injected failure modes, not a general-purpose log
  classifier — the honest claim is "cheap pre-filter for known shapes, LLM
  for the rest," not "regex solves log triage in general."
- **One retry, not a backoff schedule.** `escalate_after_failed_retry` fires
  after exactly one failed retry attempt — no exponential backoff, no
  retry budget. Matches the source design ("retry... if it fails
  persistently, flag it and move on") but is a simpler version of it.
