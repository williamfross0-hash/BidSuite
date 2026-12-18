# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Finish the build (Bill, 2026-12-17; thread cmsg_01QBARyc7yFrtVpAPLcAofnbM1Jg92ZvqR6dAqAdyTZjMr)

Bill's goal: finish BidSuite to ready-for-deployment, with full testing and a demo. The session
makes every build decision itself (Bill: "use your best judgement"), records each under
DECISIONS below, and asks Bill only for absolute musts. No spending money. Work order:
1 uploads to real bids (B86, done), 2 background worker, 3 AI connectors page and production
gateway (all major providers; Faradex AI as a Not verified preset), 4 configuration review
(every seeded value and threshold editable with an audit trail; rebuild-only items read-only
in their own flagged section), mail server, backup schedule and other post-install settings,
5 installer: seed_forms, private-release token, offline bundle AT-I3, 6 missing pages,
7 workflow gaps and unbuilt features, 8 small fixes and the TODO(design) sweep; then a
Killercoda install test and a demo saved to the project's bidsuite-demo folder.

### DECISIONS (2026-12-17)

- D1 (B86): the 5.5 data-approval record is stored in app.ai (BidDataApproval) with the
  bid's connector choice (BidAiChoice) and ticks (BidDataTicks). The install-time AI policy
  follows the security profile: Enclave allows AI for every category (CUI and
  export-controlled still need a marked connector), Standard for Proprietary quotes and FCI.
- D2: AI provider types stay the ten 10.0 types. Mistral and Faradex AI are presets of
  "Other OpenAI-compatible". Faradex: no public API documentation and no CUI statement were
  found on faradex.ai on 2026-12-17, so its preset leaves the address blank and is marked
  Not verified; the CUI/ITAR mark is only ever set by the Compliance Officer with a basis.
- D3: the repository stays private; the installer asks for a read-only GitHub token to
  pull releases; the offline bundle is the second path.
- D4: second reviews for installer, sign-in and rules-engine changes are an independent AI
  review pass, logged in the PR as "AI second review (not a human review)".

### Progress on the finish list (2026-12-17, PR #194 on claude/project-thread-95stgu)

Built on the branch, each with tests and a BLOCKNOTES entry: B87 AI connectors page and
production gateway (ten 10.0 types; presets incl. Mistral and Faradex AI, Not verified);
B88 background worker (run_worker); B89 mail server, backup schedule and the configuration
review page; B90 private-release install with a read-only token and seed_forms at install;
B91a to B91c missing pages; B92a/B92b workflow gaps (AT-SC5, AT-SC7); B93 Accounts page;
B94 landing and worker start-up fix; B95 takeoff quantities reach the estimate; B96 Sheet
Register page and scale check; B97 price approval by threshold tier; B98 CSP, security
headers and the scanner size limit; B99 assembly templates page and expanding a run, the
example service catalog at install; B100 gates G-8, G-9, G-14, G-15 on the gate list.
AI second reviews (not human reviews) are listed in BLOCKNOTES (B90, B93, B97).

Also on PR #194 (pushed 2026-12-17, head after 31f64d4): B101 past performance and
credentials pages; B102 per-prime version chains; B103 and B107 CUI designation block
(Data handling page, Bid Raw Data, takeoff workbook, estimate outputs, party PDFs, record
pack, one-bid reports); B104 qualification requirements by package type (release check 4);
B105 24-hour and 1-hour closeout deadline notices; B106 AI tasks read the PDF text layer;
B108 Tesseract OCR for scanned pages (Dockerfile installs tesseract-ocr). CI fixes for the 5
failures on run 50163927198 are in 31f64d4. Rotating an AI key in place exists (B87).
Demo screenshots 01 to 43 are in /mnt/project-files/bidsuite-demo.

Still open: the CUI designation block on the purchasing workbook and ERP file (4C gives no
place; TODO(design)); the ITAR/EAR notice (no export-control class field; TODO(design));
offline bundle (B90b, needs a release.yml change that only a person can merge: the merge API
refuses workflow changes from this token); about 900 TODO(design) notes in BLOCKNOTES.
Musts for Bill: merge the release.yml change and cut the first v* release; create a
fine-grained Contents read-only token (and a read:packages token for ghcr); enter CMMC and
threshold values after install; give Faradex AI's address if it is used; run the Killercoda
install test (needs his sign-in).

