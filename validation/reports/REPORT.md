# BidSuite validation report (non-AI scope)

Date: 2026-12-27. Code tested: `main` at b3c7a27 (B144, B145, PR #227) plus the five fixes on
branch `validation-harness`. All data is invented and labelled SAMPLE.

## Rating

**Not Ready for Operational Use.**

| Rule for "Ready" | Result |
|---|---|
| Overall score 98 % or more | **93.8 %**: not met |
| 100 % of mandatory checks pass | **539 of 541**: not met |
| Every master bid verified through closeout | **5 of 6**: not met (M1 stops at contract closeout) |
| Every supported type verified through closeout | **Not met**: 6 of 10 payment types ran a full lifecycle; 4 were tested at the pricing gate only |
| Finances within tolerance | 277 of 281 number checks match to the cent; the 4 misses are a wrong label, not wrong math |
| No open High or Critical defect | **Two open High: BS-055 and BS-058**: not met |
| No regressions in the existing tests | Met (see "Existing tests") |

Nothing was changed, skipped or loosened to make a check pass. Only Pass counts toward a score.

## What was tested

- A private copy of BidSuite: real PostgreSQL, real Gunicorn web server over TLS, real background
  worker, real ClamAV scanner. Nothing was sent outside the machine. No mail server, no AI
  connector, no real submission. The live test instance was not touched.
- Nine made-up people with the right designations, each signing in with a password and an
  authenticator code, working the real pages. A missing or disabled button is recorded as a
  failure of BidSuite, never worked around.
- An independent calculator (`validation/oracle/oracle.py`) that shares no code with BidSuite. It
  works out labor, materials, quotes, equipment, indirects, markups, tax, bond, rounding, line and
  bid totals from the design rules; BidSuite's pages, exports and database are compared with it.
- 686 logged tests. AI was left out, as asked.

### The six master bids

| Bid | What it is | How far it got | Score |
|---|---|---|---|
| M1 | Federal firm-fixed-price construction, amendment, wage decision, subcontract quotes, bid guarantee | Through award, purchasing start, contract change and step 10. **Contract closeout blocked** (BS-055) | 98.9 % |
| M2 | State and local GMP construction | Full lifecycle through contract closeout | 97.9 % |
| M3 | Defense unit-price manufacturing subcontract with CUI and CMMC; result Not awarded | Full lost-bid branch through step 10 | 93.6 % |
| M4 | Commercial time-and-materials maintenance | Full lifecycle through contract closeout | 97.3 % |
| M5 | Federal cost-plus-fee professional services | Full lifecycle through contract closeout | 97.4 % |
| M6 | Federal IDIQ supply; withdrawn after submission | Through submission and withdrawal | 99.4 % |

M2, M4 and M5 reach contract closeout only because they have no subcontract package. Any award
with a subcontract or purchase order hits BS-055.

### Score by area

| Area | Weight | Passed | Rate |
|---|---|---|---|
| Finance | 25 | 359 of 366 | 98.1 % |
| Compliance | 20 | 44 of 45 | 97.8 % |
| Functions and workflows | 15 | 104 of 112 | 92.9 % |
| Proposal completeness and readiness | 15 | 47 of 51 | 92.2 % |
| Integrity and traceability | 10 | 26 of 28 | 92.9 % |
| Post-award and closeout | 5 | 23 of 24 | 95.8 % |
| Security, access and audit | 5 | 29 of 31 | 93.5 % |
| Reliability, recovery and performance | 5 | 14 of 22 | 63.6 % |
| **Overall** | 100 | 646 Pass, 23 Fail, 10 Not Tested, 7 Not Applicable | **93.8 %** |

Not Tested counts against the score. Not Applicable does not.

## Contract types

| Type | Status |
|---|---|
| Lump sum / firm-fixed-price | Full lifecycle run (M1) |
| GMP | Full lifecycle run (M2) |
| Unit price | Full lifecycle run, lost branch (M3) |
| Time-and-materials / labor-hour | Full lifecycle run (M4) |
| Cost-plus-fee | Full lifecycle run (M5) |
| IDIQ / task order | Run through submission and withdrawal (M6) |
| Fixed price with economic price adjustment | Pricing gate G-4 only: passes |
| Incentive | Pricing gate G-4 only: passes |
| JOC | Pricing gate G-4: **fails** (BS-061) |
| Cost proposal | Inputs save; its price is Not Tested |
| Award-fee, requirements contract, blanket purchase agreement, hybrid of several payment types, multiple-award ordering rules | **Unsupported**: BidSuite has no payment type or rule for these. Definite-quantity work can be bid as unit price. |
| Service quotes (cleaning, testing, fabrication) | Page opens; lifecycle Not Tested |

## What works well

- **The math.** Every estimate, markup, quote and bid-line value BidSuite stored matched the
  independent calculator exactly. Unknown never became zero. Totals with an Unknown show the known
  subtotal and a count of unpriced items.
- **Access.** An outsider gets "forbidden" on every bid page, file and export. Forged approvals
  (second review, price approval, bid type) are refused. Lockout, weak-password refusal, MFA,
  CSRF protection and secure cookies all work.
- **Integrity.** Change, audit and download logs cannot be altered even straight in the database.
  Item IDs cannot be renamed or deleted. Two people editing the same row get a clear conflict and
  nothing is overwritten. A late price change reopens the steps and clears the approval.
- **Bad files.** A virus test file is refused. With the scanner down, uploads are refused and
  work again when it is back. A corrupt workbook is refused with a clear message.
- **Recovery.** Killing the web server mid-save loses nothing and leaves no half-saved record.
- **Every page opens.** 22 lists with exports, 47 bid pages, admin pages and reports.

## Fixed in this run (branch `validation-harness`, not merged)

| No. | Severity | What was wrong |
|---|---|---|
| BS-050 | High | No page to approve a bid-line difference, so any unit price that rounds blocked step 6 |
| BS-051 | High | Release check 21 (FASCSA) could never pass on a Federal or Defense bid |
| BS-052 | High | With a wage decision, a subcontract-only estimate line blocked step 3 |
| BS-053 | Medium | After "Record awarded" on the status page, the Closeout page could not record the result |
| BS-054 | High | Step 10 could not be started or accepted once the result was recorded |

Each was retested through the real pages and has a unit test in
`tests/test_b146_validation_fixes.py`. The BS-054 fix carries a `TODO(design)` for a person to
confirm.

## Still open (backlog, most serious first)

| No. | Severity | Problem |
|---|---|---|
| BS-055 | High | Purchasing after award has almost no pages. A package cannot be released or closed, so a contract with a subcontract can never be closed out |
| BS-058 | High | With no wage decision the price stays Not verified, yet it can be approved and submitted, and the priced schedule prints "DRAFT, do not submit" |
| BS-056 | Medium | Starting two bids in two browser tabs mixes them up |
| BS-057 | Medium | A server error leaves no record in any log |
| BS-060 | Medium | A bid number already in use ends in a bare error page |
| BS-061 | Medium | JOC bids cannot clear gate G-4 |
| BS-062 | Medium | A negative production rate or unit cost is accepted with no warning |
| BS-065 | Medium | A damaged PDF added to the Sheet Register ends in a bare error page |
| BS-069 | Medium | The takeoff grid loses everything typed when more than about 41 rows are saved at once |
| BS-070 | Medium | With 5,000 takeoff lines the Takeoff page takes 4.6 s and the QA page 2.5 s |
| BS-059, 063, 064, 066, 067, 068 | Low | Export of negative numbers as text; past due date accepted; empty and .exe files stored; wrong "nothing priced yet" label; bare message when the database is down; takeoff showed READY FOR QUOTING with no lines |

Steps, expected and actual results, cause and evidence for each are in `bsbugs.md` and
`validation/reports/defects.json`.

## Not tested, and why

| Item | Reason |
|---|---|
| Install, update, backup and restore, Caddy proxy and HSTS | Need Docker containers, which this workspace cannot run. GitHub CI runs those tests. |
| SSO sign-in | Needs an identity provider |
| Service-quote lifecycle | Not reached in this run |
| Cost-proposal price | Not reached in this run |
| Firefox, Safari, Edge | Only Chromium is installed here (three screen sizes passed) |
| Full lifecycle for FP with EPA, Incentive, JOC, Cost proposal | Tested at the pricing gate only |
| AI features | Left out on purpose, pending separate validation |

## Coverage

- **Design tests (section 11.3):** 223 test IDs found. 211 are covered by an existing unit test
  only, 10 by a unit test and this harness, 2 by neither.
- **Pages and features:** 161 found. 116 exercised by the harness, 37 only opened, 8 not exercised.
- The full map is in the workbook, sheets "Requirements" and "Features".

## Existing tests

Before the fixes: 1,533 passed, 3 failed, 2 errors, 2 skipped (the five need Docker).

After the fixes: **1,536 passed, 3 failed, 2 errors, 2 skipped.** The 3 failures and 2 errors are the same five Docker-only tests as before (test_b12a, test_b13a, test_b07, test_b16 x2). The 3 extra passes are the new B146 tests.

## Risks and dependencies

- BS-055 means BidSuite cannot today manage a typical award (one with a subcontract or purchase
  order) through closeout.
- BS-058 means a bid could go out with a schedule marked DRAFT and a price nobody verified.
- Install, update and backup were not proven here. They must pass in CI or on a real server
  before any operational use.
- Speed was measured on two CPU cores; a real server may differ. Not verified.
- The 8-user load test finished with no errors, but the slowest request took 44 seconds.

## What stays with people

BidSuite and this harness check arithmetic, rules and workflow. They do not replace the
estimator's judgment, management approval, legal review or contracting authority. Every approval
in the tests was made by a made-up person with the right designation pressing a button.

## Files

- `validation/README.md`: how to rerun everything, or one part
- `validation/reports/BidSuite_Validation_Results.xlsx`: every test, scores, coverage maps
- `validation/reports/results.jsonl`: raw log, one line per test run
- `validation/reports/defects.json` and `bsbugs.md`: defects
- `validation/evidence/`: generated PDFs, workbooks, table dumps, screenshots
- `validation/harness/`, `validation/oracle/`: the harness and the independent calculator
