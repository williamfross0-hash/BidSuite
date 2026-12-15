# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15)

- **STOPPED FOR THE GITHUB BUDGET (2026-12-15, 3:31 AM ET):** GitHub emailed that 100% of
  Bill's $50 Actions budget for December is used; it resets on 2027-01-01. Nothing was merged
  after that. State at the stop:
  - B78b code is complete on branch `claude/project-thread-8q16ma`, PR #166 into main
    ("B78b: AI tasks EST-21, EST-22, EST-24"), not merged.
  - First CI run (head 0a6be2f) failed only on mypy: one missing annotation in
    tests/test_b78b_assist_tasks.py. Fixed in cbc28dd. The run on cbc28dd started 08:00 UTC
    and was still in progress at the stop; its result is Not verified. This note's commit is
    the PR's newest head, and its run will not have run (budget).
  - Locally: ruff check, ruff format, full mypy and makemigrations --check pass; the four new
    B78b tests and the B28a/b, B30a/b/c, B59b, B74b, B75d, B78a and other AI-offer tests pass.
    The Postgres docker test (test_b12a_audit) could not start a container locally; CI runs it.
  - Resume: run "Resume prompt (budget stop)" below, then the B79 prompt at the end.

- **One chain only (Bill, 2026-12-14 and 2026-12-15):** Bill stopped the other chain ("Nine
  Django apps with contracts") on 2026-12-15 ("Stop the old chain"). This chain took over its
  PR #159 (B75c) and merged it.
- **Last blocks merged into main:** B75 complete (#158 to #160); B76 complete (#161, #162,
  #163, main 66b89c8).
- **B77 is complete** (PR #164, merged into main 83821ed).
- **B78 is complete:** B78a (EST-18 to EST-20; PR #165, main b7b22f5) and B78b (EST-21 cost
  codes, EST-22 qualifications draft, EST-24 debrief summary; AT-E34, AT-E35, AT-E38; this
  note's branch, merged into main once lint-and-test is green, Bill's standing approval
  2026-12-14).
- **Next block:** B79 (supplier invitations and reminders, EST-23; AT-E36, AT-E37). Its full
  prompt is at the end of this note. After it: B80 (specification register TKO-05, revised-sheet
  change lists TKO-06; AT-T19, AT-T28, AT-T29).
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
  B78b follow-ups (TODO(design)): EST-21 reads and writes T5 lines only (takeoff detail lines
  need a takeoff service that sets a cost code); the accepted EST-22 items are kept only as
  accepted review rows (drafttasks.qualifications_draft), with no package page showing them
  yet; AWARD_TEXT extraction for EST-24 is missing.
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

## Resume prompt (budget stop)

```
You are resuming the BidSuite block chain (repository williamfross0-hash/bidsuite) after the GitHub Actions budget stop of 2026-12-15. Bill's standing approvals (2026-12-14): merge each block's PR once its checks pass; stop and leave a handoff if the budget is reached again.

1. Read CLAUDE.md and claude/BidSuite_Handoff.md (this note), "Where the build stands" first.
2. Confirm the Actions budget has reset: list the newest runs (gh api repos/williamfross0-hash/bidsuite/actions/runs?per_page=5). If a new run fails or does not start for a spending limit or billing, stop again, update this note and report.
3. Finish B78b, PR #166 (branch claude/project-thread-8q16ma): read the lint-and-test check on the PR's current head. If it never ran or failed for the budget, re-run it with gh api -X POST repos/williamfross0-hash/bidsuite/actions/runs/<run_id>/rerun-failed-jobs (do not push an empty commit). Wait for it in the same turn (35 to 50 minutes). If it fails for a real reason, read the job log and fix on the branch. When green, merge with a merge commit titled "Merge claude/project-thread-8q16ma (PR #166): B78b: AI tasks EST-21, EST-22, EST-24". If main moved and the PR conflicts, merge main into the branch, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands".
4. After merging, remove the "STOPPED FOR THE GITHUB BUDGET" item and this resume section from the note in the next block's branch, then build the next block with the "Next block prompt" below (B79). Leave PR #109 alone.
```

## Next block prompt

```
You are coding block B79 – Supplier invitations and reminders: EST-23 drafts, approved sending, scheduled reminders, sent messages kept per bid – of BidSuite Web (repository williamfross0-hash/bidsuite). B78b (EST-21, EST-22, EST-24) is merged or waiting. Size it first: 7.9c sending (message records, Send, reminders, SMTP), the 5.6 content checks and the EST-23 task will likely exceed about 6 files and 400 lines; if so, split (for example B79a = message records, content checks, Send and stored messages, AT-E36/AT-E37; B79b = EST-23 draft task and scheduled reminders) before coding, build the first part and write the prompt for the next.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B78b and B78a (the newest AI task pattern: app/ai/costtask.py, app/ai/drafttasks.py, app/ai/notestask.py: TPL template, gate slot, offer trigger, ContextVar start, writer, refusals), B28a and B28b (TaskSpec, register, offers, Review panel), B22 (sub_invitation, B3 invitations grid, quote_level), B60a and B60b, B62a to B62d (deadlines, notices, email via deadlines._email), B15d2 (install email settings: email_settings(), "No email" disables Send), B63d1 (B3 and B8 reports), B13a and B13b (bid files, categories, downloads), and search BLOCKNOTES for "5.6", "competitor", "SMTP", "sub_invitation", "no-CUI".
2. If the B78b PR is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B79 (or block/B79a) from main (or use the branch your session is given, and name it in the PR).

Goal (12.4 B79; design 7.9c, 7.9b B3 and B8, 5.6, 7.8 row EST-23, 10.2a): no message leaves BidSuite until an estimator on the bid team presses Send; each message goes to one supplier; every sent or scheduled message is stored with its bid (never edited or deleted), with hashed attachments, and the invitation (sub_invitation) is updated; reminders stop when the invitation is marked responded or declined; with no email server set (install settings "No email") Send is disabled. A message never carries another supplier's price, quote number or name, never attaches a CUI or export-controlled file; an FCI file needs the Contracts Lead's allowance; on a CUI or export-controlled bid, Send needs the no-CUI tick (CLAUDE.md section 5 "Records and integrity"). 7.8: "EST-23 Supplier message draft | 5 | One package's scope, inclusions, exclusions and due date; the invitation record (7.9c) | Draft invitation or reminder email to one supplier | Estimator, who alone can send it"; "a package's Quotes page offers EST-23". Read the test rows first (docs/design/sections/11.3_AT-E.md): AT-E36 Supplier message sending, AT-E37 Supplier message content.
Done when: test_at_e36_supplier_message_sending and test_at_e37_supplier_message_content pass as named tests (in the part that builds them); the EST-23 template passes the B28 template harness (in the part that builds it); the B22, B28b, B62 and B78a/B78b tests still pass.
Allowed folders: app/estimating, app/ai, tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md (and app/config/urls.py only if a new page needs a route; say so). Read app/core and app/purchasing but do not change them; if a change there is needed, stop that part and mark TODO(design).
Design text: read only docs/design/sections/7.9c.md, 7.9b.md (B3, B8), 5.6.md, 7.8.md (EST-23), 10.2a.md and 11.3_AT-E.md as needed (use INDEX.md). Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py. If a contract change is needed, stop that part, mark TODO(design) and propose the small contract block instead (CLAUDE.md section 4).
Questions: do not stop to ask. Where the design is silent (for example the message record's columns, how reminders are scheduled with no background-job set-up (B28b: none yet), what "the invitation is updated" writes, how an attachment hash is stored, which statuses count as responded) take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14). Never send real email in tests (use Django's locmem backend as B62b/B63a do).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check (DJANGO_SETTINGS_MODULE=app.config.settings.test); BLOCKNOTES entry of 15 lines or fewer ending "Next: <block>"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the next full prompt; for the next part or for B80 read its 12.4 row in docs/design/sections/12.4.md and the sections and test rows it names); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (35 to 50 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern (tests/test_b52b_release.py, tests/test_b73a_thresholds.py). Report the PR number, head SHA, CI result, every TODO(design) choice, and the next full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