Resume prompt: "Continue the BidSuite finish list from claude/BidSuite_Handoff.md
'Progress on the finish list': if PR #194 is open, check its CI and merge when green (Bill:
'Yes, merge them all'); then take the next open gap. Never end on a CI wait."

## Linux takeoff features (Bill, 2026-12-17 9:55 PM ET; thread cmsg_01QBARyc7yFrtVpAPLcAofnbGGsn8VQoxmJ7h4EZ5N1J8W)

Bill's ask: "integrate the expanded take off functions and features of the repo
bidsuitetakeofflinux into bidsuit". Branch `claude/project-thread-el2r4d`, PR #195 (merge
once lint-and-test is green; Bill's "Yes, merge them all"). Each port is marked
TODO(design) because design Section 8 does not name it.

- **Ported (B109a to B109h, see BLOCKNOTES):** a) measured lines (length by two points,
  area by polygon, count by marks) from a sheet's scale; b) line page edit, copy and
  supersede with a reason (migration takeoff 0015); c) tag count page per sheet; d)
  assembly component factors and parent-follow links with QA reminders (0016); e) QA
  reasonableness checks against a reference with a basis, 5 % limit (0017); f) takeoff
  workbook guards: validation, red/yellow/orange highlights, re-measure notes; g) upload
  review shows Easy Answer conflicts (program or upload, chosen per answer); h) viewer
  previous/next sheet links and latest scale check.
- **Left out, and why:** PNG viewer (PDF.js is decided); per-bid cost codes and per-bid
  assembly templates (company library holds them); exact-point double count (B80a check
  exists); blank-depth volume (Unknown never zero, refused); deleting waste rows (records
  are never deleted); 7-sheet workbook layout (8.5 layout is decided); store-before-check
  and the review token (BidSuite rechecks at accept); own RFI page (estimating RFIs exist);
  single-user mode, compliance self-check, its own SSO, Ask AI and CUI mark (BidSuite has
  sign-in, AiGateway and data handling); workbook RFI/assumption import, zoom/undo buttons,
  gross/less/net readout, pending AI marks, Assumptions and per-bid Changes pages, intake
  extras, EM-10 to EM-15 (need design text; candidates for later blocks).
- **Resume prompt:** "Continue claude/BidSuite_Handoff.md 'Linux takeoff features': if PR
  #195 is open, check lint-and-test and merge when green (Bill: 'Yes, merge them all');
  keep .github/workflows out of the branch. Never end on a CI wait."

## Where the build stands (2026-12-17; B47b1)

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
  the takeoff grid and the manual line form; no migration; PR #186, main e4202eb).
  B83d2b2 (split view: app/core/splitview.py, core/splitview.html, takeoff asset
  splitview.mjs, on the takeoff grid and the "quotes" and "compliance" register grids; no
  migration; PR #187, main 13ff79c). 12.4 row B83 is complete (AT-UI6 to AT-UI10 and
  AT-UI12). Phase 6 (B49 to B84) is complete.
