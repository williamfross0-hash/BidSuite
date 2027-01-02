# bsbugs – BidSuite bug and fix list

**Purpose:** the running list of bugs, gaps and rough edges found while testing or using BidSuite,
kept so they can be fixed in a later block. Anyone (people, volunteer testers, or any Claude chat or
coding session) logs what they find here instead of fixing it on the spot. A coding session that picks
an item up fixes it in its own block and pull request, then marks the item Fixed with the PR number.

**How to log an item**
- Add it under **Open**, with the next free ID (BS-001, BS-002, …). Never reuse or renumber an ID.
- Say where it happens (page or URL path, release), what you saw, and what you expected.
- Record only what was actually seen. If something is a guess, say so.
- No passwords, keys, customer data, CUI or real bid data in this file: it is in the repository.
- When fixed, move the item to **Fixed** and add the date and PR number. Don't delete items.

**Severity:** High = blocks testing or loses data · Medium = wrong result or missing function with a
workaround · Low = wording, display or convenience.

## Open










### BS-084 – AIA forms come as Word and Excel files, and the form mapper takes only fillable PDFs (Medium)
- Found: 2026-12-28. Where: Administration, Form mapper. AIA's format list shows A310, A312 and A305 edited offline in Word and G702/G703 in Excel.
- Seen: read_fields() reads PDF fields only, so a Word or Excel form cannot be mapped.
- Expected: the company's licensed copy can be filled from the bid. TODO(design): 7.10 makes AIA forms "data export only".
- Not fixed. Needs the owner's licensed files, and a check that the licence allows filling them by program. Deferred by the owner on 2026-12-28.

## Work log: validation harness (2026-12-27) – read this first to pick the work up

**Request (owner, 2026-12-27).** Build and run a reusable, unattended harness that checks whether estimators can prepare
submission-ready bids and manage awards through closeout, AI excluded; log findings here; fix as authorized; never weaken a check.

**Where things are.** Everything is in `validation/` (rerun guide: `validation/README.md`). `stack.sh` starts an isolated
BidSuite (PostgreSQL, Gunicorn with TLS, worker, ClamAV) on one machine; `harness/` drives the real pages as nine SAMPLE
people; `oracle/oracle.py` is the independent answer key; `reports/` holds the results workbook, the test log
(`results.jsonl`), the defect list and the summary; `evidence/` holds each master bid's tables and generated files.

**State.** Six master bids run (federal FFP construction, state GMP, defense unit-price manufacturing subcontract, commercial
T&M maintenance, federal cost-plus services, federal IDIQ supply). All independent number checks pass. BS-050 to BS-054 (B146)
are fixed and retested. BS-056, 057, 058, 060, 061, 065, 069 (B147, B148) are fixed with tests but not yet retested by the
harness. All on branch `validation-harness`, PR #228, not merged. Rating and scores: `validation/reports/REPORT.md` (from
before B147).

**Next, in order**
1. BS-055: owner OK on the split (55a suppliers and quotes, 55b award record, 55c qualification and flowdowns, 55d consent and
   terms, 55e receipts, payrolls, waivers, close and withdraw, 55f workbook) and on one "Suppliers and quotes" page per bid.
2. BS-062: owner decides whether negative production rates and unit costs are refused. BS-070: profile.
3. Full lifecycles: FP with EPA, Incentive, JOC, Cost proposal, and a service quote.
4. Harness rerun of affected paths (`validation/README.md`). The harness must now record "No wage decision applies" as the
   SAMPLE Contracts Lead on bids with no wage decision, and pick the JOC check from the list.
5. Docker tests (install, update, backup, restore, Caddy) passed on 2026-12-27. Not tested: SSO, Firefox and Safari, live AI.
   Current task list: `validation/CHECKPOINT.md`.


## Work log: interface rework (BS-UI-1) – read this first to pick the work up

**Request (owner, 2026-12-26).** Rework the interface from human-interface research: professional, organized,
easy to navigate; every page of the flows a person's role covers in an always available quick menu; a simple
dashboard that explains what is shown, what needs doing and where, and guides people through pending tasks by
priority. Log the work here, as it goes, so a new chat can continue.

**State.** B126 to B134 are on `main` and in release v1.0.7 (published 2026-12-27); the test instance shows them once
the owner runs the update. B135 is built and waits for its checks.

| Block | Content | State |
|---|---|---|
| B126 | Top bar and quick menu on every page; palette, type, forms, sign-in page | Built, merged in #214 |
| B127 | Guided My Bids and Administration ("Do this next", then an ordered list) | Built, merged in #214 |
| B128 | Bid page: holds to clear now first, step list, reference parts folded; hold links | Built, merged in #214 |
| B129 | Bid facts page: inputs that had no page (BS-042, BS-043) | Built, merged in #215 |
| B130 | Past bids, won or lost, as templates: picker by result, search, lessons, "Use as a template" | Built, merged in #216 |
| B131 | UI-3, first half: Edit and Add a row in a panel beside the grid | Built, merged in #217 |
| B132 | UI-3, second half: several files at once, on Documents too; register them in one step | Built, merged in #218 |
| B133 | UI-4 and UI-5: item page, item links, totals, number format, column sets | Built, merged in #219 |
| B134 | UI-5: plain labels, payment type list, readable money, percent warning | Built, merged in #219 |
| B135 | Takeoff lines: panel, search, item links, number format | Built |
| B136 | The price follows the estimate; unpriced quotes hold; kind of line; company rates | Built |
| B137 | Addendum documents that nobody recorded hold the bid; quotes are not addenda | Built |
| B138 | Pages: contract changes, return of step 7, items that are not on the takeoff | Built |
| B139 | Wage decisions reach the estimate; the cap check asks for its source | Built |
| B140 | Names, local times and plainer words | Built |
| B141 | Owner answers: step 5 start, form fills, priced bid schedule | Built |

**Where things are.** `app/estimating/navigation.py` is the map of every page (menu, hold links and dashboard
all read it; add a new page there or `tests/test_b126_quick_menu.py` fails). `app/estimating/shell.py` puts the
menu on each page; `app/core/signout.py` makes the top bar; `app/estimating/guide.py` orders the tasks;
`app/core/static/core/bidsuite.css` and `app/core/theme.py` hold the look.

**Log**
- 2026-12-26: read BS-UI-1 and all open items; researched menus, dashboards, forms (sources below); built
  B126 to B128; checked by eye at 1440, 1300, 1000 and 641 px with SAMPLE bids. Found BS-042 and BS-043.

- 2026-12-26: full application suite run: 1,410 passed; 3 failures from this work fixed and rerun; 5 tests need
  Docker images the workspace cannot pull, and the installer and release tests were left to GitHub CI. Lint, types and
  secret scan clean. PR #214 opened.

- 2026-12-26 (second chat): built B129 on branch `b129-bid-facts`, stacked on `interface-rework` so the checks of
  PR #214 were not restarted. Checked by eye at 1300 and 700 px. Full application suite: 1,421 passed; one test
  (AT-UI1) changed because entering what a step needs now comes before accepting it; 5 need Docker images.

- 2026-12-26 (owner decisions): correcting the set-aside type or NAICS code reopens step 3 (built in B129); merge
  #214, then #215, each once its GitHub checks pass. A release still needs the owner's separate OK.

- 2026-12-26: the GitHub checks of #214 passed and it was merged into `main`. Not released.
- 2026-12-26 (owner request): built B130 on branch `b130-past-bid-template`, stacked on `b129-bid-facts`.

- 2026-12-26: built B131 on branch `b131-edit-panel`, stacked on `b130-past-bid-template`.

- 2026-12-26: #215 passed its GitHub checks and was merged. The owner approved the rest of the interface work,
  its merges and its release ("now to the end of the design and final deployment"); each still waits for its checks.
- 2026-12-26: built B132 on branch `b132-upload`, stacked on `b131-edit-panel`.

- 2026-12-26: built B133 and B134 on branch `b133-item-page-and-lists`, stacked on `b132-upload`. BS-UI-1 is then
  built except the takeoff grid's own pages.

- 2026-12-26: #217, #218 and #219 passed their GitHub checks and were merged. Release build v1.0.7 started.

- 2026-12-27: v1.0.7 published. Built B135 on branch `b135-takeoff-grid`; panel tried in a real browser.

**Next, in order**
1. Merge B135 to B141 once their checks pass; then release v1.0.8.
2. `sudo bidsuite update` on the test instance (owner).
3. Walk the live PMI-27-002 bid as test.estimator, test.reviewer, test.officer and bsadmin; log findings here.

**Research used, and what it decided**
- Visible menus beat hidden ones on desktop in a 179-person test (Nielsen Norman Group, 2016): the menu is
  always open on a wide window; a narrow window gets a button that says "Menu".
- Medium depth and breadth beat both extremes (Larson and Czerwinski, Microsoft Research, 1998): two levels,
  grouped by the work.
- A menu that moved items by use was slower than a fixed one (Findlater and McGrenere, CHI 2004): the menu
  order never changes; priority is shown on My Bids instead.
- People judge simple, familiar layouts better, within 50 ms (Tuch and others, 2012), and visual complexity
  slows search (Baughan and others, CHI 2020): plain top bar, left menu, one white sheet, one accent colour.
- Avoid indiscriminate colour on dashboards (Communications of the ACM, April 2016): colour only for status.
- Cues to the next step help people resume after an interruption (Altmann and Trafton, 2004): "Do this next".
- Label position: studies disagree. Penzo (2006) favours labels above; Das, McEwan and Douglas (2008) favoured
  right-aligned labels on multi-column forms. Labels above were chosen because they also fit a narrow window.
- Only the abstracts or summaries of these studies were read, not the full papers.

## Design proposal: interface update (BS-UI-1)

**Goal.** A calm, professional look that is easy on the eyes, where related data is found
quickly and people change screens only when they must. Prepared from the example-bid live run
(v1.0.2); it changes presentation and navigation only, not rules or data.

