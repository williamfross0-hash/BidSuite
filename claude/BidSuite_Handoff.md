# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15)

- **One chain only (Bill, 2026-12-14 and 2026-12-15):** Bill stopped the other chain ("Nine
  Django apps with contracts") on 2026-12-15 ("Stop the old chain"). This chain took over its
  PR #159 (B75c) and merged it.
- **Last blocks merged into main:** B75 complete (#158 to #160); B76a (#161), B76b (#162, main
  6546c7f).
- **B76 is complete with B76c** (certified payroll review, AT-E27; this note's branch, merged
  into main once lint-and-test is green, Bill's standing approval 2026-12-14).
- **Next block:** B77 (purchasing-system criteria map and report pack, 9.11, AT-P28). Its full
  prompt is at the end of this note.
- **Open, not yet a block:** 7.13 Pricing, the bid version of kind Change priced through 7.5 /
  7.5b with steps 6 and 7 approvals. No 12.4 test names it; fit it into a later block.
  B76b follow-up (TODO(design)): whether a supplier flagged for review (under_review) should
  fail release check 4 (vendor qualification); not wired. B76c follow-up (TODO(design)):
  whether an open payroll Exception or a payment withholding blocks package closeout; not
  wired.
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
You are coding block B77 – Purchasing-system criteria map and report pack – of BidSuite Web (repository williamfross0-hash/bidsuite). B76 (B76a, B76b, B76c) is merged or waiting. Size it first; split (B77a, B77b) if it exceeds about 6 files or 400 lines of new application code.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B76c, B76b, B76a, B53a (award and release records, po_release, SP1 report and its banner), B53c (bid reports: register_bid, Excel/PDF with the bid banner, logged), B75c (consent records), and the blocks that built the records the report pack lists: search BLOCKNOTES for "award record", "sole-source", "price reasonableness", "approval_record", "flowdown", "acceptance evidence", "SAM.gov", "FASCSA", "consent", "qualification", "supplier_rating", "Ncr".
2. If the B76c PR is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B77 from main (or use the branch your session is given, and name it in the PR).

Goal (12.4 B77; design 9.11; AT-P28): the company can show how BidSuite's purchasing records support a purchasing-system review. The Contracts Lead enters each criterion of the system clause (DFARS 252.244-7001(c)) with its citation and baseline (the design does not restate the criteria: seed none; the citation, the $50 million review figure and the company's expected sales stay Not verified / Unknown, as 9.11 says). Each criterion is mapped to the BidSuite records and reports that support it, or to a company policy outside BidSuite; a criterion with neither is listed as a gap with an owner. A report pack for a date range collects award records with competition and price-reasonableness basis, sole-source justifications, approvals within authority, flowdowns with acceptance evidence, SAM.gov, FASCSA and consent records, vendor qualifications, supplier ratings and NCRs. Read the AT-P28 row first (docs/design/sections/11.3_AT-P.md).
Done when: AT-P28 passes as a named test (test_at_p28_purchasing_system_report); the B53a, B53c, B75c, B76a, B76b and B76c tests still pass.
Allowed folders: app/purchasing, tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Read app/estimating and app/core (reports, regulatory checks, designations, approval records) but do not change them; if a change there is needed (for example a company-level table outside purchasing, or a page URL include), stop that part and mark TODO(design).
Design text: read only docs/design/sections/9.11.md, 11.3_AT-P.md (AT-P28), 4A.md (Contracts Lead) and 7.9b.md (report rules) as needed (use INDEX.md). Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py. If a contract change is needed, stop that part, mark TODO(design) and propose the small contract block instead (CLAUDE.md section 4).
Questions: do not stop to ask. Where the design is silent (for example whether the criteria map is company-wide or per bid, the record kinds a criterion may map to, the report pack's format) take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check; BLOCKNOTES entry of 15 lines or fewer ending "Next: B78"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the B78 full prompt: AI tasks EST-18 to EST-22 and EST-24; read its 12.4 row in docs/design/sections/12.4.md and the sections and test rows it names to write it); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (35 to 50 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern (tests/test_b52b_release.py, tests/test_b73a_thresholds.py). Report the PR number, head SHA, CI result, every TODO(design) choice, and the B78 full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