- **B47 is split (Phase 7 – Hardening):** B47a (tests only: tests/b47_installed_atw.py runs
  AT-W1 to AT-W4 on the installed barebones ubuntu:26.04 stack inside AT-I1's run;
  tests/test_b47_platform.py maps every AT-I and AT-W test to where it runs; AT-I3 named
  and skipped; bug fix: core_changelog.record_id widened to 255, migration core 0034,
  because on PostgreSQL no bid could be started; PR #188, main 366e5c4).
  **B47b:** decision (1) below was taken by Bill on 2026-12-17 ("Do both": the 24.04 install
  with Sigstore's cosign package) and built in B47b1; (2) the offline bundle and AT-I3 stay
  open. The 12.4 "Done when" (all eight tests on 26.04 and 24.04)
  needs two decisions and installer code outside B47's folders: (1) where install.sh gets
  cosign on Ubuntu 24.04 (its archive has none; install.sh stops at step 2, B04 TODO(design);
  recommended: Sigstore's cosign release package pinned by SHA-256); (2) a block that builds
  the offline bundle bidsuite-offline-<version>.run (4.2, 4.5; no 12.4 row builds it) for
  AT-I3. Bill or the design owner decides; then B47b reruns the platform tests on 24.04.
- **B48 (end-to-end workflow tests WT-1 to WT-3):** tests only, tests/test_b48_workflows.py:
  test_at_e1_federal_unit_price_amended_wage_decision, test_at_e2_two_phase_defense_design_build
  and test_at_e3_commercial_gmp_incomplete_design. Branch `claude/project-thread-oai5f9`; PR
  named in its report, merged into main once lint-and-test is green (Bill's standing approval
  2026-12-14). TODO(design) items are in its BLOCKNOTES entry (no production data-approval
  record or gateway; step 2 reopens whole, not per compliance row; the SF 30 upload makes no
  addendum for a wage change; no check that Phase 2 technical and price volumes are
  separate; no service sets an allowance's in_gmp).
- **B85 (end-to-end tests AT-E29 and AT-E30, traceability, pilot checklist):** tests only,
  tests/test_b85_workflows.py (test_at_e29_state_public_works_bid_to_initial_build,
  test_at_e30_defense_subcontract_service_quote), tests/test_b85_pilot.py (pilot cases start;
  every 11.3 ID has a named test except AT-SC5, AT-SC7, AT-SC8 and AT-UI4) and
  tests/pilot/AT-UI4_pilot_checklist.md (run by people; Not verified). Branch
  `claude/project-thread-5jj3lq`. TODO(design) items are in its BLOCKNOTES entry (no service
  makes a PO package; T1 flowdowns are not carried into the Flowdowns sheet; Initial Build does
  not map a quote's SVC- lines; a quote reaches SUBMITTED only through the full T12; practice
  bids cannot run the AT-UI4 cases).
- **B47b1 (Ubuntu 24.04 install):** install.sh step 2 installs Sigstore's cosign 2.6.2 .deb
  where Ubuntu's archive has none (24.04), refused unless its SHA-256 matches the pin
  (amd64 and arm64 pins from the release's cosign_checksums.txt, read 2026-12-17). AT-I1 with
  AT-W1 to AT-W4 on the installed stack, AT-I2 (install refusal) and AT-I4 now run on bare
  ubuntu:24.04 too. TODO(design) items are in its BLOCKNOTES entry. Installer block: needs a
  second reviewer.
- **Next block:** none named. The 12.4 table has no row after B85. What stays open: AT-I3 and
  the offline bundle bidsuite-offline-<version>.run (needs its own installer block; 4.2, 4.5),
  AT-SC5, AT-SC7
  and AT-SC8 (8.4a / 9.1 Initial Build follow-ups, B54a; not built), the AT-UI4 pilot run by
  people, and the TODO(design) items in the B48 and B85 BLOCKNOTES entries.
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
  B83d2b2 follow-ups (TODO(design)): a file named *.pdf is drawn, any other is a link; the
  picker lists every current file (no category filter); a refused ?doc= keeps status 200.
  (Picking a document on the takeoff grid lost unsaved rows: fixed in B83e.)
- **B83e (document picker keeps unsaved rows; Bill's follow-up, done):** Bill asked on
  2026-12-16 "make sure the document picker gets fixed eventually" and on 2026-12-17 "Do both"
  (picker fix and the Ubuntu 24.04 install). On the takeoff grid the picker is now inside the
  grid's POST form: Show (action "show") changes the document and draws every typed row again,
  unsaved. Quote leveling and compliance keep their GET picker, which now waits for cell saves
  under way and stays put if one is refused. tests/test_b83e_picker.py. The standing
  follow-up is closed. TODO(design) items are in its BLOCKNOTES entry.
- **GitHub budget (Bill, 2026-12-14):** stop when the GitHub Actions budget is reached. If a
  run does not start or fails for a spending limit or billing, stop, push, update this note
  and report; do not retry.
- **B47a follow-ups (TODO(design)):** see B47b above; AT-W4 on the installed stack goes
  through the Master Library publish (real bids' uploads stay refused until the data-gate
  block supplies the data state).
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

None. B85 was the last 12.4 row, and Bill's two follow-ups (B83e picker fix, B47b1 Ubuntu
24.04 install) are done. A new block starts only when Bill or the design owner names one: an
installer block for the offline bundle and AT-I3 (4.2, 4.5), AT-SC5/7/8 (B54a follow-ups), or
the TODO(design) items listed in BLOCKNOTES (B48, B85). Such a prompt follows the shape of
earlier prompts in this note's git history (for example the B85 prompt at commit 67f0e00,
or the B47b1 prompt at commit 28017d2).
