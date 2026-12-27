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

### BS-048 – Adding a connector with a name used before ends in an error page (Low)
- Found: 2026-12-27, from the code (not tried on the page).
- Seen: a connector name is unique and a removed connector keeps its row, but `registry.add()` does not check
  the name first, so the database refuses the save and the page has no message for it.
- Expected: "That name is already used, also by a removed connector: choose another."

### BS-046 – One slow AI answer holds up every other user (Medium, design question)
- Found: 2026-12-27, from the code, while fixing BS-045.
- Seen: gunicorn runs its default single worker, one request at a time, and a page waits for its AI answer
  (up to 300 seconds with the one schema retry). Nobody else's page loads meanwhile.
- Not a simple setting: pypdfium2 is used in page code and is not thread-safe, and with no CACHES
  setting each process keeps its own cache (the used sign-in codes and rate limits are in it).
- Expected: TODO(design): 4.4 does not say how many requests run at once. Either the page returns at once
  and shows the answer when it is ready, or a shared cache comes first and then more processes.

### BS-028 – Checking the size standard on the bid does not clear G-17 (Medium)
- Found: 2026-12-22, v1.0.3, PMI-27-002.
- Seen: 13 CFR 121.201 was verified on the bid ($19.0 million, applies Yes, checked 2026-12-22 on the
  bid page), but G-17 still says the size standard is Not verified. The gate reads the company size
  status, which an Administrator keeps; nothing on the bid says so.
- Expected: G-17 uses the bid's own check, or its text links to the company size status page.
- 2026-12-26 (B129, PR #215): the Bid facts page now lists what G-17 still needs and says that size status is a
  company record, with a link for Administrators. Still open (design question): whether G-17 should accept the bid's own check.

### BS-029 – Step 5 can be started before the bid decision (Low, design question)
- Found: 2026-12-22, v1.0.3, PMI-27-002.
- Seen: once a scope assignment names a performer, step 5 offers "Start this step" while step 1 is
  Not started. The engine follows the 7.3b seed (`output:scope_map` only).
- Expected: TODO(design): 7.3b says step 4 produces the scope map and step 4 waits for the bid
  decision, so step 5 probably should too.

### BS-037 – SF 24 and SF 1442 leave blank what the bid already holds (Medium)
- Found: 2026-12-23, v1.0.5, PMI-27-002.
- Seen: SF 24 leaves the bond percent, the penal sum limit and the invitation number blank, though the
  release inputs hold 20 % with "not to exceed $3 million" and the solicitation is registered. SF 1442
  leaves item 14 (offeror name and address) blank, though SF 24 fills the same legal name, and item 17
  (amounts) blank, though the price is approved. Each blank is listed as "7.10 names no bid field for it".
- Expected: TODO(design): 7.10 should name the bid field for each of these; until then they are typed by hand.

### BS-038 – No output for the priced bid schedule (Section B) (Medium)
- Found: 2026-12-23, v1.0.5, PMI-27-002.
- Seen: neither the Outputs page nor the Forms page makes the priced bid schedule that a sealed bid must
  include, though the bid form (T10) holds every line and price. It was made outside BidSuite. The Form
  mapper may be able to fill a customer's own schedule (not tested).
- Expected: TODO(design): 7.9 names no such output; add one made from T10, with each amount rounded to the cent.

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
1. The items still open above are design questions for the owner (BS-028, BS-029, BS-037, BS-038).
   Merge B135 to B140 once their checks pass; then a new release.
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

### BS-047 – Every AI task's schema breaks OpenAI's strict output rules (High, blocker for OpenAI)
- Found: 2026-12-27, from the code, while fixing BS-044. Not verified against the real service.
- Seen: in "schema" output mode the clients sent `strict: true` with pydantic's plain schema. OpenAI's rules
  need `additionalProperties: false` on every object and every field listed as required; all 42 task schemas
  missed both. Test connection sends no schema, so it could succeed while every task failed.
- **Fixed 2026-12-27, PR #NNN (B142):** the clients turn the schema into the strict form before sending it; the
  gateway still checks answers against the task's own schema. Not yet released.

### BS-044 – No AI call could finish on an installed instance (High, blocker)
- Found: 2026-12-27, test instance (release Not verified), `/administration/ai-connectors/`, OpenAI connector.
- Seen: "Replace key and test" hung, then showed a bare "Internal Server Error". The new key was not saved
  and Last test still read "Not tested".
- Cause (reproduced with gunicorn, the worker and PostgreSQL): `AuditMiddleware` runs each page in one
  transaction, and the relay wrote the worker's queue row inside it. The worker sees only committed rows,
  so it never got the call. This hit every AI task on every page, not only the connector test.
- **Fixed 2026-12-27, PR #225 (B141):** the relay queues the call on its own connection; the connectors page commits a
  new key before testing it, and keeps it when the test fails. Not yet released.

### BS-045 – The web server stopped any page after 30 seconds, but an AI answer may take longer (High)
- Found: 2026-12-27, while looking into BS-044.
- Seen: the Dockerfile set no gunicorn `--timeout`, so its default of 30 seconds applied. One AI attempt may
  take 150 seconds and 10.4 allows two.
- **Fixed 2026-12-27, PR #225 (B141):** the limit is 330 seconds. One request at a time remains: BS-046. Not yet released.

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
