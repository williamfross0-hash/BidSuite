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
- **B77 is complete** (PR #164, merged into main 83821ed).
- **B78 is split** into B78a (EST-18 wage determination read, EST-19 RFI draft, EST-20 meeting
  notes; AT-E31 to AT-E33) and B78b (EST-21 cost codes, EST-22 qualifications draft, EST-24
  debrief summary; AT-E34, AT-E35, AT-E38). **B78a is complete** (this note's branch, merged
  into main once lint-and-test is green, Bill's standing approval 2026-12-14).
- **Next block:** B78b. Its full prompt is at the end of this note. After it: B79 (supplier
  invitations and reminders, EST-23; AT-E36, AT-E37).
- **Open, not yet a block:** 7.13 Pricing, the bid version of kind Change priced through 7.5 /
  7.5b with steps 6 and 7 approvals. No 12.4 test names it; fit it into a later block.
  B76b follow-up (TODO(design)): whether a supplier flagged for review (under_review) should
  fail release check 4 (vendor qualification); not wired. B76c follow-up (TODO(design)):
  whether an open payroll Exception or a payment withholding blocks package closeout; not
  wired. B77 follow-ups (TODO(design)): a company setting for the expected Government sales
  (4D.3, core) and pages for entering criteria and supports; PS1/PS2 are Bid Manager reports.
  B78a follow-ups (TODO(design)): a Draft RFI button beside each Missing Inputs line on the
  bid page (pages change; notestask.draft_rfi is the service); "typed notes" for EST-20 have no
  stored record; text extraction (WAGE_TEXT, NOTES_TEXT, as QUOTE_TEXT) is still missing.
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
You are coding block B78b – AI tasks EST-21 Cost codes, EST-22 Qualifications draft and EST-24 Debrief summary – of BidSuite Web (repository williamfross0-hash/bidsuite). B78a (EST-18 to EST-20) is merged or waiting. Size it first: three AI tasks (template + TaskSpec + schema + input + writer each) fit about 6 files and 400 lines if they follow B78a's pattern; split (B78b1/B78b2) only if the plan exceeds that.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B78a (the newest AI task pattern: app/ai/wagetask.py and app/ai/notestask.py: TPL template, gate slot, offer trigger, ContextVar start, writer, refusals), B28a and B28b (TaskSpec, register, offers, Review panel, accept/reject row by row), B74b and B75d, B15e (company cost-code system: app/core/costcodes.py cost_codes(at)), the takeoff intake entry (search BLOCKNOTES for "cost_code_version"), B20a (T5 estimate lines), B54b and B61a (qualification table, kinds, scope terms), B19b (T8 RFI log), B63a (closeout record, debrief, lesson table, closeout.add_lesson), B53c (A6 variance report), B49b (EST-16 award document), and search BLOCKNOTES for "cost code", "exclusion", "scope map".
2. If the B78a PR is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B78b from main (or use the branch your session is given, and name it in the PR).

Goal (12.4 B78; design 7.8 rows EST-21, EST-22 and EST-24 and "Assist tasks EST-18 to EST-24", 4D.4 F, 7.4f, 7.9b A6, 10.2a): each task runs only through AiGateway on a person's action, with a 10.2a dynamic template, a JSON schema, and output that enters as Not verified until the named person accepts each row in the Review panel; the program, never the model, computes totals, sets statuses, approvals or prices. 7.8 offers: "lines without a cost code offer EST-21; the Package step offers EST-22; a closed bid with a debrief or public award document offers EST-24"; "EST-21 may choose only a code from the bid's cost-code list". Read the test rows first (docs/design/sections/11.3_AT-E.md):
- AT-E34 (EST-21, Estimator, steps 4-6): proposes only codes from the bid's cost-code list; a code outside the list fails the schema check; a line it cannot match stays Unknown. (The schema check needs the list: build the row model per call, for example a Literal or an enum of the bid's codes, or a validator with the list in context; a code outside it must fail validation in the gateway, not only in the writer.)
- AT-E35 (EST-22, Bid Manager, step 8): every item cites an accepted assumption, exclusion, RFI or scope-map record; an item with no record is rejected; the draft changes nothing until the Bid Manager accepts it.
- AT-E38 (EST-24, Bid Manager, step 10): every lesson cites the debrief, the award document or the variance report; nothing enters the lessons until the Bid Manager accepts it (closeout.add_lesson; owner required).
Done when: test_at_e34_cost_codes, test_at_e35_qualifications_draft, test_at_e38_debrief_summary pass as named tests; each new template passes the B28 template harness; the B28b, B30a/b/c, B59b, B74b, B75d and B78a tests still pass.
Allowed folders: app/ai, app/estimating, tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Read app/core, app/takeoff and app/purchasing but do not change them; if a change there is needed, stop that part and mark TODO(design).
Design text: read only docs/design/sections/7.8.md, 7.4f.md, 4D.4.md (F), 10.2a.md and 11.3_AT-E.md as needed (use INDEX.md). Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py. If a contract change is needed, stop that part, mark TODO(design) and propose the small contract block instead (CLAUDE.md section 4).
Questions: do not stop to ask. Where the design is silent (for example which lines EST-21 reads (T5 and takeoff lines), which record an accepted cost code writes, the bid's cost-code list where none is held (Unknown: the task is refused), where an accepted EST-22 draft is kept, which "closed" statuses offer EST-24) take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check (DJANGO_SETTINGS_MODULE=app.config.settings.test); BLOCKNOTES entry of 15 lines or fewer ending "Next: B79"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the next full prompt; for B79 read its 12.4 row in docs/design/sections/12.4.md and the sections and test rows it names: 7.9c, 7.9b B3 and B8, 5.6, 10.2a; AT-E36, AT-E37); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (35 to 50 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern (tests/test_b52b_release.py, tests/test_b73a_thresholds.py). Report the PR number, head SHA, CI result, every TODO(design) choice, and the next full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
