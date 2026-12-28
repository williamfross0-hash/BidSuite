# BidSuite validation report

Date: 2026-12-28. Run `run-1228b`. Application code: commit 1d9dd40 on branch `validation-harness` (draft PR #228, not merged).
All data is invented and labelled SAMPLE. The live test instance was not touched.

## Rating

**BidSuite without AI: Not Ready for Operational Use.**
**AI features: Validation Incomplete — Readiness Not Verified** (no live AI service was available).

| Rule for "Ready" | Result |
|---|---|
| Overall 98 % or more (only Pass counts) | **93.63 %**: not met |
| Every mandatory check passes | **974 of 994**: not met |
| Every lifecycle and supported type through closeout | **Not met** (see below) |
| No open High or Critical defect | **Five open High: BS-055, 072, 073, 074, 075**: not met |
| No regressions in existing tests | Met: 1,550 passed, 2 skipped, 0 failed; Docker tests passed |

The score fell from a first rerun figure of 96.9 % because this run added harder areas (Cost proposal, service quotes, untested
document cases). No check was changed or loosened to make it pass.

## In plain words

- **Construction bids, priced line by line:** the arithmetic matched an independent calculator (565 of 569
  number checks; the 4 misses are a wrong label, BS-066, not wrong math). These bids can be built, approved and submitted.
- **After award:** a contract with any subcontract or purchase order cannot be closed out (BS-055).
- **Cost proposals:** cannot be submitted, and the cost-element price is never shown or produced (BS-072, BS-073).
- **Service quotes:** the quote letter is correct (1,007.75 by hand and in the letter) only when the Contracts Lead starts the
  quote; the quote can never be recorded as submitted or awarded (BS-074, BS-075).

## Score by area

| Area | Weight | Passed | Rate |
|---|---|---|---|
| Finance | 25 | 700 of 710 | 98.6 % |
| Compliance | 20 | 74 of 80 | 92.5 % |
| Functions and workflows | 15 | 145 of 152 | 95.4 % |
| Proposal completeness and readiness | 15 | 84 of 88 | 95.5 % |
| Integrity and traceability | 10 | 39 of 40 | 97.5 % |
| Post-award and closeout | 5 | 35 of 47 | 74.5 % |
| Security, access and audit | 5 | 30 of 32 | 93.8 % |
| Reliability, recovery and performance | 5 | 17 of 23 | 73.9 % |

Tests: 1180. Pass 1124, Fail 21, Blocked 12, Not Tested 15, justified Not Applicable 8.

## Contract types

| Type | Status |
|---|---|
| Lump sum, GMP, unit price, T&M, cost-plus-fee, IDIQ (master bids M1 to M6) | M2, M4, M5 through contract closeout; M3 lost-bid branch and M6 withdrawal complete; M1 stops at contract closeout (BS-055) |
| Fixed price with price adjustment, incentive, JOC (SAMPLE copies of M1) | Run through step 10; contract closeout blocked (BS-055). JOC now passes (BS-061 fixed) |
| Cost proposal | Stops at Submit (BS-072) |
| Service quote | Stops at bid type for an estimator (BS-074); never reaches Submit (BS-075) |
| Award-fee, requirements, blanket agreement, hybrid payment types, multiple-award ordering rules | Unsupported |

M2, M4 and M5 finish only because they have no subcontract package.

## Fixed so far (not merged)

BS-050 to 054, 056, 057, 058, 060, 061, 065, 069. Each has a unit test. BS-057 touches `config/`, which needs a second reviewer.
BS-054 and BS-058 carry `TODO(design)` items for a person to confirm.

## Open

| No. | Severity | Problem |
|---|---|---|
| BS-055 | High | No pages to release or close a purchasing package |
| BS-072 | High | Cost proposal cannot be submitted: no page for the threshold row or expected award date |
| BS-073 | High | Cost proposal price never shown or produced; submitted price can differ with no warning |
| BS-074 | High | A service quote's team cannot include the Contracts Lead or Authorized Official |
| BS-075 | High | A service quote stays On hold and cannot be submitted or awarded |
| BS-062, 070 | Medium | Negative rate or cost accepted; Takeoff and QA pages slow with 5,000 lines (p95 3.8 s and 2.0 s) |
| BS-059, 063, 064, 066, 067, 068, 071 | Low | See `bsbugs.md` |

Reproduction steps, expected and actual results and cause are in `bsbugs.md` and `reports/defects.json`.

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

Suggested only for a supervised trial with SAMPLE or parallel-run data, not as the system of record:
line-by-line construction estimating up to submission, with a person checking the price and every generated document.
Not for: cost proposals, service quotes, or managing awards that involve purchasing.

## Approvals that stay with people

The estimator checks quantities, rates and the price. Management approves price and bid/no-bid. Legal reviews terms and
certifications. The contracting authority signs, submits and accepts changes. Test approvals were made by made-up people.

## Needed before "Ready"

1. Build the purchasing release and close pages (split proposed; waits for the owner).
2. Decide and build the cost-proposal pages and output, and how its price ties to the bid lines.
3. Decide the service-quote team and what makes a service quote READY.
4. Decide whether negative rates and costs are refused.
5. Build the missing document cases; test AI with a live service and independent reference answers.
6. Prove install, update and restore on a real server; repeat speed tests on the intended hardware.

## Files

`README.md` (rerun guide), `reports/BidSuite_Validation_Results.xlsx` (every test, scores, traceability), `reports/results.jsonl`,
`reports/defects.json`, `reports/ai_matrix.csv`, `reports/suite_after.xml`, `reports/suite_docker.xml`, `evidence/`, `harness/`, `oracle/`.
