# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15)

- **One chain only (Bill, 2026-12-14 and 2026-12-15):** Bill stopped the other chain ("Nine
  Django apps with contracts") on 2026-12-15 ("Stop the old chain"). This chain took over its
  PR #159 (B75c) and merged it.
- **Last blocks merged into main:** B75 complete (#158 to #160); B76a (#161, main b13c0d3).
- **B76 is split in three:** B76a quarantine, NCRs, dispositions, Quality Reviewer (AT-SQA1,
  merged); B76b supplier corrective action requests and the supplier rating at package close
  (AT-SQA2, this note's branch, merged into main once lint-and-test is green, Bill's standing
  approval 2026-12-14); B76c certified payroll review (AT-E27).
- **Next block:** B76c. Its full prompt is at the end of this note. Then B77
  (purchasing-system criteria map and report pack, 9.11, AT-P28).
- **Open, not yet a block:** 7.13 Pricing, the bid version of kind Change priced through 7.5 /
  7.5b with steps 6 and 7 approvals. No 12.4 test names it; fit it into a later block.
  B76b follow-up (TODO(design)): whether a supplier flagged for review (under_review) should
  fail release check 4 (vendor qualification); not wired.
- **GitHub budget (Bill, 2026-12-14):** stop when the GitHub Actions budget is reached. If a
  run does not start or fails for a spending limit or billing, stop, push, update this note
  and report; do not retry.
- **Other open PR:** #109 (`link/bid-takeoff-page`), a two-file follow-up to B39c. Not a block;
  Bill decides when to merge it.
- **Old `block/*` branches** from B01a to B84c show as unmerged only because main's early
  history was rewritten; their content is in main. They need no action.

## CI (lint-and-test)

- Main is green. From 2026-12-03 to 2026-12-13 about 25 runs failed on the first try and
  passed when re-run. The causes and the fix are in the BLOCKNOTES entry
  "CI fix (2026-12-14, not a design block)".
- Known hazard (found 2026-12-15 on PR #158): a run whose tests cross midnight UTC fails about
  20 release tests. tests/test_b52b_release.py and tests/test_b73a_thresholds.py take TODAY
  once at import, while saved settings and checks are stamped with the date at write time,
  so after midnight the SAM.gov window "is not yet in effect" (check 3: company setting
  missing) and threshold checks lose checked_date. Not caused by a block's code: push again
  (or re-run once) after midnight. A lasting fix (TODAY per test) is an open follow-up.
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
You are coding block B76c – Certified payroll review – of BidSuite Web (repository williamfross0-hash/bidsuite). It is the third and last part of B76 (B76a quarantine/NCR/dispositions and B76b corrective actions/supplier rating are merged or waiting). Size it first; split again if it exceeds about 6 files or 400 lines of new application code.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B76b, B76a, B53b1/B53b2 (closeout: CertifiedPayroll, CloseoutNeed, add_payroll, receive_payroll, problems, close_package), B59b (7.4d wage decisions), B58a (regulatory_check, regulatory.add_check), and the purchasing Exception blocks (search BLOCKNOTES for "PurchasingException" and "exceptions.py").
2. If the B76b PR is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B76c from main (or use the branch your session is given, and name it in the PR).

Goal (12.4 B76; design 9.9 last paragraph, 7.4d, 4A; AT-E27): certified payrolls are reviewed, not just received. Each weekly payroll (B53b1 CertifiedPayroll, Received) gets a review record: every worker's classification mapped to the governing wage decision (7.4d, the bid's wage decision rows from B59b); the rate and fringe at or above the decision (Tracked; an Unknown rate or fringe is never "at or above"); apprentice or trainee entries only with the program evidence the contract requires, each a regulatory_check (Not verified until a person verifies it); and the payroll signed (recorded as a fact with its evidence; BidSuite never signs). A failed line raises a purchasing Exception (PurchasingException) to the subcontractor with a due date, and the Contracts Lead records whether payment is withheld (Contracts Lead only, with a reason). closeout.problems() blocks closing a package whose final certified payroll is required until the final payroll is received and reviewed. Read the AT-E27 row first (docs/design/sections/11.3_AT-E.md).
Done when: AT-E27 passes as a named test (test_at_e27_certified_payroll_review); the B53b, B53b2, B76a, B76b, B59b and B58a tests still pass.
Allowed folders: app/purchasing, tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Read app/estimating (wage decisions, regulatory checks) but do not change it; if a change there is needed, stop that part and mark TODO(design).
Design text: read only docs/design/sections/9.9.md, 7.4d.md, 4A.md (Contracts Lead), 11.3_AT-E.md (AT-E27) and the 9.2a/9.2b Exceptions parts you need (use INDEX.md). Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py. If a contract change is needed, stop that part, mark TODO(design) and propose the small contract block instead (CLAUDE.md section 4).
Questions: do not stop to ask. Where the design is silent take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check; BLOCKNOTES entry of 15 lines or fewer ending "Next: B77"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the B77 full prompt: the purchasing-system criteria map and report pack, design 9.11, AT-P28; read 9.11 and the AT-P28 row to write it); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (35 to 50 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern (tests/test_b52b_release.py, tests/test_b73a_thresholds.py). Report the PR number, head SHA, CI result, every TODO(design) choice, and the B77 full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
