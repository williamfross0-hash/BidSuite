# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15)

- **One chain only (Bill, 2026-12-14 and 2026-12-15):** Bill stopped the other chain ("Nine
  Django apps with contracts") on 2026-12-15 ("Stop the old chain"). This chain took over its
  PR #159 (B75c) and merged it.
- **Last blocks merged into main:** B74c (#158), B75c (#159) and B75d (#160); main head before
  B76a was 18bfb78. B75 is complete.
- **B76 is split in three** (about 1,000 lines in all): B76a quarantine, NCRs, dispositions and
  the Quality Reviewer (AT-SQA1, this note's branch); B76b supplier corrective action requests
  and the supplier rating at package close (AT-SQA2); B76c certified payroll review (AT-E27).
  The B76a PR merges into main once lint-and-test is green (Bill's standing approval,
  2026-12-14).
- **Next block:** B76b. Its full prompt is at the end of this note. Then B76c, then B77
  (purchasing-system criteria map and report pack, 9.11, AT-P28).
- **Open, not yet a block:** 7.13 Pricing, the bid version of kind Change priced through 7.5 /
  7.5b with steps 6 and 7 approvals. No 12.4 test names it; fit it into a later block.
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
You are coding block B76b – Supplier corrective action requests and supplier rating – of BidSuite Web (repository williamfross0-hash/bidsuite). It is the second of three parts of B76 (B76a quarantine/NCR/dispositions is merged or waiting; B76c certified payroll review, AT-E27, comes after). Size it first; split again if it exceeds about 6 files or 400 lines of new application code.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B76a, B53b1/B53b2 (closeout, close_package), B52a (9.7 qualification records, VendorQualification), B75c, and the 4D.3 company Defaults page blocks as needed (search BLOCKNOTES for "Defaults page" and "Protected setting").
2. If the B76a PR is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B76b from main (or use the branch your session is given, and name it in the PR).

Goal (12.4 B76; design 9.10, 9.7, 4A; AT-SQA2): (a) the supplier corrective action request: issued from an NCR (B76a quality.Ncr) with a due date, the supplier's response and a verification record; the Quality Reviewer approves corrective actions (4A); (b) the supplier rating, calculated in code when a package closes (closeout.close_package): quality (NCRs against lines received), delivery (receipts against promised dates) and documentation (certificates and reports complete); a rating below the company threshold (Unknown until set) flags the vendor's qualification (9.7) for review. Read the AT-SQA2 row first. The threshold is a company setting read from the Defaults page (4D.3), never hard-coded; check Appendix B (docs/design/sections, see INDEX.md) for whether it is listed and whether it is a Setting or a Protected setting; if it is not listed, take the smallest option, mark TODO(design). Ratings are Tracked values: a part that cannot be worked out is Unknown, never 0 (5.1); a rating that is Unknown is not "below the threshold".
Done when: AT-SQA2 passes as a named test (test_at_sqa2_supplier_rating); the B76a, B53b, B53b2, B52a and B75c tests still pass.
Allowed folders: app/purchasing, app/core only for registering the rating threshold setting on the Defaults page (name the file in the plan), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md.
Design text: read only docs/design/sections/9.10.md, 9.7.md, 4A.md (Quality Reviewer), 11.3_AT-SQA.md (AT-SQA2), 4D.3 and the Appendix B rows you need (use INDEX.md). Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py. If a contract change is needed, stop that part, mark TODO(design) and propose the small contract block instead (CLAUDE.md section 4).
Questions: do not stop to ask. Where the design is silent take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check; BLOCKNOTES entry of 15 lines or fewer ending "Next: B76c"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the B76c full prompt: certified payroll review per 9.9's last paragraph, each weekly payroll's review record mapping classifications to the governing wage decision 7.4d, rate and fringe at or above it, apprentice entries with program evidence as a regulatory_check, payroll signed, a failed line raises a purchasing Exception to the subcontractor with a due date, the Contracts Lead records whether payment is withheld, and closeout.problems() blocks closing until the final payroll is received and reviewed; AT-E27); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (35 to 50 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern (tests/test_b52b_release.py, tests/test_b73a_thresholds.py). Report the PR number, head SHA, CI result, every TODO(design) choice, and the B76c full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
