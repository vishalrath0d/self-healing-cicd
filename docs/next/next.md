- ~~write the full README~~ **Done (2026-08-24):** architecture diagram, two-stage
  triage design, allow-list design, quick start, the real verified end-to-end
  run (all 3 paths, live, with real links to the PR/issues it created), known
  limitations (including the local-branch-checkout side effect found while
  verifying).
- ~~add CI that runs pytest on push~~ **Done:** `.github/workflows/test.yml`, actionlint-clean.
- write docs/concepts/ (why two-stage triage, why the allow-list design, state/idempotency) -- some of this is currently folded into the README instead; split out if the README gets too long
- consider: verify open_dependency_pr's own PR by watching its CI checks too, not just retry_workflow
- consider: multi-repo/multi-workflow support (currently single Settings.repo/workflow_file)
- any other improvements
