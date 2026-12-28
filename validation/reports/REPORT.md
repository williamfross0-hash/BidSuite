# BidSuite validation report

Date: 2026-12-28. Runs `run-1228c`, `run-1228-2p` and `run-1228-forms`. Application code: the head on branch `validation-harness` (draft PR #228, not merged).
All data is invented and labelled SAMPLE. The live test instance was not touched.

## Rating

**BidSuite without AI: Not Ready for Operational Use.**
**AI features: Validation Incomplete — Readiness Not Verified** (no live AI service was available).

| Rule for "Ready" | Result |
|---|---|
| Overall 98 % or more (only Pass counts) | **95.60 %**: not met (was 93.63 %) |
| Two-person company (one estimator, one approver with every role) | Federal, state and commercial bids all reached contract closeout: 288 of 289 checks (the miss is the BS-066 label). Not in the score |
| Every mandatory check passes | **994 of 1002**: not met |
| All five master bids (M2 to M6) through closeout | **4 of 5**: M6 stopped once at Submit (BS-080) |
| Extra bid M1 (purchasing bid) through closeout | Met; still counted in every score |
| No open High or Critical defect | Met: none open |
| No regressions in existing tests | Met: 1,571 passed, 2 skipped, 0 failed (run before the last small form change, whose own tests pass). Docker tests (82, 1 skipped) reused from 2026-12-27: no installer code changed since |

No check was loosened to make it pass. The owner decided on 2026-12-28 that the five master bids are M2 to M6.

## In plain words

- **Construction bids priced line by line:** the arithmetic matched an independent calculator (565 of 569 number checks; the
  4 misses are a wrong label, BS-066, not wrong math).
- **After award:** a package can now be bought, released and closed on the pages, and the contract closed (BS-055 fixed).
- **Cost proposals:** the price is shown and downloadable, and a mismatch with the bid lines holds the bid (BS-072, 073 fixed).
- **Service quotes:** an estimator can now take one from start through submission, award and contract closeout. The test quote
  made 2 purchasing items but no purchasing package, so package buying was not tested on a quote.
- **One unexplained failure:** on one extra M6 run the page did not show "Submitted" right after Submit. A later look showed it
  was saved. It did not repeat in 3 more M6 runs. It stays counted as a failure (BS-080).

## Score by area

| Area | Weight | Passed | Rate |
|---|---|---|---|
| Finance | 25 | 704 of 710 | 99.2 % |
| Compliance | 20 | 77 of 82 | 93.9 % |
| Functions and workflows | 15 | 147 of 153 | 96.1 % |
| Proposal completeness and readiness | 15 | 127 of 130 | 97.7 % |
| Integrity and traceability | 10 | 41 of 42 | 97.6 % |
| Post-award and closeout | 5 | 46 of 50 | 92.0 % |
| Security, access and audit | 5 | 30 of 32 | 93.8 % |
| Reliability, recovery and performance | 5 | 18 of 23 | 78.3 % |

Tests: 1231. Pass 1190, Fail 13, Blocked 5, Not Tested 14, justified Not Applicable 9.

One failing row (`SQW-status-after-letter`) is left over from the run before the service-quote fix. The harness no longer
produces it. It is still counted as a failure.

## Contract types

| Type | Status |
|---|---|
| Lump sum (M1), GMP, unit price, T&M, cost-plus-fee | Through contract closeout; M3 is the lost-bid branch |
| IDIQ / task order (M6) | Stopped at Submit once (BS-080); earlier and repeat runs passed Submit |
| Fixed price with price adjustment, incentive, JOC, cost proposal (SAMPLE copies of M1) | Every stage passed through closeout |
| Service quote (SAMPLE, no master benchmark) | Every stage passed when an estimator starts it; not when the Contracts Lead starts it (BS-081) |
| Award-fee, requirements, blanket agreement, hybrid payment types, multiple-award ordering rules | Unsupported |

The cost-proposal sample was changed so its price ties to M1's price lines (a fee of 452.42 was added, total 82,952.42), and it
now records a checked threshold row and an award date. No master benchmark was changed.

## Fixed (not merged)

BS-050 to 058, 060 to 062, 065, 069, 072 to 079, 082, 083. BS-076 to 079 were faults in this round's own new pages, found and fixed
before merge. BS-057 (config) and the BS-075 status rule need a second reviewer.

## Open

| No. | Severity | Problem |
|---|---|---|
| BS-080 | Medium | Once, the bid page did not show "Submitted" straight after Submit; cause Not verified |
| BS-070 | Medium | Takeoff page slow with 5,000 lines (p95 3.0 s, target 2 s) |
| BS-084 | Medium | AIA forms come as Word and Excel; the form mapper takes only fillable PDFs |
| BS-085 | Medium | Company address, telephone and e-mail are not held, so letters and forms leave them blank |
| BS-086 | Medium | A small bid took about 100 separate saves before Submit in the test run |
| BS-088 | Medium | Schedule-of-values lines cannot be filled on a payment application form |
| BS-059, 063, 064, 066, 067, 068, 071, 081, 087 | Low | See `bsbugs.md` |

Reproduction steps, expected and actual results and cause are in `bsbugs.md` and `reports/defects.json`.

## Small-company review (2026-12-28)

Looked at as a two-person mechanical shop bidding federal, state and commercial work:

- **Added:** a proposal letter for any bid (price, how long it holds, addenda, clarifications, exclusions, signature block).
  Before, a commercial or state customer got only a price table.
- **Added:** customer and state forms can now take the project, customer, approved price and bid guarantee.
- **Added:** 12 original SAMPLE test forms (`validation/sample_forms/`), and "Remove from use" so a test form goes once the
  real one is mapped. 10 of 12 uploaded, mapped, filled and read back correctly; signature fields stayed blank.
- **Still missing:** see BS-084 to BS-088. Also not built: pay applications after award, payroll export (WH-347), filled RFI and
  change-order letters, and a library of the company's own production rates (cost history keeps unit costs only).

## Judgment calls to confirm (the design is silent)

1. Negative rates and costs are refused; a deduct is entered as a change or a markup.
2. Thresholds admin page; cost-proposal workbook columns; the bid is held if the price differs from the bid lines by over 1.00.
3. Service quote team of six roles; READY uses the quote's own checks, not construction steps or gate G-4.
4. Purchasing screen layout. Still no pages for submittals, subcontracting-plan goals, ethics concerns or change orders.

## AI (classified separately)

`reports/ai_matrix.csv` lists 41 task IDs with their code and the unit tests that name them. Those tests pass with stand-in
providers, including schema retry, budget and data-gate tests. A test naming a task does not prove every part of it was tested.
No provider, model, prompt quality, citation accuracy, precision, recall, repeatability, latency or cost was measured live.
**Do not rely on any AI output in live work on the strength of this report.** Also not mapped one by one: providers, fallbacks,
background jobs and settings.

## Not tested

Scanned documents and OCR, split tables, conflicting revisions, duplicate documents, stale sources, unusual units, extreme
values, very long inputs, record retention, SSO (no identity provider), Firefox, Safari, Edge (Chromium only), live AI, mail.
Design tests: 221 of 223 have a unit test or harness case. Pages: 116 exercised, 37 only opened, 8 not exercised.

## Safe uses today, with restrictions

Suggested only for a supervised trial with SAMPLE or parallel-run data, not as the system of record. A person checks the price
and every generated document, and reloads the bid page after Submit to confirm the status.

## Approvals that stay with people

The estimator checks quantities, rates and the price. Management approves price and bid/no-bid. Legal reviews terms and
certifications. The contracting authority signs, submits and accepts changes. Test approvals were made by made-up people.

## Needed before "Ready"

1. Find or rule out the cause of BS-080.
2. Fix or accept the open Medium and Low items.
3. Confirm the judgment calls above; second review of the rules changes.
4. Build the missing document cases; test AI with a live service and independent reference answers.
5. Prove install, update and restore on a real server; repeat speed tests on the intended hardware.

## Files

`README.md` (rerun guide), `reports/BidSuite_Validation_Results.xlsx` (every test, scores, traceability), `reports/results.jsonl`,
`reports/defects.json`, `reports/ai_matrix.csv`, `reports/suite_after.xml`, `reports/suite_docker.xml`, `evidence/`, `harness/`, `oracle/`.
