# BidSuite validation report

Date: 2026-12-28. Run `run-1228e` from an empty database, plus the live AI test in `AI_TESTS.md`.
Application code: branch `validation-harness` (draft PR #228, not merged). All data is invented and labelled SAMPLE.

## Rating

**BidSuite without AI: Ready for Operational Use, by the agreed rules, once PR #228 is merged and the reviews below are done.**
**Takeoff AI, Ask AI and addendum impact (ChatGPT): Conditionally Ready.** A person checks every row, as the program already requires.
**All other AI tasks: Validation Incomplete — Readiness Not Verified** (stand-in services only).

| Rule for "Ready" | Result |
|---|---|
| Overall 98 % or more (only Pass counts) | **98.30 %**: met, narrowly (was 95.60 %) |
| Every mandatory check passes | **1,011 of 1,011**: met |
| All five master bids (M2 to M6), and the extra bid M1, through their last stage | **6 of 6**: met |
| No open High or Critical defect | Met |
| No regressions in existing tests | Met: 1,605 passed, 2 skipped, 0 failed. Docker install tests (82, 1 skipped) are from 2026-12-27; no installer code changed, but there are new database changes |

569 of 569 number checks equal the independent answer key.

## How the last points were reached

- Harness corrections, not looser checks: the insurance certificate form (T10) is no longer sent to the mapper, because the agent
  fills it. An old crash row (G-grid) is marked Not applicable. The old service-quote READY check was put back and measured again.
- The 11 checks still Not tested count against the score.

## Large bid (X1, new; not in the score)

120 items, 4 trades, 24 quotes, 10 bid lines, quantities from 0.0001 to 999,999.9999, $25 million, run by two people from start to
contract closeout. Every BidSuite figure equals the answer key. One miss: the exported Excel estimate differs by a cent on 17 lines,
3 cents in all (BS-098).

## Two-person company

Federal (M1), state (M2), commercial (M4) and X1 all reached contract closeout with one estimator and one approver.
Saves before Submit: federal 93, state 69.

## Speed, 5,000 lines, 2-core machine

Takeoff page 0.77 s (was 4.60), QA page 0.69 s (was 2.48), target 2 s. 8 people at once: slowest page 5.5 s.

## Takeoff measuring page, added after the run above (PR #229, B165 to B167)

Not part of the scored run. Checked on its own: 9 server tests, and 83 browser checks in Chromium, all Pass
(`reports/takeoff_tools_browser.txt`; rerun with `harness/browser_takeoff_tools_a.py`, `_b.py`, `_c.py`).

- Layout: tools in a strip left of the drawing; each tool shows only its own options.
- Tools: count, length, area, volume, wall area, slope, drops and risers, rectangle, perimeter, curves, a count at each bend,
  detail scales, ruler, snap, rotate, move, earlier-revision underlay, five markups, print, drag a point, measure again.
- On the owner's test server (v1.0.9, signed-in estimator, bid SAMPLE-AI-TEST, 2026-12-28): 30 checks run in the page, all
  agreeing with the server's numbers; a real mouse drag of a point was Not verified there (window resized mid-test).
- Not tested: Firefox, Safari, Edge, a touch screen, real customer drawings, a printed page on paper.

## Open

| No. | Severity | Problem |
|---|---|---|
| BS-084 | Medium | AIA forms come as Word and Excel; the form mapper takes only fillable PDFs (deferred by the owner) |

BS-097 and BS-098 fixed in B168 (owner's decisions of 2026-12-28); harness check X1-O-WB-recalc not rerun (Not verified).

Not built: WH-347 payroll (owner's choice). Unsupported payment types: award-fee, requirements, blanket agreement, hybrid,
multiple-award ordering rules.

## Decisions to confirm (the design is silent)

1. Negative rates and costs are refused; a deduct is a change or a markup.
2. A cost proposal holds the bid if its price differs from the bid lines by over 1.00.
3. A service quote's READY uses the quote's own checks, not construction steps or gate G-4.
4. Empty files and programs are refused as bid documents.
5. An information category can be added to a bid but not taken off.
6. The same symbol cannot be counted twice on one sheet by AI unless the first line is superseded.
7. Takeoff tools the design does not name (markups, wall area, slope, drops and risers, curves, detail scales, measure again).

## A second person should review before merge

Status and release rules (B151, B152 follow-up, B155, B163), data handling (B164), settings (B147, B162), measuring rules (B166, B167).

## Not tested

SSO (no identity provider), Firefox, Safari, Edge, mail, a scanned solicitation, out-of-date sources, unusual units, very long
documents, end of record retention, real customer drawings, install and restore of this exact version on a real server.
Split tables and conflicting revisions were tested on drawings with live AI only (`AI_TESTS.md`), so they still count as Not tested here.

## Approvals that stay with people

The estimator checks quantities, rates and the price. Management approves price and bid/no-bid. Legal reviews terms and
certifications. The contracting authority signs, submits and accepts changes. Test approvals were made by made-up people.

## Files

`README.md` (rerun guide), `reports/BidSuite_Validation_Results.xlsx`, `reports/AI_TESTS.md`, `reports/results.jsonl`,
`reports/defects.json`, `reports/ai_matrix.csv`, `reports/suite_after.xml`, `reports/suite_docker.xml`, `evidence/` (this run only; older runs are in the branch history), `harness/`, `oracle/`.
