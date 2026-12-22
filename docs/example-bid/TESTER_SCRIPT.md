# Tester script – example federal bid XX9999-27-B-0001 (FICTITIOUS)

A step-by-step functional and interface test of BidSuite, from solicitation to award, that is
also a worked example of a federal sealed bid. Everything in the solicitation is invented
(see `README.md`). Record every difference from the expected result in `/bsbugs.md`.

**Accounts** (Test instance, PMI business unit; local accounts, 2FA off in Test mode):

| Account | Does |
|---|---|
| `test.estimator` | Bid Manager, Bid Coordinator group: starts the bid, documents, takeoff, quotes, estimate, package |
| `test.officer` | Compliance Officer, Contracts Lead, Ethics Reviewer, Authorized Official: data approval, bid type, contract checks, release |
| `test.reviewer` | Second Reviewer, Pricing Approver, Quality Reviewer: second review and price approval |
| an Administrator | company settings only |

**Before you start:** PMI company settings complete (business unit, approval tiers approved,
labor card, markup bases, bonding, licences, registration, size status, CMMC, timing, ROM),
PMI role defaults named. Unzip the package; keep the PDFs to hand.

Each test has an ID (EX-nn), who does it, the steps and the expected result. "Known issue"
names a bsbugs item that currently makes the expected result fail; record the result anyway.

---

## Part A – Start the bid (test.estimator)

**EX-01 Start a construction bid.** My Bids → Start a new bid → A construction bid.
- Basics: bid number `PMI-27-0xx`, project reference `XX9999-27-B-0001`, name, location
  "Building 214, FTRA Test Center…", owner "Federal Test Research Agency (FTRA)", unit PMI,
  Prime, phase **SealedBid**, price required: use the rule, due **2027-01-14 14:00**,
  time zone `America/New_York`.
- Routing: DirectFederal; not DoD; no DFARS; Q1–Q3 as in Section L/C; **Q4 exactly
  `Lump sum / FFP`**; evaluated price "Sum of CLINs 0001–0006 (Section B)"; NAICS `238220`;
  set-aside **Total small business**; subcontracting plan **No**.
- Information in the files: **Proprietary quotes**.
- Team: Second Reviewer and Pricing Approver = TEST Reviewer; Authorized Official = TEST Officer;
  members: estimator, reviewer, officer.
- **Expected:** bid page opens; status On hold; bid type "Federal proposed"; Contracts Lead TEST
  Officer; due shown as **Jan. 14, 2027, 2 p.m. America/New_York**.
  Known issue: BS-007 (shows 7 p.m.). If Q4 is typed in any other words, G-4 can never clear (BS-008).

**EX-02 Pricing inputs (G-4).** Bid page → Pricing inputs. Escalation bearer **Company**,
source "Section B: FFP, no EPA clause"; basis "No EPA clause; contractor carries escalation";
tax treatment **Taxable**.
- **Expected:** "What is holding pricing" disappears; G-4 Passed on the bid page.

**EX-03 Release inputs (G-7).** Bid security **Yes**, bid bond (SF 24), 20 % with source
"SF 1442 block 13c"; validity **60** days (block 13d); delivery Email, `bids@ftra.example`,
2027-01-14 14:00 America/New_York; CMMC level **None** (civilian agency, no DFARS); reps and certs
left Unknown until the day before release.
- **Expected:** Bid security, Bid validity, Delivery and CMMC sections show Complete.
  Known issue: BS-018 (Form editions shows Complete with nothing recorded).

## Part B – Data handling, bid type, regulations (test.officer)

**EX-04 Uploads closed before data approval.** As test.estimator, try to upload the
solicitation. **Expected:** refused with a link to Data handling (Known issue BS-014: the page
accepts the file first).

**EX-05 Data approval (step 0).** As test.officer: Data handling → tick C1–C5 → Save the ticks
→ Approve the data handling. **Expected:** File uploads: Open; AI tasks closed (no connector).

**EX-06 Confirm the bid type.** Confirm bid type → Federal. **Expected:** "Federal confirmed by
test.officer".

**EX-07 Regulation baseline and size standard (G-6, G-17).** Regulation baseline: Codified FAR
and DFARS, "Clauses incorporated by reference without dates", source Section L. Regulatory
checks → 13 CFR 121.201 → Verify: eCFR section 121.201, applies Yes, value **$19.0 million**,
why "eCFR table, NAICS 238220" (check the current eCFR table yourself on the day).
- **Expected:** check Verified; G-6 and G-17 clear.

**EX-08 Start and accept step 0.** As test.estimator: bid page → Steps → step 0 → Start this
step. As the Compliance Officer: Approvals inbox → choose an evidence file → approve.
**Expected:** step 0 reads In progress, then Done; step 1's button is enabled. Before that,
step 1's button is disabled with "Starts once step 0 is accepted." (BS-006, fixed by B117; on
v1.0.2 and earlier no step can be started.) Start and accept each later step the same way when
its part of this script is finished; the row names who accepts it.

## Part C – Documents and the solicitation (test.estimator)

