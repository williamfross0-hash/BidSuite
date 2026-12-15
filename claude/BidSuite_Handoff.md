# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15)

- **One chain only (Bill, 2026-12-14 and 2026-12-15):** Bill stopped the other chain ("Nine
  Django apps with contracts") on 2026-12-15 ("Stop the old chain"). This chain took over its
  PR #159 (B75c) and merged it.
- **Last blocks merged into main:** B75 complete (#158 to #160); B76 complete (#161, #162,
  #163, main 66b89c8).
- **B77 is complete** (purchasing-system criteria map and report pack, AT-P28; this note's
  branch, merged into main once lint-and-test is green, Bill's standing approval 2026-12-14).
- **Next block:** B78 (AI tasks EST-18 to EST-22 and EST-24; AT-E31 to AT-E35, AT-E38). Its
  full prompt is at the end of this note. Six tasks: expect a split (B78a, B78b).
- **Open, not yet a block:** 7.13 Pricing, the bid version of kind Change priced through 7.5 /
  7.5b with steps 6 and 7 approvals. No 12.4 test names it; fit it into a later block.
  B76b follow-up (TODO(design)): whether a supplier flagged for review (under_review) should
  fail release check 4 (vendor qualification); not wired. B76c follow-up (TODO(design)):
  whether an open payroll Exception or a payment withholding blocks package closeout; not
  wired. B77 follow-ups (TODO(design)): a company setting for the expected Government sales
  (4D.3, core) and pages for entering criteria and supports; PS1/PS2 are Bid Manager reports.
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
You are coding block B78 – AI tasks EST-18 to EST-22 and EST-24 – of BidSuite Web (repository williamfross0-hash/bidsuite). B77 is merged or waiting. Size it first: six AI tasks (template + TaskSpec + schema + input + writer each) will exceed about 6 files or 400 lines, so plan the split before coding (for example B78a = EST-18 wage determination read, EST-19 RFI draft, EST-20 meeting notes; B78b = EST-21 cost codes, EST-22 qualifications draft, EST-24 debrief summary), build the first part, and write the next part's full prompt.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B77, B28a and B28b (TaskSpec, register, offers, Review panel, accept/reject row by row), B30a, B30b, B30c (EST-06 to EST-14 templates, inputs and writers in app/ai), B74b and B75d (the newest AI task patterns: TPL template, gate slot, offer trigger, writer, refusals), B59b and B59c1 (wage_decision, wage_rate, G-5, Contracts Lead), B19b (T8 RFI log), B61a and B61b (qualifications), B63a (closeout record, debrief, lesson table), B53c (A6 variance report), and search BLOCKNOTES for "cost code", "assumption", "exclusion", "scope map", "calendar".
2. If the B77 PR is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B78a from main (or use the branch your session is given, and name it in the PR).

Goal (12.4 B78; design 7.8 rows EST-18 to EST-22 and EST-24, 7.4d, 4D.4 C and F, 10.2a): each task runs only through AiGateway on a person's action, with a 10.2a dynamic template, a JSON schema, and output that enters as Not verified until the named person accepts each row in the Review panel; the program, never the model, computes totals, sets statuses, approvals or prices. Read the test rows first (docs/design/sections/11.3_AT-E.md):
- AT-E31 (EST-18): proposes classifications, base rates and fringes, each citing its page; nothing enters wage_rate until the Contracts Lead accepts each row; the program computes totals; gate G-5 still decides which determination governs.
- AT-E32 (EST-19): drafts an RFI only from a recorded conflict, Unknown or missing input, cites its documents, and creates no RFI until the Estimator or Bid Coordinator accepts it.
- AT-E33 (EST-20): proposes RFIs, assumptions, calendar events and compliance rows from uploaded notes, each citing the notes; each enters the bid only when the Bid Coordinator accepts it.
- AT-E34 (EST-21): proposes only codes from the bid's cost-code list; a code outside the list fails the schema check; a line it cannot match stays Unknown.
- AT-E35 (EST-22): every item cites an accepted assumption, exclusion, RFI or scope-map record; an item with no record is rejected; the draft changes nothing until the Bid Manager accepts it.
- AT-E38 (EST-24): every lesson cites the debrief, the award document or the variance report; nothing enters the lessons until the Bid Manager accepts it.
Done when (for the part built): its AT-E tests pass as named tests (test_at_e31_wage_determination_read, test_at_e32_rfi_draft, test_at_e33_meeting_notes, test_at_e34_cost_codes, test_at_e35_qualifications_draft, test_at_e38_debrief_summary); each new template passes the B28 template harness; the B28b, B30a/b/c, B59b, B74b and B75d tests still pass.
Allowed folders: app/ai, app/estimating, tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Read app/core and app/purchasing but do not change them; if a change there is needed, stop that part and mark TODO(design).
Design text: read only docs/design/sections/7.8.md (rows EST-18 to EST-22 and EST-24, "How AI tasks start"), 7.4d.md, 4D.4.md (C and F), 10.2a.md and 11.3_AT-E.md as needed (use INDEX.md). Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py. If a contract change is needed, stop that part, mark TODO(design) and propose the small contract block instead (CLAUDE.md section 4).
Questions: do not stop to ask. Where the design is silent (for example where a task is offered, which record an accepted row writes, the bid's cost-code list where none is held) take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check; BLOCKNOTES entry of 15 lines or fewer ending "Next: <next part or B79>"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the next full prompt; for B79 read its 12.4 row in docs/design/sections/12.4.md and the sections and test rows it names); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (35 to 50 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern (tests/test_b52b_release.py, tests/test_b73a_thresholds.py). Report the PR number, head SHA, CI result, every TODO(design) choice, and the next full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
