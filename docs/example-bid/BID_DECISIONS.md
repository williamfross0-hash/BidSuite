# Working the example bid: decisions, assumptions, facts, fabrications and step log

This records how the FICTITIOUS example bid (solicitation XX9999-27-B-0001) was built and worked in
BidSuite: what is real, what was invented and why, what was assumed, and every step taken. It is
kept current as the live run proceeds. Findings about BidSuite itself go in `/bsbugs.md`.

## 1. What is fact and where it came from

| Fact | Source |
|---|---|
| Precision Mechanical Inc. (PMI) is a mechanical, plumbing, process-piping and HVAC contractor, HQ 3975 E Railroad Ave, Cocoa, FL 32926, with offices in Lakewood, CO and Black Hawk, SD (PMI West) | www.precgroup.com (home and /pmi/ pages, read 2026-12-21) |
| PMI is state-licensed as a mechanical and plumbing contractor in Florida and Colorado; PMI West supports federal facilities in South Dakota | www.precgroup.com /pmi/ |
| PMI offers design/build, GMP, FFP and T&M contracts and existing high-value bond lines | www.precgroup.com /pmi/ |
| The Precision facilities are ISO 9001 / AS9100 registered | www.precgroup.com home page |
| BidSuite's step order, designations, gates and reopen rules | BidSuite design SDD v10.1 sections 4A, 7.3, 7.12 and Appendix D3, in this repository |
| A federal sealed bid uses an IFB under FAR Part 14, an SF 1442, SF 30 amendments, a bid guarantee, Davis-Bacon wage determinations, and evaluates options by adding them to the base | General federal contracting practice; clause numbers in the solicitation are marked Not verified and their text is not reproduced |

## 2. What was invented (fabrications) and why

Everything about the solicitation is invented so the test never touches a real procurement or a real
agency. Each invented item was chosen to exercise a specific BidSuite function.

| Invented item | Value | Why this value |
|---|---|---|
| Agency and office | Federal Test Research Agency (FTRA), 100 Test Center Road, Example City, FL 32900 | Clearly fictitious; Florida so PMI's FL licences apply at bid/no-bid |
| Solicitation number | XX9999-27-B-0001 | Federal format (office code, FY, B for sealed bid) with an office code no agency uses |
| Contract method | IFB, sealed bid, FFP, total small business set-aside, NAICS 238220 | Exercises the Federal bid type, set-aside and size gate (G-17), limitations on subcontracting (G-18) |
| Magnitude | $1M–$5M | Puts the bid in the top approval tier ($1M+ Authorized Official) set for PMI |
| Building and scope | Building 214, six labs, AHU-1, fume hood exhaust, lab waste, lab gases | Matches PMI's real services (HVAC, process piping, plumbing, specialty lab work) |
| Bid schedule | 3 lump-sum CLINs, 1 unit-price CLIN (2 EA est.), 2 options | Tests bid-form reconciliation: evaluated total, options, owner vs internal quantity |
| Dates | Issued 2026-12-01; opening 2027-01-14, extended to 2027-01-19 by Amendment 0002 | Opening stays in the future during the test so release is possible; extension tests the calendar |
| Drawings | Six sheets at 3/32 in = 1 ft with a graphic scale and stated lengths | Lets a tester do a real takeoff and check it against known answers |
| Amendment 0001 | Adds FH-7, HEX-7, EF-3 and revised sheets | Tests the addendum reopen (steps 2–6) and the revised-drawing reopen |
| Amendment 0002 | Wage modification raises Pipefitter base rate to $38.75 | PMI's test labor card pays $38.00, so the wage-rate floor (PD-10) must flag it; also tests the wage reopen (steps 3 and 6, plus 2) |
| Wage determination FL-TEST-0099 | Six classifications, invented rates | Rates chosen so PMI's card is above the floor before Modification 1 and below it after |
| Ten quotes | Insulation (2), controls (2), TAB, electrical, HVAC equipment (original and revised), airflow valves, neutralization tank | Two-quote leveling, an exclusion gap (Q-INS-2 excludes roof exhaust insulation), a late revised quote (Q-AHU-1R), an option price, a supplier that misses HEX-7 |
| Other bidders and award | Bidder B $2,287,400; Bidder C nonresponsive; award to PMI of CLINs 0001–0004, options not exercised | Tests the bid-to-award comparison (options differ from the bid) and closeout |
| Company settings for PMI | UEI, CAGE, licence numbers, bonding, insurance, rates, markups, CMMC status | Recorded earlier in the test-rig setup PDF ("PMI BidSuite Test Data"); all marked fictitious in BidSuite |

