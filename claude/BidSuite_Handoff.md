# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-14)

- **Last block merged into main:** B74a (PR #154, merge commit 7349a8e).
- **Built and waiting to merge:** B74b (`block/B74b`): EST-17 Change impact, contract-change
  effects, the change-order link and release rule, at-risk approval and flowdown re-review
  (AT-CC2). Its BLOCKNOTES entry "B74b" ends "Next: B75".
- **Next block:** B75, purchasing release additions (AT-P21, AT-P23 to AT-P27). Expect a
  split before coding. Its full prompt is at the end of this note.
- **Other open PR:** #109 (`link/bid-takeoff-page`), a two-file follow-up to B39c that
  links the bid page to its Takeoff page. Its check passed on 2026-12-10 and it merges
  cleanly into main as of 2026-12-14. It is not a block; Bill decides when to merge it.
- **Old `block/*` branches** from B01a to B84c show as unmerged only because main's early
  history was rewritten; their content is in main (each has a BLOCKNOTES entry). They are
  not open PRs and need no action.

## CI (lint-and-test)

- Main is green. From 2026-12-03 to 2026-12-13 about 25 runs failed on the first try and
  passed when re-run. The causes and the fix are in the BLOCKNOTES entry
  "CI fix (2026-12-14, not a design block)".
- A full run takes about 35 to 50 minutes (container tests build and install SAMPLE hosts).
- If a run still fails, read the job log before re-running. Re-run once only when the
  failure is a network refusal (Docker Hub, Ubuntu mirror, ghcr.io); otherwise fix it.

## How each block session works

1. Read `CLAUDE.md`, this note and the BLOCKNOTES entries the prompt names.
2. Merge the previous block's PR into main with a merge commit, titled
   "Merge block/<ID> (PR #<n>): <PR title>", once its lint-and-test check is green.
   If BLOCKNOTES.md conflicts, keep both entries in order. If its check failed, fix it on
   that block branch first.
3. Create `block/<ID>` from main and build only that block, in its allowed folders.
4. Run what CI runs: `uv run ruff check .`, `uv run ruff format --check .`,
   `uv run mypy app tests manage.py deploy/release_manifest.py`, the block's tests and the
   tests of the blocks it touches. Docker may be missing or rate-limited in a session: say so
   and leave the container tests to CI.
5. Write the BLOCKNOTES entry (15 lines or fewer, ending "Next: <block>").
6. Update this note on the block branch: "Where the build stands" and the next block's full
   prompt.
7. Push, open a PR into main (repository PR format), and wait for lint-and-test.
8. End the report with the next block's full prompt in a code block.

## Standing decisions

- Do not invent facts. Anything not confirmed is "Unknown" or "Not verified".
- SAMPLE data only. No bid data, customer documents, CUI, FCI or keys in the repository,
  fixtures, logs or AI sessions.
- One block per session (design 12.1 rule 1). A block over about 6 files or 400 lines of
  new code is split (B74a, B74b ...) before coding; the session builds the first part and
  writes the prompt for the next.
- Questions mid-block (Bill, 2026-12-14): the session does not stop to ask. When the design
  is silent, or the work needs a file outside the block's allowed folders, it takes the
  smallest option that fits the design, marks `TODO(design)` and lists it in its
  BLOCKNOTES entry and the PR.
- Every block ends in a PR that a person reviews. The installer, sign-in and rules-engine
  blocks need a second reviewer.

## Next block prompt

```
You are coding block B75 – Purchasing release additions – of BidSuite Web (repository williamfross0-hash/bidsuite). B75 is large: size it first and, if it exceeds about 6 files or 400 lines of new application code, split before coding (B75a, B75b ...), build the first part and write the prompt for the rest.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md.
2. B74b's PR is merged into main by the orchestrating session after its lint-and-test check is green; do not merge anything. If it is not yet in main, branch from block/B74b instead and say so.
3. Create branch block/B75 from main (the branch name is explicitly authorised; use block/B75a for a first part).

Goal (docs/design/sections/12.4.md row B75): consent to subcontract and advance notification (release check 12), package and payment terms with PUR-07 Terms comparison (9.8a; release check 14), the Ethics concern route (5.6), the SAM.gov re-check setting (4D.3; check 3 already says "company setting missing" until set), at-risk purchases (9.1: items, amount cap, reason, cancellation and restocking exposure, a T9 risk row, approved by the Authorized Official and the Pricing Approver when the cap is above the company tier; the provisional package is the only exception to gate G-14 and passes the 9.8 checklist with checks 1 and 2 "Not applicable - at risk"), and FASCSA search record (check 15, 9.4). Checks 12, 14 and 15 are person-confirmed in B52b until these records exist; B75 replaces that with computed results. B74b's changeimpact.approve_at_risk (change-order release at risk) is a separate rule and stays.
Done when: AT-P21 and AT-P23 to AT-P27 pass, and the B52b, B53b2 and B74b tests still pass.
Depends on: B52, B28, B60, B73 (and B74b).
Allowed folders: app/purchasing, app/ai (PUR-07 template and schema), app/core only where the design names a company setting (4D.3), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Name in the plan any other file you change.
Design text: read only these files in docs/design/sections/: 9.1.md, 9.8.md, 9.8a.md, 5.6.md, 4D.3.md (the SAM.gov setting and tiers), 7.8.md (row PUR-07), 10.2a.md, 11.3_AT-P.md (the named tests). Use INDEX.md for others. Never open SDD_v10.1.md.
Contracts you must use unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py.
Notes from earlier blocks: BLOCKNOTES entries B52a, B52b, B52c, B53b2, B46c2, B49b (template, schema, task and offer pattern), B74b.
Questions: do not stop to ask. Where the design is silent, take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR.
Deliver: new files in full, migrations if models change, pytest tests, ruff check, ruff format and mypy clean as in .github/workflows/ci.yml, and a BLOCKNOTES entry of 15 lines or fewer ending "Next: <block>".
Finish: update claude/BidSuite_Handoff.md, push, open a PR into main (gh api REST; GraphQL and gh pr are refused here), wait for lint-and-test (35 to 50 minutes; read the job log if it fails and fix on the branch; re-run once only for network refusals). End your report with the next block's full prompt in a code block, and state the PR number, head SHA and CI result.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
