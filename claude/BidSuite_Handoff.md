# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-16; B82c1)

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
- **B81 is complete:** B81a (7.8a program checks: addendum and duplicate detection with
  upload_check, quote validity with the Quotes page Validity column, open items and 24 h / 1 h
  notices; AT-E39, AT-E40; PR #173, main 78e7a3c). B81b (7.10 form fill review, AT-F3:
  form_blank_na Not applicable marking, app/forms/review.py, warnings on the Package index and
  the Forms page; migration forms 0005; PR #174, main f51401a). B81c (PUR-08 submittal check,
  9.6, AT-P29: app/ai/submittaltask.py, app/purchasing/submittalcheck.py, submittal_check
  matrix, migration purchasing 0025; PR #175, main 05903e5).
- **B82 is split:** B82a (Help topics help_topic, /help/ and /help/topics/<key>/, the Help
  assistant CHAT-02 app/ai/helpassist.py; AT-AI7; migration core 0027; PR #176, main
  47f18b9). B82b is split again: B82b1 (bid.is_practice, migration estimating 0060 with
  trigger bid_practice_fixed, app/estimating/practice.py: SAMPLE bids, start(), the PRACTICE
  page banner middleware; rawdata.banner() starts with PRACTICE; /practice/ page; PR #177,
  main 465d279). B82b2 (refusals and exclusions, AT-UI5: practice HOLD reason, submit and
  PO release refused, supplier messages refused, split_visible and cost history leave
  practice bids out, home.reaches for notifications and the Approvals inbox; PR #178, main
  954c512). B82c is split: B82c1 (first-time tips: user_preference, app/core/tips.py,
  FirstTimeTipMiddleware, POST /tips/dismiss/; pages that teach when empty: My Bids,
  Approvals inbox, Practice bids, Reports, Supplier messages; migration core 0028) is on
  branch `claude/project-thread-d39ie6`, merged into main once lint-and-test is green
  (Bill's standing approval 2026-12-14). B82c2 = walkthroughs, the usability measure and
  AT-UI11.
- **Next block:** B82c2. Its full prompt is at the end of this note.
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
  B81b follow-ups (TODO(design)): 7.10's "Package page" is read as the Package index (T11) grid
  plus the Forms page; a Not applicable marking holds for later fills of the same form and is
  never taken back; the download of a filled form is not blocked by open warnings.
  B81c follow-ups (TODO(design)): the attached supplier submittal = a current PDF named by an
  event of the current revision; the buyer = Estimator; Cannot tell needs the requirement's
  citation only; no page shows the matrix yet (submittalcheck.matrix is the service).
  B82a follow-ups (TODO(design)): shipped Help text is app/core/help_topics.json (library/ is
  not in the image); seed_help adds missing keys only; no Administrator page for Help topics
  (help.publish is the service); the Help link is on My Bids and the bid page only; Ask stores
  an ai_task_start row (no text); no production gateway factory is set (B28b), so on an
  install every AI task, the Help assistant too, says AI is not available.
  B82b1 follow-ups (TODO(design)): SAMPLES are three synthetic SAMPLE bids until a block
  loads Appendix A WT-1 to WT-3; practice bid number PRACTICE-<person>-<nnn>, due 30 days
  on, first active unit, UTC; uploaded files are marked on the page only; pages naming a bid
  only in the query string get no banner; one line added in app/config/settings/base.py.
  B82b2 follow-ups (TODO(design)): servicequote release is not guarded for practice bids;
  bid-team reports (B1, B2) still run for a practice bid's team, marked PRACTICE; "other
  people" = anyone but the starter; My Bids still lists a practice bid to anyone added to
  its team; 11.2a's walkthroughs "release the bid and release a PO" run on a practice bid,
  which refuses both, so B82c stops each walkthrough at the refusal.
  B82c1 follow-ups (TODO(design)): a tip is the first sentence of the page's Help topic
  (pages without a topic get none); an opening = a successful GET, each a logged write;
  the open count sits beside "tips dismissed" in user_preference.tips; empty pages still
  to teach: Notifications, Documents, grids, Sent messages, Report schedules, Ask AI,
  Library, purchasing and takeoff pages.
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
You are coding block B82c2 – walkthroughs and the usability measure – of BidSuite Web (repository williamfross0-hash/bidsuite). It is the last part of 12.4 row B82 (Help and learning; depends on B66, B62, B14; design sections 10.6a, 11.2a (practice bids to usability measure), 6.3, 1A; done when AT-AI7, AT-UI5 and AT-UI11 pass). B82a (Help, AT-AI7; PR #176), B82b1 (PR #177), B82b2 (AT-UI5; PR #178) are merged. B82c1 (first-time tips and pages that teach when empty) is merged or waiting on its lint-and-test check on branch claude/project-thread-d39ie6.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B82c1, B82b2, B82b1, B82a, B62a and B66.
2. If B82c1's PR (branch claude/project-thread-d39ie6) is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note with a resume prompt, push, and report that the budget was reached. Leave PR #109 alone.
3. Create branch block/B82c2 from main (or use the branch your session is given, and name it in the PR). If the block exceeds about 6 files or 400 lines of new code, split it at the plan, build the first part, and write the next part's prompt here.

Goal: finish 11.2a "Walkthroughs" and "Usability measure":
- walkthroughs: Help has a step-by-step walkthrough, run on a practice bid, for each main task: start a bid, take off a sheet, enter takeoff lines by hand, level quotes, send supplier invitations, release the bid and release a PO. Name the real pages (URL names) each step uses and link them for the person's practice bid; a walkthrough with no practice bid starts with "Start a practice bid" (/practice/). A practice bid refuses submit, release and supplier messages (B82b2), so those walkthroughs stop at the refusal and say the step a live bid takes there (TODO(design)). Link the walkthroughs from the Help page (ai/help.html is a page template; app/ai code is outside the allowed folders);
- usability measure: after the bid-team task test (AT-UI4), each participant completes the System Usability Scale questionnaire; the scores are kept with the release (the program release/version, app/core/system.py); the target is Unknown until the company sets one (a company setting read from the Defaults page only if 4D.3 names one; it does not as far as B82c1 found, so TODO(design)). The design does not give the SUS statements or its scoring: store the ten answers (1 to 5) per participant and release, and show any score as Not verified (TODO(design)).
Done when: AT-UI11 (its row in docs/design/sections/11.3_AT-UI.md: "First-time tips stop after three visits or Don't show again; every empty page shows its explanation and main action; Help has a walkthrough for each listed task; System Usability Scale scores are stored with the release after AT-UI4") passes as the named test tests/test_b82c_learning.py::test_at_ui11_learning_aids (add it to the B82c1 file), with B82a, B82b1, B82b2 and B82c1's tests still passing.
Allowed folders: app/core (help, walkthroughs, a usability record), app/estimating (homepages, practice), page templates, tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Outside them: one guard line each where AT-UI11 needs it, named in the PR; anything more is TODO(design).
Design text: read only docs/design/sections/11.2a.md, 6.3.md, the 12.4 row B82 and the AT-UI11 row in docs/design/sections/11.3_AT-UI.md. Never open SDD_v10.1.md.
Contracts unchanged: app/ai/contracts.py, app/purchasing/contracts.py, app/estimating/contracts.py, app/core/contracts.py, app/forms/contracts.py.
Questions: do not stop to ask. Where the design is silent, take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14). SAMPLE data only.
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check (DJANGO_SETTINGS_MODULE=app.config.settings.test); BLOCKNOTES entry of 15 lines or fewer ending "Next: B83"; update claude/BidSuite_Handoff.md (where the build stands, open PRs, and the next block's full prompt: 12.4 row B83 "Ease of use: search, what changed, hold help, saved grid views, autosave and undo, error messages, split view, page layout, visual system, light and dark themes, print layouts, notification digest"; depends on B62, B12; design 11.2, 11.2a, 6.3, 11.6 Accessibility and Deadline notifications; done when AT-UI6 to AT-UI10 and AT-UI12 pass; B83 will need splitting); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (runs take 45 to 70 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern. Report the PR number, head SHA, CI result, every TODO(design) choice, and the next full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified. In new tests, take dates in the bid's time zone (a CI run can cross midnight UTC).
```
