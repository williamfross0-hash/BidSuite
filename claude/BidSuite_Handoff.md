# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-14, evening)

- **One chain only from now on (Bill, 2026-12-14):** two chains ran in parallel today. Bill
  stopped the other one ("Nine Django apps with contracts") and this chain took over. Its
  duplicate B74a, PR #153, is closed.
- **Last block merged into main:** B75b (PR #157, merge commit 068cf29). B74a (#154), B74b
  (#155) and B75a (#156) are in main too.
- **Built and waiting to merge:** B74c, PR #158 (branch `claude/bidsuite-block-b74b-s81apj`): contract-change
  follow-ups: B8 retention end date, change notices in the daily deadline command, file
  purge (carried over from #153). BLOCKNOTES entry "B74c".
- **Next block:** B75c, package and payment terms, PUR-07 and check 14 (AT-P23, AT-P24). Its
  full prompt is at the end of this note. After B75: B76 (12.4).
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
You are coding block B75c – Package terms and payment terms – of BidSuite Web (repository williamfross0-hash/bidsuite). Size it first; split if it exceeds about 6 files or 400 lines of new application code.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B75b, B75a, B74c, B52b (release checks; check 14 is person-confirmed until built), B53b2 (change orders and ERP payment fields), B74b, B15c5b/B73c as needed.
2. Merge B74c (PR #158, branch claude/bidsuite-block-b74b-s81apj) into main once its lint-and-test check is green, with a merge commit titled "Merge claude/bidsuite-block-b74b-s81apj (PR #158): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note, push, and report that the budget was reached.
3. Create branch block/B75c from main (or use the branch your session is given, and name it in the PR).

Goal (9.8a, release check 14, AT-P23, AT-P24; AI task PUR-07 per 7.8, 10.2a): package terms are compared with the prime's terms; each material difference (for example indemnity, liquidated damages) needs the Contracts Lead's approval with a reason and a T9 risk row, and check 14 fails until then. Sub payment terms that conflict with the prime's payment clauses are flagged. The payment obligations reach the ERP export (4B) with package and line IDs. PUR-07 Terms comparison proposes the differences with citations; a person (the Contracts Lead) accepts; the model never sets a status, approval or price.
Done when: AT-P23 and AT-P24 pass; B52b, B75a, B75b, B53b2, B74b and B74c tests still pass (test_b52b_release changes only where check 14 is no longer person-confirmed).
Allowed folders: app/purchasing, app/ai only for the PUR-07 template and task (follow B74b's EST-17 pattern: app/ai/changetask.py), app/estimating only where the prime's payment clauses or the T9 risk row must be read (name any such file in the plan), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md.
Design text: read only docs/design/sections/9.8a.md, 9.8.md (check 14), 7.8.md (PUR-07), 10.2a.md (template rules), 4B.md only for the ERP export fields, 11.3_AT-P.md (AT-P23, AT-P24). Use INDEX.md for others. Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py.
Questions: do not stop to ask. Where the design is silent take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; BLOCKNOTES entry of 15 lines or fewer ending "Next: <next block>"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the next block's full prompt); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (35 to 50 minutes) in the same turn, never ending the turn on a wait; read the job log if it fails and fix on the branch; re-run once only for network refusals. Report the PR number, head SHA, CI result, every TODO(design) choice, and the next block's full prompt in a code block. The next block after B75 is B76 per docs/design/sections/12.4.md (supplier quality and ratings; Quality Reviewer; certified payroll review): confirm against INDEX.md.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