**EX-09 Upload the base documents.** Upload `01_Solicitation…`, `02_Drawings_Rev0`,
`03_Specifications`, each "contains no classified material".
- **Expected:** each "Stored … as revision 1" with a SHA-256; listed on Documents.

**EX-10 Document register (T2).** Add D-001 (solicitation, precedence 1), D-002 (drawings,
precedence 3), D-003 (specifications, precedence 2), issue and received dates 2026-12-01,
received from FTRA, marking None.
- **Expected:** three rows; "Every file registered with revision".

**EX-11 Bid calendar (T3).** Add C-01 Site Visit 2026-12-09 10:00 (Done), C-02 Questions Due
2026-12-15 16:00 (Done), C-03 Surety Request 2027-01-07, C-04 Quote Cutoff 2027-01-09 17:00,
C-05 Price Approval 2027-01-12, C-06 Addenda Check 2027-01-13, C-07 Sign-off 2027-01-13,
C-08 Delivery 2027-01-14 14:00; all America/New_York.
- **Expected:** 8 rows; the calendar ends at the deadline with its time zone.

**EX-12 Compliance matrix (T1).** One row per obligation in Section L, B, C and the clause list:
SF 1442 signed; price every CLIN; bid guarantee 20 %; acknowledge amendments; 60-day acceptance;
set-aside and limitations on subcontracting; Davis-Bacon; bonds after award; FL licences;
occupied-building phasing; power wiring in scope; TAB and ASHRAE 110; N2 oxygen cleaning;
submittals; SAM.gov; delivery by email (**Not verified** → RFI-05). Applicable rows need a
reviewer and date.
- **Expected:** 16 rows; every row Applicable, Inapplicable with reason, or Not verified.

**EX-13 RFI log (T8).** RFI-03 (power wiring), RFI-04 (FH-7 not on M-101), RFI-05 (email
delivery). **Expected:** three rows, status Submitted.

**EX-14 Amendment 0001.** Upload `04_Amendment_0001.pdf` and
`04a_Drawings_Amendment_0001_M-101_M-401_Rev1.pdf`.
- **Expected:** "New files to register" proposes both as addenda. Register as D-004 and D-005
  (D-005 changed by D-004). Answer RFI-03 and RFI-04 from D-004.
  Steps 2–6 reopen once accepted steps exist (Q5).

## Part D – Takeoff (test.estimator)

**EX-15 Intake.** Takeoff → Takeoff intake → Imperial → Save answers (role Prime and project
basics come from the bid) → Use defaults for the rest → scope included/excluded, tolerance 2 % →
quote packages DUCT, HVEQ, LABV, PLMB, ACWS, LGAS, INSL, CTRL, TAB, ELEC, NTNK (leave cost code
blank) → waste LF 5 %, EA 0 % → Complete intake. **Expected:** Intake complete.

**EX-16 Sheet register.** Add `02_Drawings_Rev0` (6 sheets) and the Rev 1 file (2 sheets);
number and title them G-001, M-001, M-101, M-401, P-101, P-501, M-101 Rev 1, M-401 Rev 1.

**EX-17 Takeoff lines.** Enter by hand (method, formula, unit, confidence High) from the sheet
notes. **Expected quantities (raw, before waste):**

| Package | Item | Qty | Formula |
|---|---|---|---|
| DUCT | Supply duct 24x16 | 110 LF | `110'` |
| DUCT | Supply branches 12x10 | 90 LF | `6 x 15'` |
| DUCT | Hood exhaust risers 10 in SS | 84 LF | `6 x 14'` |
| DUCT | Roof exhaust main 14 in SS | 120 LF | `120'` |
| HVEQ | AHU-1 / EF-1 and EF-2 | 1 EA / 2 EA | schedule M-401 |
| LABV | SV, GEX, HEX valves | 6 + 6 + 6 EA | counted |
| PLMB | CW 1 in, HW 3/4 in | 120 + 120 LF | `120'` |
| PLMB | Lab sinks, ESEW units | 6 EA, 3 EA | counted |
| ACWS | 4 in main, 2 in branches | 120 LF, 108 LF | `120'`, `6 x 18'` |
| LGAS | N2, CA, VAC each | 192 LF | `120' + 6 x 12'` |
| LGAS | Outlets | 18 EA | `6 x 3` |
| INSL, CTRL, TAB, ELEC | Subcontract scope | 1 LS each | calculated |
| NTNK | Option 1 tank | 1 EA | counted |
| CTRL | Option 2 graphics (CLIN 0006) | 1 LS | from Section B |
| DUCT | Unit price hood connection (CLIN 0004) | 2 EA | from Section B |

- **Expected:** Item IDs like DUCT-0001…; quantities as above; waste applied (LF × 1.05).
  Formula accepts only `+` and `x`.

**EX-18 Revised sheets.** On the Sheet Register, mark M-101 Rev 1 as replacing M-101 and
M-401 Rev 1 as replacing M-401. **Expected:** lines move to the new sheets with the same Item
IDs and are flagged for re-measure. Then add HEX-7 (1 EA), FH-7 exhaust duct (`30'`) and EF-3
(1 EA) from Rev 1.

