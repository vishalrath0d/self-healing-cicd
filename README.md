# Self-healing CI/CD — an AIOps remediation agent

A small agent that watches a real GitHub Actions pipeline, reads a real failed
run's logs, decides what kind of failure it is, and takes one of a short,
explicit list of allowed actions — retry, open a dependency-fix PR, or escalate
to a human — then verifies whether that action actually worked. Everything in
this repo runs against the real GitHub Actions API via the `gh` CLI; nothing
is mocked or simulated in the code path the agent actually runs.

_(README in progress — architecture, the real verified end-to-end run, and
honesty notes are being written up now. See `docs/next/next.md`.)_