## 3. Assumptions

| Assumption | Basis | Effect if wrong |
|---|---|---|
| PMI bids as prime (mechanical-only project) | The scope is all Divisions 22/23 plus power wiring | Prime vs sub routing would change step 1 and the forms |
| The size standard is left Not verified | No verified SBA table value was checked | G-17 should show the size check as needing verification |
| Bid date stays after the live run so release is allowed | BidSuite should refuse release after the deadline | If BidSuite allows late release, that is logged as a finding |
| Award amount on the notice is the total BidSuite produces for CLINs 0001–0004 | The real total depends on BidSuite's markup method | The award PDF is regenerated with the submitted number |
| Test accounts: test.estimator prepares, test.reviewer checks, test.officer approves | Fewest people that satisfy "checker is not the preparer" and the second-person approvals | Recorded in the accounts table in the setup notes |
| Q4 answered exactly "Lump sum / FFP" | BidSuite only recognises registered payment types (BS-008); the contract is FFP | Any other wording leaves G-4 failed |
| Materials are taxable | FL sales tax applies to contractor-purchased materials on federal construction; no exemption certificate | Tax added to the selected supplier quotes on 2026-12-23 (step log 29) |
| CMMC level None | Civilian agency, no DFARS clauses | Release check 9 would change |
| Size standard $19.0M for NAICS 238220 | **Fact**, read on eCFR 13 CFR 121.201 on 2026-12-21 | – |
| Welder rate mapped to the Pipefitter wage classification | The fictitious WD has no welder class; welders on HVAC/SS duct normally take the trade's rate | Floor check compares against the wrong rate |
| HEX-7 priced at Q-LAB-1's $5,400 unit rate, confidence Low | Supplier excluded HEX-7; same valve type | Risk until a revised quote arrives |
| GC fixed $85,000; bond 1.2 % | Invented for the test (supervision, temporary facilities, crane, cleanup; test surety rate) | Changes the total |
| Markup base typed as $979,015.60 (T5 894,015.60 + GC 85,000) | BidSuite does not compute % of Cost bases (BS-009) | Markups Unknown if left blank |
| Production rates and material unit costs | Invented, typical mechanical-contractor magnitudes (table below) | Changes the total; not market data |

## 4. Step log