**EX-19 READY FOR QUOTING.** **Expected after completing** the easy-to-miss checklist, marking
G-001/M-001 "Not used" with a reason and reading the M-401 schedules: READY FOR QUOTING.

## Part E – Quotes and leveling (test.estimator)

**EX-20 Upload quotes** Q-INS-1, Q-INS-2, Q-BAS-1, Q-BAS-2, Q-TAB-1, Q-ELE-1, Q-AHU-1,
Q-LAB-1, Q-NT-1 with category **Proprietary quotes**. **Expected:** stored; not proposed as
addenda (Known issue BS-015: quotes that mention an amendment or a sheet are proposed).

**EX-21 Leveling (T7).** One row per quote and Item ID. **Expected selections:** INSL → Q-INS-1
$68,400 (Q-INS-2 $61,900 excludes roof exhaust insulation: gap noted); CTRL → Q-BAS-2 $156,300
(Q-BAS-1 misses EF-3); TAB $14,800; ELEC $38,900; AHU-1 $186,500; EF-1/2 $38,600; valves
3 × $32,400 (HEX-7 not quoted: gap); NT-1 $24,700. Competitor-name QA passes.

**EX-22 Late quote.** After the quote cutoff, upload Q-AHU-1R (EF-3 $19,800) and level it
against HVEQ-0003. **Expected:** accepted as a late quote; it does not replace an approved plug
automatically (Q54).

## Part F – Estimate, markups, bid form (test.estimator)

**EX-23 Estimate (T5).** One line per Item ID; labor from production rates on the PMI card
(Sheet Metal, Welder, Pipefitter, Plumber), materials as listed in `BID_DECISIONS.md`, subs from
T7. **Expected:** with all parts recorded, T5 direct cost **$894,015.60** (v1.0.2 run; quantities
include waste). Known issue BS-010 (unused parts must be "Known zero").

**EX-24 Markups (T6).** GC fixed $85,000; overhead 12 %, insurance 1.5 %, bond 1.2 %, fee 10 %,
all markup on cost. **Expected:** % rows computed from T5 + T6 cost. Known issue BS-009 (base
typed by hand; T10 rollup Unknown for CLIN 0001 and 0004).

**EX-25 Bid-form reconciliation (T10).** Lines 0001–0006 from Section B; 0004 unit price over
owner quantity 2 EA; 0005 and 0006 Option; all in evaluated total. **Expected:** selling price
= bid lines = evaluated total (AT-S6), differences only in the four allowed categories.

## Part G – Wage determination and Amendment 0002 (test.estimator, test.officer)

**EX-26 Wage decision.** Wage decisions → FL-TEST-0099 Mod 0, Federal, Brevard County,
Building, all work, published 2026-11-20, source D-001; add the six classification rates;
record the check. As test.officer: record the determination that it governs.
- **Expected:** G-5 passes; any T5 rate below the decision is flagged (PD-10): PMI's Pipefitter
  fringe $12.50 is below the decision's $14.20.

**EX-27 Amendment 0002.** Upload `05_Amendment_0002.pdf`, register D-006, then Receive a
modification: number 1, published 2027-01-05, source D-006; enter Pipefitter base $38.75.
- **Expected:** steps 3 and 6 (plus 2) reopen, the price approval is cleared, and every line
  on the decision is flagged to re-price; the Pipefitter line is below the floor and must be
  fixed or explained before step 6. Known issue BS-011 (no lines flagged unless linked).
- The bid date moves to **2027-01-19 14:00 ET**: update the calendar and release inputs.

## Part H – Review, package, release (test.reviewer, test.officer)

Needs a release with B117 (BS-006), and steps 0–6 accepted first (EX-08).

**EX-28 Second review and price approval (test.reviewer).** **Expected:** the reviewer is not
the preparer; variances explained; price approved at the tier for the total (over $1M → the
Authorized Official approves the bid).

**EX-29 Package index and forms (test.estimator).** SF 1442 blocks 14–20, Section B, SF 24, SF
30 acknowledgments for 0001 and 0002. **Expected:** signature fields left blank; every
required item present; T12 run.

**EX-30 Release (test.officer).** Reps and certs checked the day before; all 21 release checks
pass or N/A with reasons. **Expected:** SUBMITTED only with receipt evidence.

## Part I – Award and closeout (test.estimator, test.officer)

**EX-31 Award.** Record AWARDED with `Notice_of_Award_XX9999-27-C-0007.pdf` (regenerate it
with the submitted amount: `build_package.py --award-amount`). **Expected:** award setup record;
bid-to-award comparison shows options 0005 and 0006 not exercised at award; bonds SF 25/25A due
in 10 days; Purchasing cannot start until award setup is accepted (G-14).

**EX-32 Closeout (step 10).** Record the result with the bid abstract. **Expected:** result
recorded on a document; lessons logged; retention clock from final payment.

## Interface checks on every page

Record in bsbugs when a page: has no way back or to sign out; shows a code instead of a plain
label; shows a UTC time as local; shows money without separators; makes you leave the page to
find a related record; or loses a saved value when you edit.
