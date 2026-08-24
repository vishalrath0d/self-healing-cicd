"""Self-healing CI/CD agent.

Observer -> Triage -> Remediation -> Verification, operating for real
against GitHub Actions via the `gh` CLI (no mocked API, no synthetic
"pretend this ran"). See the root README for the full architecture and
why each stage exists.
"""
