# Validation checkpoint (resume here)

Updated 2026-12-28. Branch `validation-harness`, draft PR #228. Do not merge, tag or release without the owner's OK.

## Brief (owner, 2026-12-27), in short
Extend and rerun the unattended harness in isolation; decide whether estimators can reliably produce submission-ready bids and
manage awards to closeout. Keep master bids, IDs, inputs, benchmarks and scoring sheets unchanged; block tests with no baseline;
reuse unaffected passes; add labelled SAMPLE variants. Map and test every AI feature (live / simulated / unavailable; live use
needs live proof; no AI self-grading; variable cases 3 times or more). Cover documents, faults, security, retries, concurrency.
Log ID, requirement, scenario, component, prerequisites, inputs, expected, actual, tolerance, variance, evidence, severity, fix,
retest, status (Pass, Fail, Blocked, Not Tested, justified Not Applicable). Only Pass counts.
Weights: finance 25, compliance 20, functions 15, proposal 15, integrity 10, post-award 5, security 5, reliability 5.
Ready: 98 % or more, all mandatory and regression passes, all five lifecycles and supported types verified, no open High or
Critical defect. Final rating: Ready / Conditionally Ready / Not Ready / Validation Incomplete; AI classified separately.
No cost, external message, transaction, real submission, production change or stored credential. SAMPLE data only.

## Owner's decisions (2026-12-28)
- Use best judgment as an expert estimator on the four design questions. The five master bids are M2 to M6; M1 is an extra
  test whose results still count.

## State now (run-1228c)
- Rating: Not Ready (95.60 %, mandatory 994 of 1002). See reports/REPORT.md. AI: Validation Incomplete.
- Open: BS-080 (Medium, intermittent, cause Not verified), BS-070, and Low items. No open High.
- 2026-12-28 later: two-person company run passes (harness/two_people.py); B153 proposal letter and form sources; B154 remove a
  mapped form; SAMPLE test forms in validation/sample_forms. Live test instance (34.41.211.184) runs older code: looked at only.
- Waiting on the owner: licensed AIA files and the other documents listed in the chat of 2026-12-28.
- Next: find BS-080; owner confirms the judgment calls; second review of rules changes. Do not merge without the owner's OK.