| # | When (ET) | Who | What was done | Why |
|---|---|---|---|---|
| 1 | 2026-12-21 13:40 | bsadmin | Entered PMI company settings from precgroup.com and invented test values | Company setup is required before bids can start |
| 2 | 2026-12-21 18:00–18:10 | bsadmin | Created test.estimator, test.reviewer, test.officer; granted designations; set PMI role defaults | Every step needs a named person with the right designation |
| 3 | 2026-12-21 19:00 | Claude | Built the solicitation package from `tools/data.py` | One source of facts for the package, tester script and automated tests |
| 4 | 2026-12-21 19:05 | test.officer | Approved PMI approval tiers, three ROM bands and three sub OH&P rates | Protected settings take effect only after a second person approves; without tiers every bid reads "materiality Unknown" |
| 5 | 2026-12-21 19:13 | test.estimator | Started PMI-27-001; G-4 could never clear because Q4 was free text | Found BS-008; bid left open as evidence |
| 6 | 2026-12-21 19:17 | test.estimator | Started PMI-27-002 with Q4 "Lump sum / FFP"; pricing inputs (escalation Company, taxable); release inputs | Clears G-4 and most of G-7 |
| 7 | 2026-12-21 19:20 | test.officer | Approved data handling (C1–C5), confirmed bid type Federal, recorded regulation baseline, verified size standard $19.0M on eCFR | Uploads need data approval; G-6/G-17 need a verified check |
| 8 | 2026-12-21 19:21 | Claude | Found steps 0–9 cannot be started from the UI | BS-006; user chose to keep testing the registers |
| 9 | 2026-12-21 19:24–19:30 | test.estimator | Uploaded solicitation, drawings, specs; T2 D-001–D-003; calendar C-01–C-08; compliance matrix R-001–R-016; RFI-03–05 | Step 1 and step 2 inputs |
| 10 | 2026-12-21 19:28 | test.estimator | Uploaded Amendment 0001 and Rev 1 sheets; both proposed as addenda; registered D-004/D-005; answered RFI-03/04 | Tests addendum detection |
| 11 | 2026-12-21 19:30–19:33 | test.estimator | Takeoff intake (defaults), 11 packages, waste factors; 8 sheets registered; 24 takeoff lines; 6 accidental duplicates marked superseded; Rev 1 sheets replaced M-101/M-401 (lines moved, flagged); FH-7/HEX-7/EF-3 added | Step 4 |
| 12 | 2026-12-21 19:33–19:36 | test.estimator | Uploaded 9 quotes; leveling L-01–L-12 | Step 5 |
| 13 | 2026-12-21 19:36–19:40 | test.estimator | Estimate lines for every Item ID; unused parts set to Known zero; Option 2 and unit-price lines added as takeoff lines (no -EST creation); late quote Q-AHU-1R leveled (L-13) for EF-3; T6 markups; T10 lines 0001–0006 | Step 6; T5 direct cost $894,015.60 |
| 14 | 2026-12-21 19:40–19:43 | test.estimator | Wage decision FL-TEST-0099 Mod 0 with 6 rates, checked; Amendment 0002 uploaded (D-006); Mod 1 received: steps 2, 3, 6 reopened, price approval cleared, no lines flagged | Tests wage reopen; found BS-011 |
| 15 | 2026-12-21 19:44 | Claude | Stopped the live run: review, release and award need steps that cannot be started (BS-006) | Remaining parts are scripted in TESTER_SCRIPT.md Part H–I |
| 16 | 2026-12-22 18:01 | test.estimator | Signed in on v1.0.3; the Sign out bar and "Start this step" are on the bid page; started step 0 (In progress) | Confirms BS-006 is fixed live |
| 17 | 2026-12-22 18:01–18:04 | test.estimator | Corrected T6 rates M-02 to M-05 from 12, 1.5, 1.2, 10 to 0.12, 0.015, 0.012, 0.10; selling price now $1,220,832.46 (was $25,160,700.92) | The first run typed whole percents; T6 takes fractions (BS-026) |
| 18 | 2026-12-22 18:01–18:04 | test.estimator | Scope assignments for the 29 priced items: 5 Subcontract, 24 Self-perform (7 with supplier-quoted equipment, explained); the 6 replaced duplicates left unassigned | G-12 scope coverage; the duplicates cannot be closed (BS-027) |
| 19 | 2026-12-22 18:04 | Claude | Stopped before the account switches: step 6 cannot be accepted (BS-024) and the price cannot be approved with this bid team (BS-025) | EX-28 to EX-32 wait for fixes |
| 20 | 2026-12-23 07:42 | test.estimator | Server on v1.0.4: G-12 cleared, so the six replaced items no longer hold the bid | Confirms BS-027 is fixed live |
| 21 | 2026-12-23 | test.estimator | Limit on subcontracting: special trade contractors, cap 75 % (FAR 52.219-14, Oct 2022, read at acquisition.gov); four subcontractors "No" because their quotes claim no small-business status; tax Not applicable on those four quotes; option quote L-14 $14,700 added. Share 38.88 % | Clears G-18 (BS-024); counting them all is the cautious reading |
| 22 | 2026-12-23 | test.estimator | Wage decision Mod 1: six rates entered (Pipefitter 38.75 + 14.20 from Amendment 0002, Welder at the Pipefitter rate, the rest unchanged from J-1), checked; 24 labor lines linked to it | BidSuite then prices labor at the decision's rates (7.4d rule 1); T5 is now $896,541.27 |
| 23 | 2026-12-23 | test.estimator | T6 base set to 981,541.2695; T10 indirects and markup spread by cost, rounding 0.01; every difference 0; total $1,223,981.96 | The base and allocations are typed by hand (BS-009) |
| 24 | 2026-12-23 | test.estimator | Bid date moved to 2027-01-19 14:00 ET (T3, release inputs); R-016 set Applicable because Section L tells bidders to email bids; RFI-05 stays open | Amendment 0002; Section L |
| 25 | 2026-12-23 07:48 | test.officer | Accepted step 0 in the Approvals inbox (evidence: the solicitation); started step 1 | First step accepted on this bid |
| 26 | 2026-12-23 07:49 | test.officer | Publication timing check, FAR 22.404-6(b)(1)(i): Mod 1 published 2027-01-05, 14 days before opening on 2027-01-19; determined that Mod 1 governs (evidence: Amendment 0002) | Clears G-5; read at acquisition.gov |
| 27 | 2026-12-23 | test.estimator | Accepted step 1 with the decision Bid (evidence: the solicitation); started steps 2 to 6 | Steps 2 to 6 can run side by side once the decision is Bid |
| 28 | 2026-12-23 | test.estimator | Accepted step 2 (all 16 T1 rows Applicable; RFI-05 still unanswered) and step 4 (evidence: the solicitation, the Rev 0 drawings); steps 5 and 6 held back | Selected supplier quotes totalling $366,800 have Unknown sales tax, so the price may be short; owner decision needed |
| 29 | 2026-12-23 | test.estimator | Added FL sales tax of $23,158 to the seven selected supplier quotes (T7 Tax) and carried the leveled amounts into T5: 6 % state tax plus 1 % Brevard surtax on the first $5,000 per unit; T6 base 1,004,699.2695; T10 re-spread, all differences 0; price now $1,252,859.99 | Owner decision 2026-12-23. Rates from floridarevenue.com (DR-15DSS for 2027). Whether the $5,000 cap counts per unit or per order is Not verified; per unit is the higher figure |
| 30 | 2026-12-23 | test.estimator | Accepted step 5 (evidence: Q-AHU-1R); step 6 refused because step 3 is not accepted yet | Step 6 waits for step 3 (Contracts Lead) |
| 31 | 2026-12-23 | test.officer | Accepted step 3 as Contracts Lead (evidence: the solicitation) after reading the three verified regulatory checks: each names a source that was read | Step 6 waits for step 3; step 6 left to test.estimator because the officer gives the second price approval |
| 32 | 2026-12-23 | test.estimator | Accepted step 6 at $1,252,859.99 (evidence: the solicitation) and started step 7 | The bid-form reconciliation test (AT-S6) runs on this step; all differences 0 |
| 33 | 2026-12-23 | test.reviewer | Second review not recorded: no estimate line for removing existing ductwork and piping (drawing general note 6) or for lab gas valve tags and pipe labels (Amendment 0002 item 2); Q-TAB-1 does not name the ASHRAE 110 test (23 05 93); all 14 quote rows expire (13 on 2027-03-07, L-13 on 2027-03-15) before the 60-day acceptance period ends 2027-03-20; the risk log is empty | Owner decision needed before the price is approved |
| 34 | 2026-12-23 | test.estimator | Recorded a price change (reopened step 6); added three T6 allowances: M-06 removal and disposal $28,000, M-07 lab gas tags and labels $3,500, M-08 ASHRAE 110 tests $6,300; T6 base 1,042,499.2695; T10 re-spread, all differences 0; T1 row R-017; risks K-01 to K-03; accepted step 6 again (evidence: Amendment 0002); price now $1,299,996.59 | Owner decision 2026-12-23. **The three amounts are invented test values**: no quote and no measured quantity |
| 35 | 2026-12-23 | test.reviewer | Recorded the second review (evidence: Amendment 0002); gave the first price approval at $1,299,996.59 (evidence: the solicitation) | Step 7 then waited for the Authorized Official, so the two-approval fix for BS-025 works live |
| 36 | 2026-12-23 | test.officer | Gave the second price approval at $1,299,996.59 as Authorized Official (evidence: the solicitation); step 7 accepted | Step 8 can start; it waits for the due date fix (BS-035), by owner decision |
| 37 | 2026-12-23 | test.estimator | On v1.0.5: moved the due date from 2027-01-14 14:00 to 2027-01-19 14:00 ET (Amendment 0002, item 3); corrected risk K-02 to all 14 quote rows | BS-035 and BS-007 fixes work live; L-13 is now flagged; price approvals unchanged |
| 38 | 2026-12-23 | test.estimator | Started step 8; found that Amendments 0001 and 0002 were never recorded as addendum changes on this bid, so there is no acknowledgment for either | Filling SF 1442 now would leave item 19 blank; see BS-036. Recording them reopens steps 2 to 6 and clears both price approvals: owner decision needed |
| 39 | 2026-12-23 | test.estimator | Recorded Amendments 0001 (2026-12-17) and 0002 (2027-01-05) as addenda and acknowledged both by hand; steps 2 to 7 reopened and both price approvals cleared; restarted steps 2 to 6; accepted steps 2, 4 and 5 again (evidence: Amendment 0002, the Amendment 0001 sheets, Q-AHU-1R); entered the 60-day acceptance period for SF 1442 | Owner decision 2026-12-23. The amendment files are facsimiles without SF 30 form fields, so they are acknowledged by hand; price unchanged at $1,299,996.59 |
| 40 | 2026-12-23 | test.officer | Accepted step 3 again (evidence: Amendment 0002): the three regulatory checks are still Verified with a source and wage decision Mod 1 still governs | Reopened by the two addenda |
| 41 | 2026-12-23 | test.estimator | Accepted step 6 again at $1,299,996.59 (evidence: Amendment 0002) and started step 7 | Price unchanged by the addenda; all differences 0 |
| 42 | 2026-12-23 | test.reviewer | Checked that both amendments are priced (EF-3, HEX-7, wage Mod 1, tags and labels) and recorded the second review again (evidence: Amendment 0002); first price approval at $1,299,996.59 | Waits for the Authorized Official |
| 43 | 2026-12-23 | test.officer | Second price approval at $1,299,996.59; step 7 accepted again; filled SF 1442 and SF 24 (saved with the bid) | Checked in the PDFs: SF 24 bid date 01/19/2027; SF 1442 item 19 lists 0001 (12/17/2026) and 0002 (01/05/2027), item 17 shows 60 days. Signature fields are on neither filled list. Blank fields: BS-037 |
| 44 | 2026-12-23 | test.estimator | Package index (T11): PK-01 SF 1442, PK-02 Section B, PK-03 SF 24, PK-04 amendment acknowledgments (SF 1442 item 19); priced Section B made outside BidSuite for upload | The four items Section L names. Required form editions left blank: the solicitation states none |
| 45 | 2026-12-23 | test.estimator | Owner uploaded the priced Section B (hash matches the copy made), attached to PK-02; entered reps and certs as current, **a test value: SAM.gov was not checked** (risk K-04) | Owner decision 2026-12-23. BidSuite accepts the date only from the day before release, so it must be entered again if release is later than 2026-12-24 |
| 46 | 2026-12-23 | test.estimator | Checked the SF 1442 (Rev. 12/2022) and SF 24 (Rev. 10/2023) editions against the GSA PDFs; G-7 clear; recorded release checks 1, 3, 4, 5, 8, 9, 10, 11, 12, 15 and 16 as Pass and 14, 18, 20 and 21 as N/A with reasons | Open: 2, 6, 7, 13, 17 and 19. Step 8 not accepted: check 6 cannot pass (BS-039) |
| 47 | 2026-12-23 | bsadmin | Recorded the NAICS 238220 size standard as $19.0 million, applies Yes, read on eCFR (13 CFR 121.201); the Small status is unchanged and stays fictitious | For G-17 and release check 19; to be confirmed on the bid. The account had been locked by failed sign-ins and the owner unlocked it at the server |

