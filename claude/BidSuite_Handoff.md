# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-15, evening; B81a)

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
- **B80 is complete:** B80a (double-count check across packages AT-T19, specification
  register spec_section and TKO-05 AT-T28; PR #171, main caa156d) and B80b (sheet change
  lists: text comparison and TKO-06, sheet_change, AT-T29; PR #172, main a6ce1cf).
- **B81 is split:** B81a (7.8a program checks: addendum and duplicate detection with
  upload_check, quote validity with the Quotes page Validity column, open items and 24 h / 1 h
  notices; AT-E39, AT-E40; app/estimating/uploadchecks.py, app/estimating/quotevalidity.py,
  migration estimating 0059) is on branch `claude/project-thread-l1qkdl`, merged into main once
  lint-and-test is green (Bill's standing approval 2026-12-14). B81b (7.10 form fill review,
  AT-F3) and B81c (PUR-08 submittal check, 9.6, AT-P29) follow.
- **Next block:** B81b. Its full prompt is at the end of this note. Then B81c, then B82 (Help
  and learning).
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
  B80b follow-ups (TODO(design)): no sheet change list page (changes.decide is the service;
  TKO-06 rows can be decided on the AI page); one row per run of changed words; "within 1/2
  inch" uses saved measurement geometry only; TKO-06 step/acceptor/category as TKO-01 to 05.
  B81a follow-ups (TODO(design)): no page for upload checks (uploadchecks.confirm / dismiss
  are the services; the EST-13 offer appears on the AI page); the check runs after the upload
  commits (core's store is outside the block) and skips generated outputs; no OCR of title
  blocks; a quote's validity end uses the latest version's bid_validity_days.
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
You are coding block B81b – form fill review (7.10) – of BidSuite Web (repository williamfross0-hash/bidsuite). It is the second part of 12.4 row B81 (depends on B44, B46, B19, B22, B31; design sections 7.8a, 7.10, 9.6, 10.2a; done when AT-E39, AT-E40, AT-P29 and AT-F3 pass). B81a (7.8a program checks: upload_check, uploadchecks.py, quotevalidity.py, migration estimating 0059; AT-E39, AT-E40) is merged or waiting on branch claude/project-thread-l1qkdl. B81c (PUR-08 submittal check, 9.6, AT-P29) comes after this part.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B81a, B31a/B31b/B31c (forms, fillers, FormFill and its blanks, forms page), and the entries of any block that built the Package page and its warnings (search BLOCKNOTES for "Package page").
2. If the B81a PR (branch claude/project-thread-l1qkdl) is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note with a resume prompt, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B81b from main (or use the branch your session is given, and name it in the PR). If the part exceeds about 6 files or 400 lines of new code, split it again (B81b1, B81b2) at the plan, build the first part, and write the next part's prompt here.

Goal: build what design 7.10 says about the form fill review, exactly as AT-F3 (11.3_AT-F.md) tests it: "Every blank fillable field other than the signature, certification and bond-execution fields is listed with its bid field and stays a warning until it is filled or marked Not applicable with a reason." Signature, certification and bond-execution fields are always left blank and are never listed as gaps. The review runs in code, needs no AI. Show the warnings where 7.10 says (the form fill review and the Package page, if 7.10 names it); a warning adds no release check unless 7.10 says so.
Done when: AT-F3 passes as a named test (tests/test_b81b_form_review.py::test_at_f3_form_fill_review), with the tests of the blocks you touch still passing.
Allowed folders: app/forms, app/estimating (form and package services and pages the section names), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Read app/core, app/ai, app/purchasing and app/takeoff but do not change them; if a change there is needed, stop that part and mark TODO(design).
Design text: read only docs/design/sections/7.10.md (use INDEX.md if it maps 7.10 elsewhere) and the AT-F3 row. Never open SDD_v10.1.md.
Contracts unchanged: app/forms/contracts.py, app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py.
Questions: do not stop to ask. Where the design is silent, take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14). SAMPLE data only.
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check (DJANGO_SETTINGS_MODULE=app.config.settings.test); generated migrations if models change; BLOCKNOTES entry of 15 lines or fewer ending "Next: B81c"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, the next full prompt: B81c = PUR-08 submittal check following the B28/B46 AI task pattern (template passing the harness, JSON schema through AiGateway only, Not verified rows decided row by row; AI never sets a status, an approval or a price), design 9.6 and 10.2a, AT-P29 "PUR-08 answers each requirement Met, Not met or Cannot tell with both citations; it sends only that supplier's submittal; the submittal's status changes only by a person's action"; read BLOCKNOTES B44, B46a/B46b, B28a/B28b, B79c, B80b; after B81c comes B82 = Help and learning: Help assistant CHAT-02, practice bids, first-time tips, teaching empty pages, walkthroughs, usability measure; AT-AI7, AT-UI5, AT-UI11; read 12.4 row B82 for its sections); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (runs take 45 to 70 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern. Report the PR number, head SHA, CI result, every TODO(design) choice, and the next full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
