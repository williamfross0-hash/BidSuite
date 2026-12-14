# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-14)

- **Last block merged into main:** B74b (PR #155, merge commit f5a7c27).
- **Built and waiting to merge:** B75a (`block/B75a`): consent to subcontract (release check 12),
  the Ethics concern route (5.6) and the AT-P26 gate test. Its BLOCKNOTES entry "B75a" ends
  "Next: B75b".
- **B75 is split:** B75a (this), B75b at-risk purchases (9.1, AT-P27, G-14 exception), B75c
  package and payment terms with PUR-07 and check 14 (9.8a, AT-P23, AT-P24). The SAM.gov
  re-check setting and the FASCSA search record (check 15) were already built (B15c6a, B73c).
- **Next block:** B75b. Its full prompt is at the end of this note.
- **Other open PR:** #109 (`link/bid-takeoff-page`), a two-file follow-up to B39c. Not a block;
  Bill decides when to merge it.
- **Old `block/*` branches** from B01a to B84c show as unmerged only because main's early
  history was rewritten; their content is in main. They need no action.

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
You are coding block B75b – At-risk purchases – of BidSuite Web (repository williamfross0-hash/bidsuite). Size it first; split if it exceeds about 6 files or 400 lines of new application code.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B75a, B74b (changeimpact.approve_at_risk is a separate rule and stays), B52b, B53a, B52a.
2. B75a's PR is merged into main by the orchestrating session after its lint-and-test check is green; do not merge anything. If it is not yet in main, branch from block/B75a and say so.
3. Create branch block/B75b from main (the name is explicitly authorised).

Goal (9.1 "Two kinds of early purchase", gate G-14, AT-P27): an at-risk purchase request before the award setup is accepted: items, an amount cap, the reason, the cancellation and restocking exposure, and a T9 risk row; approved by the Authorized Official (and the Pricing Approver when the cap is above the company tier). An approved request creates a provisional package, the only exception to gate G-14; it passes the 9.8 checklist with checks 1 and 2 "Not applicable - at risk" and releases only within its cap. When the award setup is accepted the package converts to a normal one and check 1 is run; if the award does not come, it is closed with the cancellation cost recorded.
Done when: AT-P27 passes; B52b, B53a, B53b2, B74b and B75a tests still pass.
Allowed folders: app/purchasing, app/estimating only where G-14 / the T9 risk row must be read (name any such file in the plan), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md.
Design text: read only docs/design/sections/9.1.md, 9.8.md, 4D.5.md (G-14), 7.12.md (award setup), 5.3.md (PO row), 11.3_AT-P.md (AT-P27). Use INDEX.md for others. Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py.
Questions: do not stop to ask. Where the design is silent take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR.
Deliver, finish and report as in B75a: ruff check, ruff format, mypy as in .github/workflows/ci.yml, BLOCKNOTES entry of 15 lines or fewer ending "Next: B75c"; update claude/BidSuite_Handoff.md; push; open a PR into main with gh api REST; wait for lint-and-test; end with the next block's full prompt (B75c: package terms and payment terms, PUR-07, check 14, ERP payment obligations; AT-P23, AT-P24) in a code block, with PR number, head SHA and CI result.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
