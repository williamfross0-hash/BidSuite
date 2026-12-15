# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15, evening; B80a)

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
  FCI allowance; AT-E36, AT-E37; PR #167, main da5496f). B79b1 (Supplier messages tab of the
  Quotes page and the Sent messages page; PR #168, main 8b21022). B79b2 (transfer method record
  and "Add document list" line, send_supplier_reminders command, B8 record pack
  records/messages.csv; PR #169, main 58185ac). B79c (EST-23 Supplier message draft; PR #170,
  main 78a9db1). B79 is complete.
- **B80 is split:** B80a (double-count check across packages AT-T19, specification register
  spec_section and TKO-05 AT-T28; app/takeoff/specs.py, app/ai/spectask.py) is on branch
  `claude/project-thread-0cmoqu`, merged into main once lint-and-test is green (Bill's
  standing approval 2026-12-14).
- **Next block:** B80b (sheet change lists: text-layer comparison and TKO-06; AT-T29). Its full
  prompt is at the end of this note. After B80b: B81.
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
  B79b2 follow-ups (TODO(design)): the transfer method is free text with a reason; the
  estimator ticks which documents to list; B8 leaves out messages.csv when a bid has no
  messages; the worker schedule for send_supplier_reminders (and send_deadline_notifications)
  in deploy/ is not built.
  B79c follow-ups (TODO(design)): no record holds a package's quote due date (the EST-23 slot
  is Unknown); "the bid's contact details" = the estimator who presses; a draft accepted on
  the AI page is not 5.6-checked until Send.
  B80a follow-ups (TODO(design)): TKO-05 is started on a document the Estimator picks (no
  offer, T2 type is free text); pages go as text, no OCR; every accepted section goes to every
  takeoff template's specs slot; the line page's Material/Spec Ref pick list is not built
  (specs.options / set_line_ref are the services).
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
You are coding block B80b – sheet change lists (text-layer comparison and AI task TKO-06) – of BidSuite Web (repository williamfross0-hash/bidsuite). It is the second part of B80 (12.4 B80: specification register TKO-05, revised-sheet change lists TKO-06, double-count check across packages). B80a (AT-T19 double-count, AT-T28 spec register and TKO-05; app/takeoff/specs.py, app/ai/spectask.py, migration takeoff 0013) is merged or waiting.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B80a, B68a (sheet revisions: aids.mark_revision, replaced_by, re-measure flag), B68b (tagcount: pypdfium2 text with character boxes), B41a and B41b (TKO-01 to TKO-03, page images at IMAGE_SCALE, box-to-point conversion), B64a/B64b (re_review on revision, TKO-04), B28a/B28b (templates, harness, AiTaskStart/AiOffer/AiReviewRow, Review panel) and B79c (latest AI task pattern).
2. If the B80a PR (branch claude/project-thread-0cmoqu) is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note with a resume prompt, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B80b from main (or use the branch your session is given, and name it in the PR). If the block exceeds about 6 files or 400 lines of new code, split it (B80b1, B80b2 ...) at the plan, build the first part, and write the next part's prompt here.

Goal (design 8.3c "Sheet change list", 8.3 Revisions, 10.2a): when a sheet revision is recorded (aids.mark_revision), the program first compares the old and new sheets' text layers word by word, without AI, and lists text Added, Removed and Changed with its position and the Item IDs whose geometry lies within 1/2 inch on paper (36 PDF points) of a change; AI task TKO-06 (template, schema, task module, writer) then compares the two page images and describes clouded or redrawn changes, each with its location on the new sheet and the Item IDs it may affect; on a raster sheet only TKO-06 runs and the list is marked image only. Every row is kept with the revision record in sheet_change (revision, source Text or Image, kind Added/Removed/Changed, text before and after, position, affected Item IDs, ai_call_log ID for TKO-06 rows, status Proposed, Accepted, Edited or Dismissed, decided by and date); the Estimator accepts, edits or dismisses each row. Lines on a revised sheet stay flagged for re-measure (8.3) whatever the list says. Follow the B28 task pattern (template passing the harness, JSON schema through AiGateway only, Not verified rows decided row by row; AI never sets a status, an approval or a price; Unknown never becomes zero). Offer TKO-06 when a revision is recorded (7.8 offer, no AI call by itself) unless the design says otherwise.
Done when: AT-T29 (docs/design/sections/11.3_AT-T.md) passes as a named test, with the B68a, B68b, B41a, B41b, B64a and B80a tests still passing.
Allowed folders: app/takeoff, app/ai (task templates, schemas, task modules), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Read app/core and app/estimating but do not change them; if a change there is needed, stop that part and mark TODO(design).
Design text: read only docs/design/sections/8.3.md, 8.3a.md, 8.3c.md, 10.2a.md and the AT-T29 row of 11.3_AT-T.md (use INDEX.md). Never open SDD_v10.1.md.
Contracts unchanged: app/takeoff/contracts.py, app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py.
Questions: do not stop to ask. Where the design is silent, take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14). Never call a real AI service in tests (a fake provider). SAMPLE drawings only (WeasyPrint helpers of tests/test_b34_takeoff.py).
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check (DJANGO_SETTINGS_MODULE=app.config.settings.test); generated migrations if models change; BLOCKNOTES entry of 15 lines or fewer ending "Next: <block>"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the next full prompt: B81 = submittal check PUR-08 and program checks (addendum and duplicate detection, quote validity, form fill review); AT-E39, AT-E40, AT-P29, AT-F3; read 12.4 row B81 for its sections); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (runs take 45 to 70 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern. Report the PR number, head SHA, CI result, every TODO(design) choice, and the next full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
