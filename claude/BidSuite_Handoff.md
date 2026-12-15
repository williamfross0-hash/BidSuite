# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15)

- **One chain only from now on (Bill, 2026-12-14):** two chains ran in parallel today. Bill
  stopped the other one ("Nine Django apps with contracts") and this chain took over. Its
  duplicate B74a, PR #153, is closed.
- **Last block merged into main:** B75b (PR #157, merge commit 068cf29). B74a (#154), B74b
  (#155) and B75a (#156) are in main too.
- **Built and waiting to merge, in this order:** B74c, PR #158 (branch
  `claude/bidsuite-block-b74b-s81apj`: retention end date, change notices, file purge), then
  B75c, PR #159 (`block/B75c`: package terms, check 14, ERP payment obligations; built by the
  stopped chain, taken over on Bill's word 2026-12-15; B74c is merged into this branch).
- **Next block:** B75d, AI task PUR-07 Terms comparison. Its full prompt is at the end of this
  note. B76 follows (12.4).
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
You are coding block B75d – AI task PUR-07 Terms comparison – of BidSuite Web (repository williamfross0-hash/bidsuite). Size it first; split if it exceeds about 6 files or 400 lines of new application code.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B75c (package terms, check 14), B74b (EST-17 pattern: app/ai/changetask.py), B52c (PUR-06 package-level offer: app/ai/awarddraft.py).
2. B75c's PR is merged into main by the orchestrating session after its lint-and-test check is green; do not merge anything. If it is not yet in main, branch from block/B75c and say so.
3. Create branch block/B75d from main (the name is explicitly authorised).

Goal (7.8 PUR-07, 9.8a, 10.2a): PUR-07 Terms comparison proposes, for one package, the differences between the package's terms and the prime's terms (the 12 TermsItem rows of app/purchasing/packageterms.py) with citations; the Contracts Lead accepts each row in the Review panel; an accepted row is written through packageterms.set_item with source "PUR-07" (result Match/Different/Not applicable/Unknown, values, citations). The model never sets a status, an approval or a price, and never approves a difference (packageterms.approve stays the Contracts Lead's own button). Offer, not a call (as PUR-06): packageterms.record_terms or a package-terms button offers PUR-07 once per package. No supplier quote is sent (one supplier's data only, 5.5).
Done when: a PUR-07 test (template passes the harness, proposals land only as TermsItem rows with source PUR-07, never approve; the offer is one per package; AT-P23's PUR-07 half) passes; B75c, B74b, B52c tests still pass.
Allowed folders: app/ai (the PUR-07 template, task, schema in app/ai/schemas/purchasing.py, apps.py registration), app/purchasing only to add a source/citations argument to packageterms.set_item (TermsItem has a source column; a citations column needs a migration: smallest option, name it in the plan), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md.
Design text: read only docs/design/sections/7.8.md (PUR-07), 9.8a.md, 10.2a.md (template rules), 10.4.md if needed. Use INDEX.md for others. Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py.
Questions: do not stop to ask. Where the design is silent take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR. The project owner has delegated approval authority for this build; do not wait for plan approval.
Deliver as in B75c: ruff check, ruff format, mypy as in .github/workflows/ci.yml, BLOCKNOTES entry of 15 lines or fewer ending "Next: B76"; update claude/BidSuite_Handoff.md; push; open a PR into main with gh api REST (GraphQL and gh pr are refused here); wait for lint-and-test (35 to 50 minutes; read the job log if it fails and fix on the branch; re-run once only for network refusals); end with the next block's full prompt in a code block, with PR number, head SHA and CI result. The next block is B76 per docs/design/sections/12.4.md (supplier quality and ratings; Quality Reviewer; certified payroll review; 9.9, 9.10, 9.7, 4A; AT-SQA1, AT-SQA2, AT-E27).
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
