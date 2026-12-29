# Checkpoint, 2026-12-28 (after run-1228e)

Done and verified: PR #228 merged to main (122f1ee). Rating Ready by the rules (98.30 %); see reports/REPORT.md.
In progress: PR #229, branch `b165-takeoff-workspace` (B165 to B167, takeoff measuring page and tools). Local: 9 server tests and
74 browser checks Pass; ruff and mypy clean. Pending: full local suite, GitHub CI, merge.
Release v1.0.9: NOT published. Tag v1.0.9 points at 122f1ee and its build was cancelled. After PR #229 merges: delete the tag,
recreate it on the new main with a placeholder prerelease in the browser (tag pushes are refused from the workspace), delete the
placeholder, wait about 95 min for release.yml, confirm 15 files.
Server (bidsuite-test, https://34-41-211-184.sslip.io): still v1.0.8. /etc/bidsuite/answers already set to the sslip.io address
and public TLS (copy at answers.before-ssl). Update with `sudo bidsuite update --yes` in a screen session; then check health.
Open: BS-084 (needs the owner's AIA files), BS-097, BS-098 (owner decides). Second reviewer still needed (see REPORT.md).
On the owner's test instance: bid SAMPLE-AI-TEST and about 37 Ask AI conversations are test leftovers. Its PMI bids were not changed.
Resume: validation/README.md; stack at /tmp/bsv (temporary). Browser tool checks: harness/browser_takeoff_tools_{a,b,c}.py with
BSV_RUN=1228e (they need bids SAMPLE-M2-2e and SAMPLE-X1-2e on the local stack).