## 5. Estimate inputs (invented)

| Item | Labor class | Production (units/hr) | Material unit | Source of material |
|---|---|---|---|---|
| DUCT-0001 supply 24x16 | Sheet Metal JW | 0.5 LF | $48.00/LF | invented |
| DUCT-0002 branches 12x10 | Sheet Metal JW | 1.0 LF | $22.00/LF | invented |
| DUCT-0003/0005 10 in SS | Welder | 0.4 LF | $95.00/LF | invented |
| DUCT-0004 14 in SS | Welder | 0.4 LF | $135.00/LF | invented |
| DUCT-0006 unit-price hood connection | Welder | 0.08 EA | $8,250/EA | invented |
| HVEQ-0001 AHU-1 | Pipefitter JW | 0.0125 EA (80 h) | $186,500 | Q-AHU-1 |
| HVEQ-0002 EF-1/2 | Pipefitter JW | 0.05 EA | $19,300/EA | Q-AHU-1 |
| HVEQ-0003 EF-3 | Pipefitter JW | 0.0625 EA | $19,800 | Q-AHU-1R (late) |
| LABV-0001–0003, 0007 valves | Sheet Metal JW | 0.25 EA | $5,400/EA | Q-LAB-1 (HEX-7 assumed) |
| PLMB CW / HW | Plumber JW | 2.5 LF | $14.00 / $11.00/LF | invented |
| PLMB sinks / ESEW | Plumber JW | 0.125 EA | $1,850 / $2,400/EA | invented |
| ACWS 4 in / 2 in PP | Plumber JW | 1.5 / 2.0 LF | $38.00 / $18.00/LF | invented |
| LGAS N2 / CA / VAC | Pipefitter JW | 1.2 / 1.5 / 1.5 LF | $16 / $13 / $13/LF | invented |
| LGAS outlets | Pipefitter JW | 0.5 EA | $310/EA | invented |
| NTNK-0001 Option 1 | Plumber JW | 0.0417 EA | $24,700 | Q-NT-1 |
| INSL / CTRL / TAB / ELEC / CTRL-0002 | subcontract | – | $68,400 / $156,300 / $14,800 / $38,900 / $14,700 | Q-INS-1, Q-BAS-2 (+ option), Q-TAB-1, Q-ELE-1 |
