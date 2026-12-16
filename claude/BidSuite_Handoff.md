# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-16; B83d2b1)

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
  Approvals inbox, Practice bids, Reports, Supplier messages; migration core 0028; PR #179,
  main 3a5abec). B82c2 (walkthroughs app/core/walkthroughs.py with /help/walkthroughs/ pages;
  usability_response and /help/usability/; migration core 0029; AT-UI11; PR #180, main
  ccf5297). B82 is complete.
- **B83 is split:** B83a (find anything, what changed, hold help; AT-UI6, AT-UI7:
  app/estimating/search.py with SearchBoxMiddleware and /search/, recent_view and
  app/estimating/whatchanged.py, "To clear it" on every HOLD reason; migration estimating
  0061; PR #181, main 19b9e24). B83b (autosave, drafts and undo; AT-UI8, AT-UI12: user_draft,
  migration core 0030, app/core/drafts.py, typed grid cells, row versions and the conflict
  screen, /undo/; PR #182, main 4f611a0). B83c (visual system, light and dark themes, print
  layouts; AT-UI10: user_preference.theme, migration core 0031, app/core/theme.py with
  ThemeMiddleware, /style.css and /preferences/, app/core/templatetags/ui.py, PDF data tables
  that never run off the page; PR #183, merged, main f2127ad). B83d is split: B83d1 (how
  notifications arrive, grid spacing, settings fixes; AT-UI9: migration core 0032,
  app/core/notify.py, core.Notification, home.notify_waiting, Your settings and Notifications
  pages; PR #184, main 21b5ce8). B83d2 is split again: B83d2a (saved grid views grid_view,
  migration core 0033, app/core/gridviews.py, app/estimating/gridviewpages.py, the Saved views
  section and Columns shown chooser on every register grid, /administration/grid-views/ for
  shared views; sticky header rows and key column on table.grid; PR #185, main e0d417a).
  B83d2b is split again (12.1 size rule): B83d2b1 (errors that say the fix:
  app/core/fixes.py, fixes beside the fields on the register grid row form and cell autosave,
  the takeoff grid and the manual line form; no migration) is on branch
  `claude/project-thread-cehrkp`, merged into main once lint-and-test is green (Bill's
  standing approval 2026-12-14). Then B83d2b2 (split view).
- **Next block:** B83d2b2. Its full prompt is at the end of this note. After B83d2b2, 12.4 row
  B83 is complete; the next 12.4 row is B47 (Phase 7 – Hardening).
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
  B82c2 follow-ups (TODO(design)): walkthrough steps name BidSuite's existing pages (11.2a
  gives none); practice refusals end three walkthroughs at a marked step; no PO release page
  exists (that step names no page). SUS: statements 1 to 10 answered 1 to 5, no score (Not
  verified), Target Unknown (no 4D.3 setting), release typed by the participant, no link to
  an AT-UI4 record, one answer per account and release.
  B83a follow-ups (TODO(design)): search matches a case-insensitive part of a name, number or
  ID, with no cap; RFIs open the RFI log, Item IDs and Vendors the bid page (no page of their own); form
  numbers open the Master Library; Administrators find nothing and get no box, nor do
  Administration pages (read-only for Users). "Opened" =
  a GET of the bid page; the first opening lists nothing; the person's own changes are
  listed; 7.14 discussion items stand for comments (no comment table). A gate or QA check
  with no reason says "Clears when <gate> passes"; 4D.5 sentences per gate are not written.
  B83b follow-ups (TODO(design)): the row version is the record's newest change_log ID; a
  row-form post without row_version is not checked; undo keeps 20 saves per session and never
  undoes adding a row; drafts and typed cells exist on the register grids only (other forms
  keep no draft yet); user_draft is not change-logged (6.3).
  B83c follow-ups (TODO(design)): typeface DejaVu Sans, palette, icons and spacing chosen
  (11.2a names none); default theme Light; print always Light; PDF data tables use fixed
  layout; no form preview page exists; marker colours only on register grids and PDFs (the
  Defaults and ROM settings pages print the word only); page layout order styled, not
  re-ordered.
  B83d1 follow-ups (TODO(design)): no event makes an Ordinary notification yet (notify.notify
  is the service); defaults Comfortable spacing and a 07:00 UTC digest; a digest holds what
  was made before the person's latest digest time; an inbox item is notified once per key.
  B83d2a follow-ups (TODO(design)): shared views are built on the Administration page by
  naming the grid; views are never deleted; the CSV of a view keeps every Word column.
  B83d2b1 follow-ups (TODO(design)): the "what to enter" sentences are written here (11.2a
  gives one example); the line form marks one field at a time; other pages (bid start,
  Defaults, ROM, purchasing forms) still list their refusals.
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
You are coding block B83d2b2 – split view on the takeoff grid, quote leveling and compliance pages – of BidSuite Web (repository williamfross0-hash/bidsuite). It is the last part of 12.4 row B83 "Ease of use: search, what changed, hold help, saved grid views, autosave and undo, error messages, split view, page layout, visual system, light and dark themes, print layouts, notification digest"; depends on B62, B12; design sections 11.2, 11.2a, 6.3, 11.6 Accessibility. B83 is split: B83a (AT-UI6, AT-UI7; PR #181, main 19b9e24); B83b (AT-UI8, AT-UI12; PR #182, main 4f611a0); B83c (AT-UI10; PR #183, main f2127ad); B83d1 (AT-UI9; PR #184, main 21b5ce8); B83d2a saved grid views (PR #185, main e0d417a); B83d2b1 errors that say the fix (branch claude/project-thread-cehrkp, merged or waiting on its lint-and-test check); B83d2b2 this block.

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md and the BLOCKNOTES entries B83d2b1, B83d2a, B19a/B19b (register grid engine app/estimating/grids.py, gridpages.py, grid.html), B22 (quote leveling = the T7 "quotes" grid), B19b (compliance = the T1 "compliance" grid), B39c (takeoff grid app/takeoff/gridpages.py, takeoff/grid.html), B35b (PDF.js vendored in app/takeoff/static/takeoff/pdfjs, pages.asset with its fixed ASSETS list, viewer.mjs) and B13b (checked download bid_file_download, permission-checked and logged).
2. If B83d2b1's PR (branch claude/project-thread-cehrkp) is not yet in main, merge it once its lint-and-test check is green, with a merge commit titled "Merge <branch> (PR #<n>): <PR title>". If BLOCKNOTES.md or this note conflicts, keep both BLOCKNOTES entries in order and keep this note's newer "Where the build stands". If a check failed, fix it on that branch first. If a run did not start or failed because of a GitHub spending limit or billing, stop: update this note with a resume prompt, push, and report that the budget was reached. Leave PR #109 alone.
3. Build B83d2b2 only, on the branch your session is given (or block/B83d2b2 from main), and name it in the PR. Keep it within the 12.1 size limit.

Goal: 11.2a "Split view: takeoff, quote leveling and compliance pages can show the document or drawing beside the grid." On the takeoff grid page (takeoff_grid), the register grid page for key "quotes" (quote leveling) and for key "compliance", add a picker (a GET select named doc) of the bid's current BidFiles only (core BidFile with bid_ref = the bid and superseded False, by name). A chosen file opens beside the grid: its URL is the B13b checked download (bid_file_download; permission-checked and logged on every open); no new download route. A PDF is drawn by a small PDF.js module (for example app/takeoff/static/takeoff/splitview.mjs, page by page with Previous/Next, keyboard usable) served through app/takeoff/pages.asset (add it to ASSETS); another file type gets a link to its checked download. A doc that is not a current file of this bid (another bid's file, a superseded revision, an unknown ID) is refused beside the picker (11.2a fix message, B83d2b1 pattern: class field-error, role alert, aria-describedby) and no download link to it appears. Keep doc through the grid's filter, sort and Columns shown forms and the takeoff grid's POST (a form with no action posts to the URL with its query). A shared presentation helper (for example app/core/splitview.py and one included template) keeps the three pages alike. bidsuite.css lays the grid and the document side by side (stacked on a narrow window).
Done when: named tests for split view pass (the three pages offer only current files of their own bid; a chosen PDF gives the checked-download URL and the module; another bid's file and a superseded revision are refused with the fix beside the picker; the asset is served to a signed-in person only), with B83a, B83b, B83c, B83d1, B83d2a, B83d2b1, B19a, B19b, B22, B35b, B39c and B82c tests still passing; the 12.4 row B83 is then complete (AT-UI6 to AT-UI10 and AT-UI12).
Allowed folders: app/core (presentation helper, templates, static), app/estimating (gridpages and grid.html only), app/takeoff (gridpages, pages.ASSETS, takeoff/grid.html, static), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Outside them: one guard line each where a test needs it, named in the PR; anything more is TODO(design).
Design text: read only docs/design/sections/11.2.md, 11.2a.md, 6.3.md, 11.6.md (Accessibility), the 12.4 row B83. Never open SDD_v10.1.md.
Contracts unchanged: app/ai/contracts.py, app/purchasing/contracts.py, app/estimating/contracts.py, app/core/contracts.py, app/forms/contracts.py.
Questions: do not stop to ask. Where the design is silent, take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR (Bill's standing decision, 2026-12-14). SAMPLE data only.
Deliver: ruff check, ruff format, mypy as in .github/workflows/ci.yml; makemigrations --check (DJANGO_SETTINGS_MODULE=app.config.settings.test); BLOCKNOTES entry of 15 lines or fewer ending "Next: B47" (the 12.4 row after B83, Phase 7 – Hardening); update claude/BidSuite_Handoff.md (where the build stands, open PRs, and B47's full prompt, written from the 12.4 row B47); push; open a PR into main with gh api REST (GraphQL and gh pr are refused); wait for lint-and-test (runs take 45 to 90 minutes) in the same turn, never ending the turn on a wait; merge it when green (Bill's standing approval); read the job log if it fails and fix on the branch; re-run once only for network refusals or the known midnight-UTC test pattern. Report the PR number, head SHA, CI result, every TODO(design) choice, and the next full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified. In new tests, take dates in the bid's time zone (a CI run can cross midnight UTC). Read-only Administration pages are tested to hold no form: keep new forms off them.
```
