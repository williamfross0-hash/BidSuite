# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15, late afternoon)

- **One chain only (Bill, 2026-12-14 and 2026-12-15):** Bill stopped the other chain ("Nine
  Django apps with contracts") on 2026-12-15 ("Stop the old chain"). This chain took over its
  PR #159 (B75c) and merged it.
- **Last blocks merged into main:** B75 complete (#158 to #160); B76 complete (#161, #162,
  #163, main 66b89c8).
- **B77 is complete** (PR #164, merged into main 83821ed).
- **B78 is complete:** B78a (EST-18 to EST-20; PR #165, main b7b22f5) and B78b (EST-21 cost
  codes, EST-22 qualifications draft, EST-24 debrief summary; AT-E34, AT-E35, AT-E38; PR #166, main 619a85e,
  merged after the budget reset on 2026-12-15; Bill raised the Actions budget to $100).
- **B79 is split:** B79a (bid_message records, 5.6 content checks, Send, scheduled reminders,
  FCI allowance; AT-E36, AT-E37; PR #167, main da5496f). B79b is split again: B79b1 (Supplier
  messages tab of the Quotes page and the Sent messages page) is on branch
  `claude/project-thread-youqyu`, merged into main once lint-and-test is green (Bill's standing
  approval 2026-12-14); B79b2 = transfer method record and document list line,
  send_supplier_reminders command, B8 record pack messages; B79c = EST-23 draft task.
- **Next block:** B79b2. Its full prompt is at the end of this note. After it: B79c (EST-23
  draft task), then B80 (specification register TKO-05, revised-sheet change lists TKO-06;
  AT-T19, AT-T28, AT-T29).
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
  B79a follow-ups (TODO(design)): see its BLOCKNOTES entry (responded = Quoted or Declined;
  competitor names flagged on the message, not refused; scheduling refused without SMTP).
  B79b1 follow-ups (TODO(design)): messages are the Quotes page's third tab, chosen by package
  name; "Send at" is read in the bid's time zone; one Send button schedules when Send at is set.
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
You are coding block B79b2 – Document transfer method, the "available by" document list, the send_supplier_reminders command and the B8 record pack's messages – of BidSuite Web (repository williamfross0-hash/bidsuite). B79a (bid_message, app/estimating/suppliermail.py) and B79b1 (app/estimating/messagepages.py: the Supplier messages tab of the Quotes page and the Sent messages page) are merged or waiting.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B79a, B79b1, B62b (send_deadline_notifications command, deadlines._backend), B15d2 (email_settings, "No email"), B63d1 and B74c (B8 record pack: app/estimating/recordpack.py says "Sent messages (7.9c): none held (sending is not built)"), B13a/B13b (bid files, categories, marking banner), and search BLOCKNOTES for "transfer" and "SQLite triggers".
2. If the B79b1 PR is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note with a resume prompt, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B79b2 from main (or use the branch your session is given, and name it in the PR).

Goal (12.4 B79; design 7.9c, 7.9b B8, 11.2a): (a) the Contracts Lead records the bid's document transfer method (7.9c: "available by the transfer method recorded for the bid, which is Unknown until the Contracts Lead records it"): a new side table (for example bid_transfer_method: bid, method text, reason, created_by/at; latest row wins; rows never changed or deleted; never a column on bid, because SQLite triggers refer to bid tables), a service in suppliermail (transfer_method(bid) -> text or "Unknown"; record_transfer_method(bid, method, *, by) refused 403 for anyone but the bid's Contracts Lead, steps._may_act), and a form on the Supplier messages tab showing the method (or Unknown); (b) on each compose form a secondary button "Add document list" that re-shows the form with a line appended to the text listing the chosen current documents not attached and saying they are available by the recorded method (or "by a transfer method not yet recorded (Unknown)"), so the estimator still reviews the exact text before Send (one main action stays Send); (c) a management command send_supplier_reminders running suppliermail.send_due (the worker runs it, as send_deadline_notifications), printing how many reminders were sent, cancelled or left waiting; (d) the B8 record pack holds the bid's messages: records/messages.csv with every bid_message row (message ID, package, supplier, invitation, kind, recipient, subject, exact body, attachments with Document ID and SHA-256, drafted by AI with call ID, approved by/at, scheduled, sent by/at, cancelled with reason, server response, bounce), listed in MANIFEST.csv with its SHA-256, and the head line "Sent messages (7.9c): <n> held in records/messages.csv".
Done when: tests show the transfer method Unknown until recorded and refused for a non-Contracts-Lead, the document list line naming the method (and Unknown before it), the command sends a due reminder and cancels one whose invitation is Declined (locmem outbox), the B8 pack lists the messages; test_at_e36_supplier_message_sending, test_at_e37_supplier_message_content, and the B79b1, B62b, B63d1 (test_at_rp14_bid_record_pack) tests still pass.
Allowed folders: app/estimating (models, migrations, suppliermail, recordpack, pages, templates, management commands), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Read app/core but do not change it; if a change there is needed, stop that part and mark TODO(design). Worker scheduling in deploy/ is outside the block: mark TODO(design) as B62b did.
Design text: read only docs/design/sections/7.9c.md, 7.9b.md (B8), 11.2a.md as needed (use INDEX.md). Never open SDD_v10.1.md.
Contracts unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py.
Questions: do not stop to ask. Where the design is silent, take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14). Never send real email in tests (Django's locmem backend).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check (DJANGO_SETTINGS_MODULE=app.config.settings.test); BLOCKNOTES entry of 15 lines or fewer ending "Next: <block>"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the next full prompt: B79c = EST-23 Supplier message draft, 7.8 row EST-23 and 10.2a, following the B78b AI task pattern in app/ai/drafttasks.py, offered on a package's Supplier messages tab, drafting one Invitation or Reminder for one supplier from the package's scope, inclusions, exclusions and due date and the invitation record, accepted into the compose form only (Draft.ai_call_id set), never sent by AI; it must pass the B28 template harness); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (35 to 50 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern. Report the PR number, head SHA, CI result, every TODO(design) choice, and the next full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