**What the run showed.** Pages are unstyled browser defaults with no header, menu or sign-out
(BS-001, BS-005). The bid page is one very long page that repeats the 10 steps and 21 release
checks two or three times. Work for one step is spread over 6–10 separate pages (wizard, data
handling, documents, upload checks, document register, compliance matrix, RFI log, calendar,
takeoff, sheet register, intake), most with no way back. Wide grids scroll sideways with 20–30
columns; edit forms are one long column of fields.

### 1. Look and feel
- **Type and colour.** One sans-serif family (system UI stack), 15 px body, 1.5 line height,
  three heading sizes. Off-white page (#F7F8FA), white cards, slate text (#1F2933), one accent
  (deep blue #1F4E79) for actions and links. Status colours used sparingly and always with words
  and an icon (green Passed, amber Not verified / Waiting, red Failed / Hold, grey Not applicable),
  meeting WCAG 2.2 AA contrast (design 11.6). A dark mode with the same tokens.
- **Density.** Comfortable spacing on forms; a compact mode for grids. Money right-aligned with
  thousands separators and 2 decimals (BS-004); Unknown shown as an outlined "Unknown" chip,
  never a blank, so it is still never mistaken for zero.
- **Components.** One button style per kind (primary, secondary, danger), consistent form
  controls with labels above fields and help text below, inline validation next to the field.

### 2. Frame that never changes
- **Top bar:** product name, the global Find box (already there), Approvals inbox count,
  Notifications, user menu with Sign out (BS-001), and an environment badge ("Test instance –
  2FA off") when it applies.
- **Bid header** on every bid page: bid number and name, bid type, due date in the bid's time
  zone with a countdown (BS-007), status chip with hold count, and the one next action.
- **Left navigation inside a bid**, grouped by the step map so the place to go matches the work:
  Overview · Documents · Solicitation (compliance, RFIs, calendar) · Contract checks ·
  Takeoff · Quotes · Estimate & pricing · Review & approval · Package & release · Award &
  closeout · Settings for this bid. Each entry shows a small state dot (not started / in
  progress / accepted / blocked).

### 3. Fewer screen changes
- **Bid overview as a step map**, not a long list: one row per step with state, owner, what
  blocks it, and the button to start, accept or approve it (fixes the BS-006 gap visibly). Gates
  and release checks appear once, grouped under the step they belong to, collapsed by default.
- **Work in panels, not new pages.** Adding or editing a grid row opens a side panel over the
  grid; uploading a file opens a drawer that also registers it (Doc ID, type, revision, marking
  in one step) and offers the addendum or revision decision immediately.
- **Document beside the work.** Keep and extend the existing "show a document beside the grid"
  split view to the compliance matrix, takeoff lines, quote leveling and estimate, so the
  estimator reads the PDF and enters the row without leaving the page.
- **Hold items link to the exact place** that clears them, opening the right panel (BS-013).
- **Batch actions.** Multi-file upload; "Known zero for unused cost parts" per estimate line
  type (BS-010); approve several pending company-setting requests at once.

### 4. Finding related data quickly
- **Item ID everywhere is a link** that opens one Item panel: takeoff line, estimate line,
  quotes leveled against it, RFIs, compliance rows, risks and change history, side by side.
- **Grids:** frozen first column and header, saved column sets per task (for example "Estimate –
  pricing view" with 10 columns instead of 34), column filters, totals row, and Unknown counts
  per column.
- **Bid search** scoped to the bid (Item IDs, Doc IDs, RFIs, clauses, suppliers) in the bid header.

### 5. Plan
| Phase | Content | Size |
|---|---|---|
| UI-1 | Design tokens, base template with top bar and sign-out, bid header and left nav on all bid pages | 1–2 blocks |
| UI-2 | Step-map overview with start/accept/approve buttons (with the BS-006 service change) | 1 block |
| UI-3 | Side-panel edit and upload drawer for grids and Documents | 2 blocks |
| UI-4 | Item panel and document split view across T1, T5, T7, takeoff | 2 blocks |
| UI-5 | Grid column sets, totals, money formatting, accessibility pass (labels, plain labels) | 1 block |

Each phase is reviewed against design 11.2a (plain-language labels, status in words first,
one main action per page) and checked with the AT-UI tests.

## Fixed

### BS-116 – Symbol search marks look-alikes with another tag, and the legend (Medium)
- Found: 2027-01-01, test server v1.0.15, SAMPLE M-111: boxing a VAV-1 marked 21 places, 11 of them VAV-1; the others were VAV-1A, VAV-10 and three legend entries. With the tag in the box, 62 marks.
- Fixed: 2027-01-01, branch t16g-symbol-tags: 11 marked, the others listed by tag. Tests: tests/test_t16g_symbol_tags.py.

### BS-115 – Marking a revision can stop with an error on some drawings' lettering (Medium)
- Found: 2026-12-31, reading the code for T16e: changes.words() refused a page whose text did not have one letter for each place on the page, and aids.mark_revision() did not handle that, so the sheet could never be marked as a revision. Not seen on a real drawing.
- Fixed: 2026-12-31, branch t16e-replace-set: such a page is read letter by letter instead. Test: tests/test_t16e_replace_set.py.

### BS-119 – A grid filter starts at the first choice and hides rows (High)
- Found: 2027-01-01, clicking through the live server as an estimator (v1.0.15).
- Seen: a filter for a required choice column had no blank choice, so it started on "Takeoff", "Self-perform" or "Company". Filtering by any other column sent these too and quietly hid every row that did not match. Seen on the Estimate, Scope assignments, RFI log, Calendar, Qualifications, Quote coverage and Markups. Only the list on the screen was affected, never a total or a saved row.
- Fixed: 2027-01-01, branch look1-plain-pages: every choice filter starts at "Any". The form that edits a row is unchanged. Tests: tests/test_bs119_human_look.py.

### BS-120 – "Waiting on you" stays new after the work is done (Medium)
- Found: 2027-01-01, same look-over; 6 of 7 notices on the test server were for steps already accepted.
- Fixed: 2027-01-01, branch look1-plain-pages: the timer that makes the notices also marks those read whose item no longer waits on the person. They stay listed. Tests: tests/test_bs119_human_look.py.

### BS-121 – A button that is switched off looks like one that works (Low)
- Found: 2027-01-01, same look-over (Add to the team, Move the due date, Record the override and others).
- Fixed: 2027-01-01, branch look1-plain-pages: a switched-off main button has no fill. AI task buttons are also switched off, with the reason and a link, while AI is closed on the bid.

### BS-122 – A page you may not open shows a bare "403 Forbidden" (Medium)
- Found: 2027-01-01, same look-over. "Your settings" also sent an Administrator to Notifications, which Administrators cannot open.
- Fixed: 2027-01-01, branch look1-plain-pages: a page in plain words with the reason and a way back; the link is left out for Administrators.

### BS-123 – "Role not assigned" links back to the same page (Low)
- Found: 2027-01-01, same look-over.
- Fixed: 2027-01-01, branch look1-plain-pages: it opens the Bid team page.

### BS-124 – Old, missing and computer wording on pages (Low)
- Found: 2027-01-01, same look-over: database names as small text (bid.due_utc, regulatory_check and about 50 more), "Not built yet" with nothing under it, service quotes "not built yet", "1 rows", "UTC (UTC)", five pages missing from All settings, an empty search box after a search.
- Fixed: 2027-01-01, branch look1-plain-pages.

### BS-125 – Long record numbers, raw times and dates in several styles (Low)
- Found: 2027-01-01, same look-over: "Jan. 1, 2026" beside "2026-01-01" in one table, times to the millionth of a second, True and False in an item's history, $10,000,000 shown as 10000000.0000, file sizes in bytes.
- Fixed: 2027-01-01, branch look1-plain-pages: one date style (app/config/formats), dollars with commas on the threshold, tier and service quote pages, file sizes in KB and MB. Records and exports are unchanged.

### BS-127 – A hold on many items fills the bid page with text (Low)
- Found: 2027-01-01, same look-over, narrow window: "Scope coverage" named every item in one paragraph.
- Fixed: 2027-01-01, branch look1-plain-pages: the first three points show, the rest open under "and N more". Nothing is left out.

### BS-126 – Labels and boxes out of line on some forms (Low)
- Found: 2027-01-01, same look-over: certification tick box, form mapper, cost codes, "Record a change", percent signs under their box.
- Fixed: 2027-01-01, branch look1-plain-pages.

### BS-118 – A line made from another line can lose its Units per Purchase Unit or Parent Item ID (Low)
- Found: 2027-01-01, reading the code for BS-117.
- Seen: Copy as, Change to, Offset, Split and Split by space made lines without Units per Purchase Unit, though they kept the Purchase Unit. A line with a Parent Item ID (a perimeter, wall area or volume saved with an Area) lost it when it was measured again, changed or split.
- Fixed: 2027-01-01, branch bs118-made-lines: the new line keeps both. A copy or an offset beside the line is a line of its own and has no parent. Another kind of line (LF to SF) leaves Units per Purchase Unit Unknown, because units made for one kind are wrong for the other. Tests: tests/test_bs118_made_lines_keep_units.py.

### BS-117 – Measure again gave a line the settings left in the side panel, not its own (Medium)
- Found: 2027-01-01, v1.0.15 on the test server, sheet M-111: HVAC-0061 (High) measured again became HVAC-0067 (Medium), with nothing changed by the person. Started by another person on HVAC-0067, the form said High.
- Cause: the panel keeps the last entries for the next new line (8.3a), and Measure again put back only the description, tag, layer, waste, shape, slope, drops and sizes. Confidence and the 11 "More takeoff line columns" stayed as the panel had them, so a system, location, RFI or note of another line could be saved too. "Add or remove marks" and "Add a cutout" are the same code. A description changed after measuring went back to the old one.
- Not affected: the quantity; "Copy, change or offset" and both splits, which take the Confidence from the line on the server (but see BS-118).
- Fixed: 2027-01-01, branch claude/remeasure-keeps-confidence-swsroq: all of them come from the line as it stands now, and can still be changed before saving. Ticks left on "Count one at each bend" and "Also save" are cleared, so no second line is added. The line's settings do not stay for the next new line. Tests: tests/test_bs117_measure_again_settings.py.

### BS-114 – A line shown in red can be hidden under other shapes (Medium)
- Found: 2026-12-31, v1.0.14 on the test server, sheet M-111: the page said "HVAC-0050 is shown in red", but lines saved later over the same walls (its room, wall area and hatch) covered it.
- Cause: viewer.mjs drew the red line in its place in the list, not last.
- Fixed: 2026-12-31, branch t14d-findings: the red line is drawn after every other line. Browser check: validation/manual/s42.py.

### BS-113 – A linked total says "Unknown quantity" when only the Waste % is missing (Medium)
- Found: 2026-12-31, v1.0.14 on the test server: two measured lines of 59.9813 LF with no Waste % gave "2 takeoff lines have an Unknown quantity".
- Fixed: 2026-12-31, branch t14d-findings: the reason names the lines with no Waste %. The total stays Unknown (5.1). Test: tests/test_t14b_linked_total.py.

### BS-112 – A takeoff change after submission changed the submitted bid's estimate (High)
- Found: 2026-12-30, reading estimate.refresh_takeoff_quantity while building T14b; confirmed the same day by a test: on a submitted, awarded, not awarded or withdrawn bid, changing a takeoff line from 100 to 200 moved its estimate line from $220 to $440. By the code, the version's T10 bid prices did not move (repricing.refresh leaves a closed version alone); that was not tested.
- Fixed: 2026-12-30, on branch bs112-submitted-bid. The estimate of a closed bid stands still; when a new bid version is made, its Takeoff-sourced lines catch up with the takeoff and are priced again. Test: tests/test_bs112_submitted_bid.py.
- Not changed: a person on the bid team can still change an estimate line by hand after submission. The design does not say whether that is allowed (TODO(design): 7.6, 5.3).

### BS-111 – After an ellipse or circle deduction, the next area could not be traced (Medium)
- Found: 2026-12-30, testing v1.0.13 on the test server. The deduction's shape stayed chosen after the area was saved, so every click on the next area answered "Draw the outline first" and added no point, until the person set the shape back to traced. No saved quantity was wrong.
- Fixed: 2026-12-30, on branch bs111-deduction-choice. The shape goes back to traced after each save, Clear or change of tool; when it is chosen before there is an outline, the click starts the outline and the message says so. Checked in a browser: validation/manual/s36.py.

### BS-110 – A labor rate changed on a bid did not reach lines already priced, and nothing said so (High)
- Found: 2026-12-30 (v1.0.11 and later), when the owner asked whether rates can be adjusted per bid.
- Where: bid page, Bid labor rates, Change. An estimate line keeps the rate it was saved with; a bid could go out at the old rate.
- Fixed: 2026-12-30, on branch rates-reprice-lines. The bid page, the rate page and the Estimate lines page say how many lines do not use the current rates; "Re-price labor" shows the cost now and after, and one button re-prices them. Submitted and closed bids are left as they are.

### BS-109 – Segment lengths on a highlighted detail line used the sheet's scale (Medium)
- **Found:** 2026-12-29, building scale regions (T2). With "segment lengths" ticked, a highlighted line measured at a detail's scale was labelled as if at the sheet's scale. Shown only; the saved quantity was right. Released in v1.0.12.
- **Fixed:** 2026-12-29, block T2. The labels use the scale the line was measured at. Checked in a browser (validation/manual/s23.py).

### BS-108 – A "Not to scale" sheet pointed to a scale check that is not there (Medium)
- **Found:** 2026-12-29, browser test of v1.0.11 on the test server. The page said a passing scale check opens the tools and linked to a box that such a sheet does not have.
- **Fixed:** 2026-12-29, branch fix-takeoff-browser-test (not merged). It now points to entering a line by hand from the written dimensions.

### BS-107 – Full view made the drawing smaller in a narrow window (Low)
- **Found:** 2026-12-29, browser test of v1.0.11 on the test server. At 572 px the side panel stayed beside the drawing, which fell to 13 % of the window.
- **Fixed:** 2026-12-29, branch fix-takeoff-browser-test (not merged). Under 900 px, Full view opens with the details hidden; Show details brings them back.

### BS-106 – The drawing moved when a tool was chosen (Medium)
- **Found:** 2026-12-29, browser test of v1.0.11 on the test server. The tool hint pushed the drawing down about 50 px, so clicks could land beside the item; dragging a point also selected the labels as text.
- **Fixed:** 2026-12-29, branch fix-takeoff-browser-test (not merged). The page scrolls by the same amount, so the drawing stays under the mouse; labels cannot be selected.

### BS-105 – A new line showed the confidence asked for, not the one saved (Low)
- **Found:** 2026-12-29, browser test of v1.0.11 on the test server. On a scanned sheet the list said High until a reload; the saved line was Medium, as it should be.
- **Fixed:** 2026-12-29, branch fix-takeoff-browser-test (not merged). The list shows the saved confidence.

### BS-104 – A scale or written value with a hyphenated fraction could not be read (Low)
- **Found:** 2026-12-29, building the scale presets (T1). `1-1/2" = 1'-0"` and `2'-1-1/2"` were refused as unreadable; only `1 1/2` with a space was read.
- **Fixed:** 2026-12-29, block T1 (PR pending). The scale check reads both forms. Test: tests/test_t1_scale_presets_applied.py.

### BS-103 – A person could not be added to a bid's team after the bid started (Medium)
- Found: 2026-12-29, while writing the user manual. Someone left out at bid start could never open the bid, and a person who left could not be replaced.
- Decided by the owner, 2026-12-29: the Bid Manager changes the team, with a reason.
- Fixed: 2026-12-29, B170: the Bid team page. Access change: needs a second reviewer.

### BS-102 – Service quote pages showed raw program text for a number (Low)
- Found: 2026-12-29, while making the manual's screenshots. Where: Service quote, its Lines and its Release page ("Tracked(value=Decimal(...").
- Fixed: 2026-12-29, B169. The number and its marker in words. No number was wrong.

### BS-101 – Pages wider than the window, and one database message shown to the user (Low)
- Found: 2026-12-29, full interface check of v1.0.10. Where: Build a ROM (2,114 px too wide at any width), 33 kinds of page at 1024 px; Document register, Bid file.
- Fixed: 2026-12-29, B169. No page is wider than the window at 1440, 1024, 800 or 572 px (187 kinds of page).

### BS-098 – The Excel estimate could differ from BidSuite by a cent on a line (Low)
- Found: 2026-12-28, 120-item bid X1. Seen: 17 of 120 lines differed by 0.01 in T5 Total Direct Cost.
- Fixed: 2026-12-28, B168. Owner's decision: BidSuite's rounding wins. The file adds the unrounded costs and rounds once.

### BS-097 – A supplier quote that says "Addendum 1 acknowledged" was proposed as an addendum (Low)
- Found: 2026-12-28, live test. Where: Files to register, after an upload.
- Fixed: 2026-12-28, B168. A line that only acknowledges an addendum no longer counts; a title line, an SF 30 line or the file name still does.

### BS-100 – The measuring page lacked common takeoff tools (Medium)
- Found: 2026-12-28, tool review asked for by the owner. Where: Take off sheet (the viewer).
- Seen: only Count, Length, Area and Volume. No markups, ruler, rectangle, perimeter, drops and risers, wall area, slope, curves, fitting counts, detail scales, snap, rotate, revision underlay, print, or a way to redraw a saved measurement.
- Expected: an estimator can do the whole takeoff on the page.
- Fixed: 2026-12-28, PR #229 (B166, B167). 74 browser checks and 9 server tests.

### BS-099 – On the measuring page the tools were a full screen above the drawing (Medium)
- Found: 2026-12-28, layout review asked for by the owner. Where: Take off sheet (the viewer).
- Seen: on a 1440 x 900 screen the drawing began about 1,170 pixels down a 2,330-pixel page. A person scrolled up to pick a tool and down to click. Zoom, undo and clear had keys only. Every tool button looked selected.
- Expected: the drawing and its tools on one screen; every action has a visible control (recognition over recall); the selected tool stands out.
- Fixed 2026-12-28, B165: tool bar that stays above the drawing (Pick a tool, Draw, Save), side panel (scale check, what you are measuring, Count for me, sheet progress), buttons for Undo point, Clear, Zoom and Fit width, the sheet opens at Fit width, a hint after choosing a tool. Layout only: no rule, record or saved value changed.
- Left as they are after the same review: Takeoff, Sheet register, grid, QA checks, legends and intake pages.

### BS-059 – List exports write negative numbers as text (Low)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Any list export (CSV).
- Seen: Difference exported as '-0.6547 with a leading apostrophe.
- Expected: A number.
- Cause: The guard against spreadsheet formulas treats a leading minus as a formula.
- Harness test: M\d-N-CSV-negative
- Confirmed fixed 2026-12-28: the harness check of a negative number in a list export passes (run-1228d). PR #228 (not merged).

### BS-063 – A due date in the past is accepted without a word (Low)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Start a new bid.
- Seen: A bid due last week went straight on to the next screen.
- Expected: A warning.
- Harness test: B-due-in-past
- Fixed 2026-12-28, B163: the first screen says the date has passed and needs a tick to go on. A service quote is not checked. PR #228 (not merged).

### BS-064 – An empty file and a program file (.exe) are stored as bid documents (Low)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Upload files.
- Seen: Both 'Stored ... as revision 1'.
- Expected: An empty file refused; a file type that is no document refused or warned. Design 4C names no list.
- Harness test: B-file-empty, B-file-exe
- Fixed 2026-12-28, B163: an empty file and a program (by ending or by its first bytes) are refused. TODO(design): 4C names no list. PR #228 (not merged).

### BS-066 – 'Indirects (T6): Unknown – nothing priced yet' on a bid that has no indirect rows and a complete price (Low)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Bid page, Totals.
- Seen: Shown on four master bids whose T6 holds only Overhead and Fee, beside a known selling price.
- Expected: 0, or 'none' (5.1: a total of no components is Known zero).
- Harness test: M\d-N-TOT-Indirects
- Fixed 2026-12-28, B163: reads "0.00 – none entered". PR #228 (not merged).

### BS-067 – While the database is down the page says only 'Server Error (500)' (Low)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Every page.
- Seen: No word on what to do. Pages worked again without a restart once the database was back.
- Expected: A plain message: try again shortly or tell the Administrator (11.2a).
- Cause: No 500 page template.
- Harness test: R-db-outage-message
- Fixed 2026-12-28, B163: plain 500 and 404 pages. PR #228 (not merged).

### BS-068 – The takeoff read READY FOR QUOTING with the intake complete and no sheet or line (Low)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Takeoff page.
- Seen: Seen once during the run, after 'Complete intake' and before any drawing was added: label READY FOR QUOTING, 'No takeoff lines yet'. Not seen before the intake (label DRAFT).
- Expected: DRAFT until at least one line exists.
- Cause: Not verified.
- Fixed 2026-12-28, B163: with no takeoff line the label stays DRAFT. PR #228 (not merged).

### BS-070 – With 5,000 takeoff lines the Takeoff page takes 4.6 seconds and the QA page 2.5 seconds (Medium)
- Found: 2026-12-27, validation harness run. Where: Takeoff; Takeoff QA checks.
- Seen: p95 4.60 s and 2.48 s over 7 loads each, on a 2-core test machine; the bid summary took 1.0 s and the lists 0.4 s. With 8 people loading 4 pages each at once the slowest page took 44 s.
- Expected: p95 under 2 s for grids of up to 5,000 lines (11.6, a target the design marks Unknown until load-tested).
- Cause: Not verified. The Takeoff page lists every line without paging.
- Harness test: P-page-takeoff-page, P-page-takeoff-qa
- Cause: the QA checks read the same lines six times, and the page listed every line. Fixed 2026-12-28, B163: read once, 200 lines a page. PR #228 (not merged).

### BS-071 – One estimate-grid test fails at random when a bid's random ID contains '777' (Low)
- Found: 2026-12-27, test run. Where: tests/test_b20b_estimate_grid.py (formula columns cannot be typed).
- Seen: the check that '777' is not on the page matched part of a bid ID in the page address. The next run passed.
- Expected: the check looks only at the value cells.
- Fixed 2026-12-28, B163 (test only). PR #228 (not merged).

### BS-081 – A service quote started by someone else cannot have an estimator on its team (Low)
- Found: 2026-12-28, run-1228c. Where: Start a service quote.
- Seen: the start page has no Estimator field. When the Contracts Lead starts the quote, the estimator gets 403 on the release inputs.
- Expected: the team can include the estimator. The design (7.11) does not list the start fields: TODO(design).
- Cause: TEAM_FIELDS in app/servicequote/pages.py has no estimator.
- Harness test: SQW-S-bid_inputs
- Fixed 2026-12-28, B163: the start page has an Estimator field. PR #228 (not merged).

### BS-089 – A failed AI connector test says only "failed" (Low)
- Found: 2026-12-28. Where: AI connectors, Test connection.
- Seen: the reason (wrong key, no credit, wrong model, no answer, worker not running) was not shown; the 120-second limit could not be raised for a slow in-house model.
- Fixed 2026-12-28, B162: the reason in plain words, never a key; BIDSUITE_AI_TIMEOUT_SECONDS can be set in the app settings file. PR #228 (not merged).

### BS-090 – The AI evaluation kit could never run on a real install (Medium)
- Found: 2026-12-28. Where: bidsuite manage ai_eval (10.7).
- Seen: its SAMPLE bid had no team, so nobody could tick and approve its data handling; every call was refused and a report of zeros was stored.
- Fixed 2026-12-28, B162: every Compliance Officer joins that bid; without an approval the kit stops before the first call and says what to do. PR #228 (not merged).

### BS-091 – The same AI count could be accepted twice, doubling the takeoff (High)
- Found: 2026-12-28. Where: AI review panel, TKO-03. Found with live ChatGPT on the test instance.
- Seen: two accepts of one symbol on one sheet made two lines (11 + 11 boxes); only a double-count warning showed, and a warning does not hold READY FOR QUOTING.
- Fixed 2026-12-28, B164: the second accept is refused and names the line that holds the count. PR #228 (not merged).

### BS-092 – A row read from a replaced sheet was refused with a puzzling message (Low)
- Found: 2026-12-28. Where: AI review panel.
- Seen: "TKO-02: the row must cite a page of a sheet in the register".
- Fixed 2026-12-28, B164: it says the sheet was replaced and what to do. PR #228 (not merged).

### BS-093 – On a revised sheet, counted items took the schedule title as their name (Medium)
- Found: 2026-12-28. Where: AI count on a revised sheet.
- Seen: the line read "VAV BOX SCHEDULE" instead of the box, because the replaced sheet's legend was no longer used.
- Fixed 2026-12-28, B164: until the new legend is read, the replaced sheet's legend names the symbol. PR #228 (not merged).

### BS-094 – The data-handling refusal did not say which kind of information was missing (Low)
- Found: 2026-12-28. Where: AI tasks on a quote.
- Seen: "The data approval does not cover every category on the inputs".
- Fixed 2026-12-28, B164: it names the category and the next step. PR #228 (not merged).

### BS-095 – A bid's information categories could not be changed after bid start (Medium)
- Found: 2026-12-28. Where: Data handling page (5.5).
- Seen: a bid started with none could not take AI on a later quote, and could not be raised to FCI or CUI.
- Fixed 2026-12-28, B164: a team member adds a category; uploads and AI then close until the Compliance Officer approves again. TODO(design): 5.5 names no page; nothing can be taken off. Security change: needs a second reviewer. PR #228 (not merged).

### BS-096 – The AI offer shown after uploading an addendum could not run (Medium)
- Found: 2026-12-28. Where: AI tasks, "Proposed addendum on upload".
- Seen: "Unknown gate input: addendum".
- Fixed 2026-12-28, B164: it reads the uploaded file, marked as not confirmed yet. PR #228 (not merged).

### BS-080 – Once, the bid page did not show "Submitted" straight after Submit (Medium)
- Found: 2026-12-28, run-1228c, extra run of master M6. Where: Bid page after "Submit the bid".
- Seen: the post redirected and the next page did not contain "Submitted"; a later read showed Status: Submitted, so the write was kept. Not seen again in 3 repeats of M6 or about 10 other submits.
- Expected: the page after Submit shows the new status.
- Cause: Not verified. A stale cached status is one possibility; nothing proves it.
- Harness test: M6-S-submit_bid
- Cause found 2026-12-28: a page read the bid first and its revision second. When a Submit landed between the two, another person's page kept the old status under the new revision (reproduced in tests/test_b155_stale_status.py). A second weak spot was closed too: after a refused save, the next save could leave the revision unchanged.
- Fixed 2026-12-28, B155, PR #228 (not merged). Rules-engine change: needs a second reviewer.

### BS-085 – The company's address, telephone and e-mail are not held, so letters and forms leave them blank (Medium)
- Found: 2026-12-28. Where: Administration, company registration; proposal letter, SF 24 principal, SF 1442 and SF 1449.
- Expected: entered once in company settings and used everywhere. TODO(design): 4D.3 and 7.10 hold no such field.
- Fixed 2026-12-28, B156, PR #228 (not merged): entered once under Administration, Registration; printed on proposal and quote letters, SF 18, SF 24, SF 1442, SF 1449 and mapped forms. A joint venture's own address is still not held.

### BS-086 – A small bid takes about 100 separate saves before Submit (Medium)
- Found: 2026-12-28, two-person run. Counted from the server log up to Submit: commercial 99, state 107, federal 143. The harness saves each row by itself, so a person using multi-row saves needs fewer; the number for a person is Not verified.
- Expected: a small shop finishes a simple bid with far less typing (owner's goal: faster and still accurate). The design sets no number.
- Largest groups: takeoff, 20 release checks, uploads, step starts. Not fixed; needs a design decision on what a simple bid may skip or accept together.
- Improved 2026-12-28, B160 and B161, PR #228 (not merged): commercial 99 to 60 saves, federal 143 to 101, before the takeoff checklist also got one save (see REPORT.md for the final count). Added: all release checks on one page, start every ready step, paste rows from a spreadsheet, answer the takeoff checklist at once, company production rates.

### BS-087 – The Word templates LT01 to LT20 are only blank files; none is filled from the bid (Low)
- Found: 2026-12-28. RFI, subcontractor RFQ, change order request, submittal and transmittal are typed by hand. LT06 now has a generated version (BS-082).
- Partly fixed 2026-12-28, B157, PR #228 (not merged): the RFI letter (Outputs) and the change order request (Contract changes) are made from the bid. The other templates are still blank files.

### BS-088 – A payment application's schedule-of-values lines cannot be filled on a mapped form (Medium)
- Found: 2026-12-28, SAMPLE test form T05 (continuation sheet). Where: Form mapper.
- Seen: the mapper fills one value per field; it has no source for repeating lines (item, scheduled value, work completed, stored material, retainage), so the form could not even be published. The Schedule of values report holds the scheduled values only.
- Expected: after award, the pay application and its continuation sheet fill from the schedule of values. TODO(design): 7.12 names no pay-application columns.
- Fixed 2026-12-28, B158, PR #228 (not merged): Pay applications page; its lines and totals fill a mapped form, which is refused when it has too few lines.

### BS-083 – A mapped customer form could not take the price, project, customer or bid guarantee (High)
- Found: 2026-12-28. Where: Administration, Form mapper. State bid forms and bond forms would have come out mostly blank.
- Fixed 2026-12-28, B153, PR #228 (not merged). A price is filled only once it is approved and confirmed.

### BS-082 – A commercial or state bid had no proposal letter, so exclusions and clarifications never reached the customer (High)
- Found: 2026-12-28, reviewing the outputs as a small-shop estimator. Only a price table was made for the customer.
- Fixed 2026-12-28, B153, PR #228 (not merged): Outputs, "Generate the proposal letter".

### BS-079 – The BS-075 change made a defense subcontract service quote lose its T12 release checks (AT-E30 failed) (High)
Fixed 2026-12-28, PR #228. Introduced the same day, caught by the full test suite before merge. T12 release lines show for
every bid again, and a quote that has been worked through construction steps 1-9 keeps the 5.3 construction rule; only a
quote that has not follows the shorter 7.11 path. TODO(design): 7.11 does not say which rule applies; please confirm.

### BS-078 – Starting a service quote with a Contracts Lead was refused, so no full-team quote could start (High)
Fixed 2026-12-28, PR #228. Introduced by the BS-074 change the same day and caught by the harness before merge. Contracts Lead
is not a 4B bid-team designation; the start page now adds that person as a member. Regression now posts the real page.

### BS-077 – The SAM.gov exclusion was free text, so "Yes" or "Active exclusion" passed release check 3 (High)
Fixed 2026-12-28, PR #228. Expected: an excluded supplier can never pass 9.8 check 3. Cause: the B152 page took typed text and
check 3 stops only the exact word "Excluded". The page now offers "No exclusion found" or "Excluded" (FASCSA result likewise).
Still open in the service: record_sam_check accepts any text, so another caller must pass "Excluded" exactly.

### BS-076 – Saving a quote's price with any date on the Suppliers page gives a server error (High)
Fixed 2026-12-28, PR #228. Steps: Purchasing › Suppliers and quotes › Record a quote's price and delivery, fill Quote date.
Expected: saved. Actual: HTTP 500 (TypeError). Cause: the B152 page passed a plain date to a TrackedDate field. Found by the
harness lifecycle; regression in tests/test_b152_purchasing_pages.py.

### BS-055 – Purchasing after award has almost no pages, so a package can never be released or closed and a contract with a subcontract can never be closed out (High)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: PO and subcontract packages; Contract closeout.
- Seen: After Start Purchasing the package TP-CTRL showed 12 release checks failing ('no award record', 'no Selected supplier', ...). No page downloads or uploads the buyout workbook (9.5), adds vendors or quotes, selects a quote, records the award record, receipts, waivers or payrolls, or closes or withdraws a package. Contract closeout then says 'package TP-CTRL is HOLD (9.9)' and Approve is off for good.
- Expected: The 9.x purchasing work can be done by a person without AI, through to CLOSED, so prime closeout can be approved (7.12a).
- Cause: Purchasing services exist (workbook, workbookimport, vendors, selection, awardrecord, closeout, changerules ...) but only the packages and package pages call them. The AI tasks were the only writers.
- Not fixed. several blocks of pages. Proposed order: buyout workbook download and upload; award record and selection; receipts, waivers, close and withdraw.
- Harness test: M1-S-contract_closeout
- **Fixed 2026-12-28 (B152), PR #228, not merged:** pages Suppliers and quotes, Award record, Package reviews, Receipts and closeout, and buyout workbook download/upload; they call the existing services. TODO(design): Section 9 names no screens. Tests: tests/test_b152_purchasing_pages.py. Full lifecycle retest pending in the harness.

### BS-075 – A service quote stays On hold on the construction steps, so it can never be Submitted or Awarded (High)
- Found: 2026-12-28, same run.
- Seen: With every T12-S check passed and the quote letter generated, the bid page shows "On hold, 35 items" (steps 0 to 9, G-2 roles). Submit needs READY.
- Expected: A service quote follows the shorter path and its status follows 5.3 (7.11 step 6).
- Cause: Status is worked out from the construction step engine; release.py leaves bid status unchanged.
- Not fixed. Larger than a fix; needs a design decision on what makes a service quote READY.
- **Fixed 2026-12-28 (B151), PR #228, not merged:** a service quote is READY on step 0, the gates that block READY (not G-4), the T12-S checks and both approvals; construction steps 1-9 and T12 no longer apply. TODO(design): 7.11 / 5.3. Full lifecycle retest pending in the harness.

### BS-074 – A service quote's team has no Contracts Lead or Authorized Official, so it cannot be released or submitted as a normal user (High)
- Found: 2026-12-28, validation harness (`validation/harness/run_service_quote.py`), SAMPLE quotes on an isolated instance.
- Seen: The start page offers only a Second Reviewer and a Pricing Approver, and no page adds a team member. The estimator's quote then stops at bid type (Contracts Lead: 403). The customer-flowdown review and Submit also need people who are not on the team.
- Workaround tried: the Contracts Lead starts the quote. That reaches the quote letter; the Authorized Official still gets 403 on the status page.
- Expected: The people 4D.4 A, 7.11 (T12-S) and 5.3 require can be put on the quote's team.
- Cause: StartForm in app/servicequote/pages.py has two team fields only.
- Not fixed. 7.11 does not name the team fields: needs the owner's decision.
- **Fixed 2026-12-28 (B151), PR #228, not merged:** the start page also takes a Contracts Lead and an Authorized Official. TODO(design): 7.11 names no quote team. Tests: tests/test_b151_service_quote_ready.py.

### BS-073 – The Cost proposal price is never shown or produced, and can differ from the submitted price with no warning (High)
- Found: 2026-12-28, same run.
- Seen: Cost elements give 90,000.00 (50,000 + 20,000 + 0 + 1,500 + 6,000 + 25 % of 50,000). No page shows it and there is no cost-element workbook. The price schedule that was approved and packaged totals 82,952.42, from the bid-form lines. No check compares the two.
- Expected: The cost-element workbook (or the buyer's format) is produced (7.5b Output). The design does not say how it must tie to the bid-form lines: TODO(design).
- Cause: CostProposalStrategy.price() is used by no page or output (BLOCKNOTES B50b: "Not built: the cost-element workbook output").
- Not fixed. Larger than a fix; needs a block.
- **Fixed 2026-12-28 (B150), PR #228, not merged:** the cost-proposal page shows the proposed price and downloads a cost-element workbook; step 6 and price approval are held until the price schedule is within $1.00 of it. TODO(design): 7.5b gives no tie rule.

### BS-072 – A Cost proposal bid can never be submitted: no page records the threshold table row or the expected award date (High)
- Found: 2026-12-28, validation harness (`validation/harness/run_variants.py V-CP`), SAMPLE bid on an isolated instance.
- Seen: Steps 0 to 9 pass, then Submit is refused: G-16 "Certified-data threshold row (AT-CP3) Not verified". The row needs app.estimating.thresholds.add_row(), record_check() and record_award_date(); no page calls any of them.
- Expected: A person records the row, checks it and records the expected award date in the app (7.5b, 4D.4 D).
- Cause: Services built, no pages (TODO(design) in models.py RegulatoryThreshold: no Company page named for it).
- Not fixed. Needs the owner's decision on where the pages go. The gate is correct to hold.
- **Fixed 2026-12-28 (B150), PR #228, not merged:** new Administrator page Threshold table (add and check a row); expected award date recorded on Cost data. TODO(design): 4D.3 names no page. Tests: tests/test_b150_cost_proposal_gaps.py.

### BS-062 – A negative production rate or unit cost is accepted with no warning (Medium)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Estimate line.
- Seen: Production rate -4 saved: labor hours -28.875 and labor cost -1,908.02. Unit cost -5 saved: material cost -577.50.
- Expected: Refused, or a clear warning; a credit is its own line with a reason.
- Cause: The tracked input accepts any number below 100 trillion.
- **Fixed 2026-12-28 (B149), PR #228, not merged:** negative rates, hours and costs are refused on estimate and service-quote lines (owner: use estimator judgement). TODO(design). Tests: tests/test_b149_no_negatives.py.
- Harness test: B-prod-negative, B-mat-negative

### BS-056 – Starting two bids in two browser tabs mixes them up (Medium)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Start a new bid (wizard).
- Seen: Tab A filled Bid basics, tab B filled Bid basics with another bid number, tab A finished: the bid was created with tab B's number and name. In an earlier parallel run a Federal bid was created as State and local the same way.
- Expected: Each tab keeps its own answers, or the second start warns that it replaces the first.
- Cause: The wizard keeps one draft per sign-in session.
- **Fixed 2026-12-27 (B147), PR #228, not merged:** Each start of the wizard has its own draft, named in the address when there is more than one. Tests: tests/test_b147_medium_fixes.py. Harness retest: pending.
- Harness test: X-two-tabs-wizard

### BS-057 – A server error leaves no record anywhere (Medium)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Web logs.
- Seen: Three HTTP 500 answers left no traceback in the web log, the worker log or the audit log. The harness had to add its own log handler to find the cause.
- Expected: Each server error is written to the log with its cause (11.1 logging).
- Cause: LOGGING has no handler for django.request; Django's default sends errors by email to ADMINS, which is empty.
- **Fixed 2026-12-27 (B147), PR #228, not merged:** A django.request log handler writes the path, error type and code locations (not the message or values) to the log. Tests: tests/test_b147_medium_fixes.py. config/ needs a second reviewer.

### BS-058 – On a bid with no wage decision the price stays Not verified, yet it can be approved and submitted, and the priced bid schedule says 'DRAFT, do not submit' (High)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Estimate (T5), price approval, Outputs.
- Seen: On the state GMP, defense unit-price, commercial T&M and federal cost-plus master bids every labor line read '(Not verified)' because no wage decision is cited. Step 7 approved the price, the bid reached SUBMITTED, and the priced bid schedule generated after approval was headed 'DRAFT, do not submit: not verified: line 1, 2'. Typing any text in 'Wage Decision ID/Mod' removes the mark, which is an undocumented workaround.
- Expected: Either a person can record that no wage decision applies (and by whom), or the price cannot be approved while it is Not verified (5.1: Not verified is not usable for approval).
- Cause: 7.6 'when one applies; otherwise Not verified' has no record of whether one applies (TODO in estimate.py).
- **Fixed 2026-12-27 (B148), PR #228, not merged:** Price approval is refused while a bid line is Not verified, and names the lines. The Contracts Lead records 'No wage decision applies' with a reason (never deleted, can be withdrawn). Typed text no longer clears the mark. Tests: tests/test_b148_wage_record.py. Harness retest: pending.
- Harness test: M\d-O-SCHED-draft

### BS-060 – A bid number already in use ends in a bare error page after all four start screens (Medium)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Start a new bid, last screen.
- Seen: HTTP 500 'Server Error' on Start bid; nothing on the first screen says the number is taken.
- Expected: Refused on the first screen with 'this bid number is already used'.
- Cause: The unique constraint is the only check.
- **Fixed 2026-12-27 (B147), PR #228, not merged:** A used bid number is refused on the first screen with words. Tests: tests/test_b147_medium_fixes.py. Harness retest: pending.
- Harness test: B-dup-bid-number

### BS-061 – JOC bids cannot clear gate G-4 without typing an internal ID the pages never show (Medium)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Pricing inputs, JOC.
- Seen: 'JOC book edition check' takes text; G-4 clears only when that text is the internal ID of a verified regulatory check, which appears only in the browser address bar.
- Expected: A list of the bid's checks to choose from.
- Cause: pricingterms._joc_verified() reads a UUID from a text field.
- **Fixed 2026-12-27 (B147), PR #228, not merged:** The JOC book edition check is chosen from a list of the bid's regulatory checks. Tests: tests/test_b147_medium_fixes.py. Harness retest: pending.
- Harness test: T-JOC

### BS-065 – A damaged PDF added to the Sheet Register ends in a bare error page (Medium)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Sheet Register.
- Seen: HTTP 500 on 'Add to the Sheet Register' for a PDF with a valid header and unreadable content.
- Expected: 'This file cannot be read as a PDF' beside the button.
- Cause: The analyzer's error is not caught by the page.
- **Fixed 2026-12-27 (B147), PR #228, not merged:** A PDF that cannot be read is refused with words on the Sheet Register. Tests: tests/test_b147_medium_fixes.py. Harness retest: pending.
- Harness test: B-drawing-corrupt

### BS-069 – The takeoff grid loses everything typed when more than 41 rows are saved at once (Medium)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Takeoff > Enter lines in a grid.
- Seen: 60 rows pasted and saved: a bare 'Bad Request' page, nothing saved, the typed rows gone. 40 rows save in under 2 seconds. The page allows up to 500 rows.
- Expected: Up to 500 rows save, or the page says how many it takes.
- Cause: Django refuses a form with more than 1,000 fields (DATA_UPLOAD_MAX_NUMBER_FIELDS); a row has 24.
- **Fixed 2026-12-27 (B147), PR #228, not merged:** DATA_UPLOAD_MAX_NUMBER_FIELDS raised to 15,000. Tests: tests/test_b147_medium_fixes.py. config/ needs a second reviewer. Harness retest: pending.
- Harness test: P-grid-60-rows

### BS-050 – No page to approve a bid-line difference, so any unit price that rounds blocks step 6 (High)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Bid-form reconciliation (T10), step 6.
- Seen: A unit-price line of 3 EA left a difference of 0.002 after rounding the unit price to the cent. Step 6 failed with 'Line 0002: difference 0.0020 has no allowed category'. reconcile.approve_difference() was called by no page.
- Expected: The Pricing Approver approves the difference in an allowed category with an explanation (7.7 step 5).
- Cause: Service built in B24, page never built.
- **Fixed 2026-12-27 (B146), branch `validation-harness`, PR pending:** Bid form page lists the lines that wait and the Pricing Approver approves each with category, explanation and evidence file. Branch validation-harness. Retested by the harness (M\d-S-differences, M\d-S-steps_0_to_6). Not merged, not released.

### BS-051 – Release check 21 (FASCSA) can never pass on a Federal or Defense bid (High)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Release checklist, check 21.
- Seen: Pass refused: 'FASCSA provision applicability not recorded: seed and verify the 52.204-29 and 52.204-30 regulatory checks'. fascsa.seed_checks() and fascsa.record_search() were called by no page.
- Expected: A person adds the FASCSA checks and records the SAM.gov search (9.4).
- Cause: Services built in B73c, page never built.
- **Fixed 2026-12-27 (B146), branch `validation-harness`, PR pending:** Regulatory checks page has 'Add the FASCSA checks' and 'Record the search' on Federal and Defense bids. Branch validation-harness. Retested by the harness (M\d-S-release, M\d-S-steps_0_to_6). Not merged, not released.

### BS-052 – With a wage decision on the bid, a subcontract-only estimate line blocks step 3 (High)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Gate G-5.
- Seen: 'T5 CTRL-0001: classification (blank) not in SAMPLE-WD-1 / Mod 0: labor cost Unknown (G-5)' on a line whose labor is Not applicable.
- Expected: G-5 looks only at lines that use prevailing-wage labor (7.4d rule 1).
- Cause: wagedecisions.problems() checked every estimate line.
- **Fixed 2026-12-27 (B146), branch `validation-harness`, PR pending:** Lines whose labor cost is Not applicable are skipped. Branch validation-harness. Retested by the harness (M1-S-steps_0_to_6). Not merged, not released.

### BS-053 – After 'Record awarded' on the status page, the Closeout page can never record the result and its deadlines (Medium)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Submit or record the result; Closeout (step 10).
- Seen: Closeout page answered 'AWARDED → AWARDED is not a Bid transition' and kept saying 'No result recorded yet'.
- Expected: Either page can be used first (4D.4 F).
- Cause: closeout.record_result() always made the status change again.
- **Fixed 2026-12-27 (B146), branch `validation-harness`, PR pending:** When the status already equals the result, the closeout record and deadlines are saved without a second status change. Branch validation-harness. Retested by the harness (X-award-then-closeout). Not merged, not released.

### BS-054 – Step 10 could not be started or accepted once the result was recorded (High)
- Found: 2026-12-27, validation harness run (`validation/`), SAMPLE bids on an isolated instance of `main` b3c7a27. Where: Bid page step 10; Approvals inbox.
- Seen: 'Start this step' was off with 'Starts once the bid is submitted' on an awarded bid; when started earlier, the acceptance never reached the Bid Manager's inbox because the inbox lists open bids only.
- Expected: Step 10 is accepted with the result document, so after the result (11.6 permission matrix).
- Cause: start condition status:SUBMITTED meant exactly SUBMITTED; home.OPEN left out decided bids.
- **Fixed 2026-12-27 (B146), branch `validation-harness`, PR pending:** A bid with a recorded result counts as submitted; the inbox shows a decided bid while its step 10 waits. Branch validation-harness. Retested by the harness (M\d-S-step10, X-award-then-closeout). Not merged, not released.


### BS-046 – One slow AI answer holds up every other user (Medium)
- Found: 2026-12-27, from the code, while fixing BS-045.
- Seen: gunicorn runs its default single worker, one request at a time, and a page waits for its AI answer
  (up to 300 seconds with the one schema retry). Nobody else's page loads meanwhile.
- Not a simple setting: pypdfium2 is used in page code and is not thread-safe, and with no CACHES
  setting each process keeps its own cache (the used sign-in codes and rate limits are in it).
- **Fixed 2026-12-27, PR #227 (B144, B145):** one web process serves 16 requests at once in threads, with the PDF
  libraries taking turns; the worker makes 8 AI calls side by side; and a page that waits for the AI holds no lock
  on its bid. Checked with a 20-second AI answer: another person's page took 0.5 seconds (17.7 before), and four AI
  questions together took 9 seconds (36 before). Not yet released. TODO(design): 4.4 names no such numbers.

### BS-049 – A failed AI call or a used-up AI budget shows a bare error page (Medium)
- Found: 2026-12-27, while fixing BS-046: with a wrong key, or no answer in time, the page ended in "Internal Server
  Error", because the pages did not expect the relay's own error; the bid's AI page and the company setup page did
  not expect a used-up budget either.
- **Fixed 2026-12-27, PR #227 (B145):** these pages show the reason. Not yet released.

### BS-048 – Adding a connector with a name used before ends in an error page (Low)
- Found: 2026-12-27, from the code (not tried on the page).
- Seen: a connector name is unique and a removed connector keeps its row, but `registry.add()` does not check
  the name first, so the database refuses the save and the page has no message for it.
- **Fixed 2026-12-27, PR #227 (B145):** the page says the name is already used. Not yet released.

### BS-047 – Every AI task's schema breaks OpenAI's strict output rules (High, blocker for OpenAI)
- Found: 2026-12-27, from the code, while fixing BS-044. Not verified against the real service.
- Seen: in "schema" output mode the clients sent `strict: true` with pydantic's plain schema. OpenAI's rules
  need `additionalProperties: false` on every object and every field listed as required; all 42 task schemas
  missed both. Test connection sends no schema, so it could succeed while every task failed.
- **Fixed 2026-12-27, PR #226 (B143):** the clients turn the schema into the strict form before sending it; the
  gateway still checks answers against the task's own schema. Not yet released.

### BS-044 – No AI call could finish on an installed instance (High, blocker)
- Found: 2026-12-27, test instance (release Not verified), `/administration/ai-connectors/`, OpenAI connector.
- Seen: "Replace key and test" hung, then showed a bare "Internal Server Error". The new key was not saved
  and Last test still read "Not tested".
- Cause (reproduced with gunicorn, the worker and PostgreSQL): `AuditMiddleware` runs each page in one
  transaction, and the relay wrote the worker's queue row inside it. The worker sees only committed rows,
  so it never got the call. This hit every AI task on every page, not only the connector test.
- **Fixed 2026-12-27, PR #226 (B142):** the relay queues the call on its own connection; the connectors page commits a
  new key before testing it, and keeps it when the test fails. Not yet released.

### BS-045 – The web server stopped any page after 30 seconds, but an AI answer may take longer (High)
- Found: 2026-12-27, while looking into BS-044.
- Seen: the Dockerfile set no gunicorn `--timeout`, so its default of 30 seconds applied. One AI attempt may
  take 150 seconds and 10.4 allows two.
- **Fixed 2026-12-27, PR #226 (B142):** the limit is 330 seconds. One request at a time remains: BS-046. Not yet released.

### BS-028, BS-029, BS-037 and BS-038 – Design questions, answered by the owner on 2026-12-27
- **BS-028, no change:** G-17 keeps reading the company size status; the bid's own check does not clear it. Bid facts
  says so and links to the company record (B129).
- **BS-029, fixed (B141):** step 5 waits for the bid decision as well as the scope map.
- **BS-037, fixed (B141):** the SF 1442 takes the offeror's name (item 14) and the approved price of each bid line (item
  17, up to 8 lines). The SF 24 takes the bond percentage, the not-to-exceed amount and the invitation number of an
  imported SF 30. A value that is Unknown or Not verified stays blank and is listed. Still typed by hand, because the bid
  does not hold them: addresses, telephone, and the invitation number when no SF 30 was imported.
- **BS-038, fixed (B141):** Outputs makes a priced bid schedule (PDF) from the bid form, to the cent, with no cost or
  markup in it. It says DRAFT until the price is approved.

### BS-002, BS-017, BS-018, BS-020, BS-021, BS-022 – Names, times and words that mislead (Low, Medium)
- **Fixed 2026-12-27 (B140):** settings history shows the person's name, not a number (BS-002). The takeoff intake says
  whether a company default exists (BS-017; the markup rates came in B136). Form editions says that no form is listed
  yet instead of "Complete" (BS-018). The quote field is `internal_quote`; the 7.4 column keeps its name (BS-020).
  Times and "today" on a bid's pages are in the bid's own time zone, and every time names its zone (BS-021). BS-022:
  the C1 to C5 heading, the baseline reason, the used-ID message, Undo only on the list it belongs to, "an amount such
  as 1250.00" beside money fields, and the cost-code box is closed with the reason when no list is loaded.

### BS-011 and BS-032 – Wage decisions and the estimate (Medium)
- **Fixed 2026-12-27 (B139):** a new estimate line starts with the governing decision; one button names it on lines with
  labor that do not, or that name the one it replaced. A labor class with another name is matched to a classification
  once. A modification starts with the replaced decision's rates, marked carried over until the check is recorded.

### BS-030 and BS-031 – Limit on subcontracting (Medium, Low)
- **Fixed 2026-12-27 (B139):** the cap check asks for the official source, section and address, and says what G-6 still
  needs. The kinds of contract use the clause's words.

### BS-012, BS-023 and BS-041 – Rules that had no page (Medium)
- **Fixed 2026-12-27 (B138):** "Add an item that is not on the takeoff" on the estimate makes an Item ID ending in -EST
  (BS-012). In the Approvals inbox, step 7 can be returned to steps 4 to 6 with a reason (BS-023). Contract changes has
  its own page after award: record, deadline, owner, status, legal hold (BS-041).

### BS-009 – Bid-form rollup and markups stay Unknown with a fully priced estimate (High)
- Found: 2026-12-22, v1.0.2, PMI-27-002: base amounts and allocations were typed by hand; a bid-form row kept the
  rollup of its last save; a rounding rule in words gave an Unknown unit price without a message.
- **Fixed 2026-12-27 (B136):** a T6 "% of Cost" row can let BidSuite work out its base (direct cost, or direct cost plus
  indirects). The bid form can spread indirects and markups in proportion to cost, to the cent. Both follow every
  change of the estimate. "To the cent" and "whole dollar" are understood; other text is refused with the fix.

### BS-034 – The price looks complete while selected quotes have Unknown sales tax (High)
- Found: 2026-12-23, v1.0.4, PMI-27-002.
- **Fixed 2026-12-27 (B136):** a selected quote with an Unknown part holds the bid and step 6 (QA 7.6-QT), and the
  estimate, markups, quotes and bid form each show the count, the quotes and what is missing.

### BS-036 – SF 1442 can be filled with no amendment acknowledged, without a warning (High)
- Found: 2026-12-23, v1.0.5, PMI-27-002.
- **Fixed 2026-12-27 (B137):** an addendum document that no recorded addendum names holds the bid, the SF 1442 and
  release check 1. "Record a change" lists them to tick; a document of an addendum recorded earlier is tied to it
  without reopening steps. Importing the SF 30 ties its own document.

### BS-010 – Estimate lines need "Known zero" typed in every unused cost part (Medium)
- **Fixed 2026-12-27 (B136):** "Kind of line" on the estimate form writes "Not applicable" in the parts that kind does not
  use. An amount already there is refused, never overwritten.

### BS-015 – Addendum detection flags supplier quotes (Medium)
- **Fixed 2026-12-27 (B137):** a file uploaded as "Proprietary quotes" is only checked for being a duplicate.

### BS-033 – An option price inside a quote is easily left out of the subcontracting share (Medium)
- **Fixed 2026-12-27 (B136):** the estimate lists each line whose subcontract quote was entered for another Item ID.

### BS-016 – Takeoff and grid forms lose or hide recorded values (Medium)
- Found: 2026-12-21/22, v1.0.2: a takeoff line's dropdowns looked blank; Escalation bearer looked blank after it was
  saved; a sheet revision counted superseded lines as moved.
- **Fixed 2026-12-27 (B135):** Pricing inputs says "Keep: <what is recorded>" on Escalation bearer. A revision counts
  current lines only. The takeoff dropdowns were checked: the page sends the saved values as selected, so nothing
  was lost there; a test now holds it (`tests/test_b135_takeoff_list.py`).
- Also (BS-022): long lists of open checklist points on the Takeoff and QA pages are folded, with their count.

### BS-026 – A percentage markup typed as 12 is taken as 1,200 % without a warning (High)
- Found: 2026-12-22, v1.0.3, PMI-27-002 T6 rows M-02 to M-05.
- Seen: "Rate or Amount" for "% of Cost" is a fraction (0.12 = 12 %), but the form only says "a
  number". The first run typed 12, 1.5, 1.2 and 10; the selling price read $25,160,700.92 instead of
  $1,220,832.46, and the markup check (7.6-MM) still read Passed at 594.59 % markup on cost.
- Expected: say "enter 12 % as 0.12" on the field, or take a percent; warn above a set limit.
- **Fixed 2026-12-26 (B134), PR #219:** the field says to enter 12 % as 0.12, and a rate above 100 % is listed as a
  warning above the grid. The 7.6-MM check itself is unchanged.

### BS-019 – Fields without labels and raw codes on screens (Medium, accessibility)
- Found: 2026-12-21, v1.0.2.
- Seen: several Release inputs text boxes (surety, sources, address) have no programmatic
  label; the wizard shows codes ("SealedBid", "DirectFederal", "QualificationsOnly") instead of
  plain labels (11.2a); the time zone is a free-text box; routing has two fields labelled "Q3.".
- **Fixed 2026-12-26 (B134), PR #219:** plain words for the wizard choices, a list of common time zones, two different
  Q3 labels, and a name for every source box on Release inputs.

### BS-008 – Routing Q4 is free text but pricing needs an exact payment type (High)
- Found: 2026-12-21, v1.0.2. Test: `test_bs008_*` (xfail). Known `TODO(design)` in `pricing.py`.
- Seen: answering Q4 "Firm-fixed-price with monthly progress payments…" left G-4 failed with
  "Payment type Unknown". Only the exact strings "Lump sum / FFP", "FP with EPA", "Unit price",
  "GMP" or "T&M / labor-hour" work, and routing cannot be edited after the bid starts.
  The first test bid (PMI-27-001) is stuck; a second bid had to be started.
- Expected: Q4 is a choice list of the registered payment types (with free-text notes beside
  it), and routing answers can be corrected after start with a logged reason.
- **Fixed 2026-12-26 (B134), PR #219:** Q4 is a list of the payment types, and the Contracts Lead can correct it on
  Bid facts. PMI-27-001 can be unstuck there. Notes beside Q4 are not built (no column in the design).

### BS-004 – Money shown with four decimals and no thousands separators (Low)
- Found: 2026-12-21, v1.0.2 test instance, during the example-bid run.
- Where: Approval thresholds (`/administration/company/thresholds/`) shows "$0.0000 to $250000.0000";
  Bonding (`/administration/company/bonding/`) shows "$10000000".
- Expected: money as "$250,000.00" or "$250,000" (stored values keep 4 places, design 5.1, but
  display should be readable).
- **Fixed 2026-12-26 (B133, B134), PR #219:** money reads as $250,000.00 on those pages and with separators in the
  grids. Exports and stored values are unchanged.

### BS-014 – Upload page accepts a file before saying uploads are closed (Medium)
- Found: 2026-12-21, v1.0.2.
- Seen: before step 0 data approval, the Upload page lets you choose a file and press Upload,
  then answers "Upload refused: data approval missing or stale". The bid page does not say
  uploads wait for the Compliance Officer.
- **Fixed 2026-12-26 (B132), PR #218:** the form is off and says that the Compliance Officer opens uploads at
  step 0, with a link, on the Upload page and on Documents.

### BS-042 – Some required inputs have no page to enter them (High)
- Found: 2026-12-26, from the code, while building the guided My Bids page (B127).
- Seen: Missing Inputs lists Host country and Host country verifier as blocking step 3, but `capture.record()`
  is called by no page. Evaluated price rule and Responsiveness criteria have no page after bid start either.
  Host country is listed on every bid, though its rule is "Required if the location is outside the US".
- Expected: a page to enter each bid input the Missing Inputs panel asks for, with its source; and a way
  to say the job is in the US. Until then My Bids counts these items and offers no button for them.
- **Fixed 2026-12-26 (B129), PR #215:** the Bid facts page takes the host country (or "In the United States",
  which drops the verifier), its verifier, the evaluated-price rule and the responsiveness criteria, each with its
  source. My Bids and Missing Inputs link to it. Merged; released with v1.0.7.

### BS-043 – The set-aside type cannot be set or corrected after bid start (High)
- Found: 2026-12-26, from the code (B127). Related: BS-008 (routing Q4), BS-028.
- Seen: G-17 holds with "set-aside type is Unknown: the Contracts Lead sets it (4D.4 A)", but only the
  bid-start wizard writes `set_aside_type`. The Contracts Lead has nothing to press.
- Expected: a page for the Contracts Lead to set it with its source and reason.
- **Fixed 2026-12-26 (B129), PR #215:** the Contracts Lead sets the set-aside type, NAICS code and
  subcontracting-plan requirement on the Bid facts page; G-17 links there. Merged; released with v1.0.7.

### BS-003 – Administration explanation text mentions inputs that are already entered (Low)
- Found: 2026-12-21, v1.0.2 test instance.
- Where: `/administration/`, the paragraph under "Missing inputs".
- Seen: it always says "Until the SAM.gov re-check window is entered, no PO or subcontract can be
  released", even after the window is set (30 days) and no longer listed as missing.
- Expected: show each explanation sentence only when its input is still missing.
- **Fixed 2026-12-26 (B127), PR #214:** Administration lists only the settings still missing, each with its own
  reason and button; the fixed paragraph is gone. Merged; released with v1.0.7.

### BS-005 – Pages have no header, navigation or way back (Medium)
- Found: 2026-12-21, v1.0.2 test instance, during the example-bid run.
- Where: "Start a bid" (`/bids/new/`), company settings pages, ROM settings and others. The only
  persistent element is the Find box; there is no link to My Bids, Administration or the previous page.
- Expected: a consistent header with home, the bid in context, Approvals inbox and sign-out
  (see BS-001 and the interface proposal below).
- **Fixed 2026-12-26 (B126), PR #214:** every signed-in page has a top bar (home, Find, the person, Sign out) and
  the quick menu with every page the person's role covers, the bid's pages grouped by step. Merged; released with v1.0.7.

### BS-013 – "Go to it" links and missing links make people hunt for pages (Medium)
- Found: 2026-12-21, v1.0.2.
- Seen: hold items for gates link to `#gates` on the same page instead of the page that clears
  them (G-4 → Pricing inputs, G-7 → Release inputs); the bid page has no link to Takeoff; the
  Documents and Upload pages name the bid by its UUID and have no link back to the bid.
- **Fixed 2026-12-26 (B126, B128), PR #214:** "Go to" opens the page that clears the hold; the bid page links
  Takeoff; Documents and Upload name the bid and link to it. G-2, G-3 and G-17 have no page that clears them, so
  they still point to the bid summary (BS-043). Merged; released with v1.0.7.

### BS-040 – No page for the award setup, so Purchasing can never start after an award (High, blocker)
- Found: 2026-12-23, v1.0.5, from the code; the bid is not awarded yet.
- Seen: recording an award opens an award setup, and G-14 holds Purchasing until it is accepted. Contract
  data, bid-to-award differences and their approval, obligations and acceptance (`award.py`) are on no page
  (the B49a notes say "no pages"). The prime contract closeout (`primecloseout.py`), which starts the
  retention clock from final payment, is used by no page either.
- Expected: an award setup page for the Authorized Official and Contracts Lead, and a prime closeout page.
- **Fixed 2026-12-23 (B124, B125):** the Award setup page, "Start Purchasing" on the packages page, and the
  Contract closeout page. Not yet released.

### BS-039 – No page to record the bid guarantee rule, so a bid that needs a bond cannot be released (High, blocker)
- Found: 2026-12-23, v1.0.5, PMI-27-002, from the release inputs page and the code.
- Seen: release check 6 needs the rule (percentage, fixed sum or capped percentage), its T1 row and its
  verified numbers. `releaseterms.record_terms()` takes them, but the release inputs page has no field for
  them (noted as a gap in the B73b block notes). Check 6 cannot pass, and an N/A does not skip it.
- Expected: the rule, its T1 row, percentage, cap and fixed sum on the release inputs page.
- **Fixed 2026-12-23 (B123):** the release inputs page takes the rule, its T1 row, the percentage, the cap and the
  fixed sum, and lists what still stops check 6. Not yet released.

### BS-035 – A bid's due date cannot be moved when an amendment extends it (High)
- Found: 2026-12-23, v1.0.4, PMI-27-002.
- Seen: Amendment 0002 moved bid opening to 2027-01-19 14:00 ET. The calendar (T3) and release inputs take
  the new date, but My Bids still shows 14 Jan 2027 and the days left to it. In the code the bid's due
  date is set only when the bid is created; the late-change window (`latechange.py`) reads the same field.
- Effects seen in the code: the SF 24 bid date (`forms/offer.py`) and mapped forms (`forms/mapper.py`) print
  the old date; quote validity (`quotevalidity.py`) ends the 60-day period on 2027-03-15 instead of
  2027-03-20, so L-13 (expires 2027-03-15) reads valid when it is 5 days short.
- Expected: record the new due date with the amendment as its source, and use it everywhere.
- **Fixed 2026-12-23, PR #209 (B122):** "Move the due date" on the bid page records the new date and time with
  a reason and an evidence file; My Bids, the late-change window, quote validity, SF 24 and mapped forms
  use it at once, and the earlier dates stay listed. The T3 deadline and the release inputs are still
  changed by hand. Not yet released.

### BS-007 – Bid page shows the UTC due time labelled with the local time zone (High)
- Found: 2026-12-21, v1.0.2. Test: `test_bs007_*` (xfail).
- Seen: entered 2027-01-14 14:00 America/New_York; the bid page shows "Jan. 14, 2027, 7 p.m.
  America/New_York". `bid.html` renders `bid.due_utc` beside `bid.due_tz` (storage is correct).
- Effect: a deadline shown 5 hours late on the page people use to plan the submission.
- **Fixed 2026-12-23, PR #209 (B122):** the bid page shows the due time in the bid's own time zone, as My Bids
  does. Not yet released.

### BS-027 – A replaced takeoff line leaves its Item ID active, so scope coverage asks for a performer (Medium)
- Found: 2026-12-22, v1.0.3, PMI-27-002.
- Seen: LABV-0004 to -0006, NTNK-0002, PLMB-0005 and PLMB-0006 are duplicate takeoff lines marked
  superseded, but G-12 still lists them. `core.items.supersede()` is called by nothing, so the item
  stays Active and holds step 6.
- Expected: superseding an item's only line supersedes the item (6.2), or G-12 leaves it out.
- **Fixed 2026-12-22, PR #207 (B121):** marking a takeoff line superseded also supersedes its item, unless
  the item has an estimate line; the update does the same for lines replaced earlier. Not yet released.

### BS-025 – A bid over the top tier cannot get price approval when two people hold the roles (High, blocker)
- Found: 2026-12-22, v1.0.3, PMI-27-002, from the code; step 7 is not reached yet.
- Seen: `steps.approve_price()` needs one person to be Pricing Approver and also hold the tier's
  approver on the bid. Here the price is $1,220,832.46, the tier above $1,000,000 is the Authorized
  Official (test.officer), and the Pricing Approver is test.reviewer. The bid team is set only at bid
  start; no page changes it. The start wizard gives no warning that I know of (Not verified).
- Expected: either both people approve in turn, or the team can be changed after start with a logged
  reason. TODO(design): 5.4, 4D.2 and 7.3b do not say which.
- **Fixed 2026-12-22, PR #206 (B120), by owner decision:** both approve in turn. The Pricing Approver
  approves first; a holder of the tier's designation then approves the same price in their own Approvals
  inbox. One person who holds both still approves once. Not yet released.

### BS-024 – No page to record the limitations-on-subcontracting share, so step 6 is blocked (High, blocker)
- Found: 2026-12-22, v1.0.3, PMI-27-002.
- Seen: compliance row R-006 cites 52.219-14, so gate G-18 asks to "record the LOS category and cap
  (7.4f)". `los.record_los()`, `verify_cap()` and `record_status()` are called by no page, and "Go to
  it" only scrolls to the gate table. G-18 holds step 6 and READY, so any bid with this clause stops
  at step 6.
- Expected: a page for the bid team to record the category and clause row, check the cap, and record
  each performer's similarly situated status with its evidence (7.4f, G-18).
- **Fixed 2026-12-22, PR #205 (B119):** the bid page links "Limit on subcontracting", a page that records
  the kind of contract and clause row, the cap check, and each subcontractor's status with evidence.
  Not yet released.

### BS-001 – No sign-out link on most pages (Medium)
- Found: 2026-12-21, v1.0.2 test instance, by the system owner.
- Where: Administration and every other page outside the sign-in screens (for example
  `/administration/`, `/administration/accounts/`, company settings pages).
- Seen: the only Sign out button is in `app/core/templates/allauth/layouts/base.html`, so it shows only
  on the sign-in, password and MFA pages. To sign out, a person must type `/accounts/logout/`.
- Expected: a visible Sign out control (POST to `account_logout`) on every signed-in page.
- Note: the app pages have no shared layout template, so the fix likely needs one shared header
  include or base template for signed-in pages.
- **Fixed 2026-12-21, PR #203 (B118):** a Sign out button stays at the top of every signed-in page,
  Administration and error pages included. Not yet released.

### BS-006 – Steps 0–9 can never be started, so no bid can leave HOLD (High, blocker)
- Found: 2026-12-21, v1.0.2, example-bid live run (PMI-27-002). Test: `test_bs006_*` (xfail).
- Seen: `steps.try_accept()` needs a step In progress, but `steps.start_step()` is only called
  for step 10 (`phases.py`). No page or button starts steps 0–9; the bid page's step "Go to it"
  links are `#step-N` anchors; the Approvals inbox lists only in-progress steps. After the
  Compliance Officer approved data handling, step 0 still read "Not started" with nothing to press.
- Effect: no step can be accepted, so release (step 9) and award are unreachable from the UI.
- Expected: each step row offers "Start this step" to the bid team (and accept/approve to the
  accountable person), or a step starts automatically when its start conditions hold.
- **Fixed 2026-12-21, PR #202 (B117):** every step row on the bid page has "Start this step" for the
  bid team, disabled with the reason until the step's start conditions hold; a started step links
  to the Approvals inbox, where the accountable person accepts it. Not yet released.
