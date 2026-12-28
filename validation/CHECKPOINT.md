# Validation checkpoint (resume here)

Updated 2026-12-27. Branch `validation-harness`, draft PR #228. Do not merge, tag or release without the owner's OK.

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

## Open question for the owner
The brief says five master bids; the harness has six (M1 to M6). All six are kept unchanged until the owner says which five.

## Verified
- Regression: 1550 passed, 2 skipped (`reports/suite_after.xml`, commit after 1d9dd40 code).
- Docker tests (install, update, backup, restore, Caddy, release): pass, 1 skip (`reports/suite_docker.xml` for six files; the
  other three files passed in the same session). Behind a re-signing proxy set `BIDSUITE_EXTRA_CA=<CA file>`. `dockerd` can be
  started in the workspace. shellcheck on `installer/*.sh`: clean.
- Harness: last full run is from B146 (before B147 and B148). Rating then: Not Ready, 93.8 %.

## Tasks, in order
1. [ ] Harness: record "No wage decision applies" as the SAMPLE Contracts Lead where a bid has no wage decision; pick the JOC
       check from the list; rerun affected paths.
2. [ ] Lifecycles: FP with EPA, Incentive, JOC, Cost proposal, service quote. A missing baseline means Blocked.
3. [ ] AI: inventory (gateway, tasks, prompts, providers, jobs); simulated provider tests; live AI is unavailable here.
4. [ ] Documents, fault and security variants not yet covered; rebuild report and workbook; rate.
5. [ ] BS-055 purchasing pages (see bsbugs): waits for the owner's OK on the split. BS-062: waits for the owner. BS-070: profile.
