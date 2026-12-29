# Checkpoint, 2026-12-28 (after run-1228e)

Done and verified: PR #228 merged to main (122f1ee). Rating Ready by the rules (98.30 %); see reports/REPORT.md.
PR #229 merged (bf7cdb5): takeoff measuring page and tools (B165 to B167). 9 server tests and 74 browser checks Pass; CI Pass.
Release v1.0.9: published from bf7cdb5, marked latest, 15 files.
Server (bidsuite-test, https://34-41-211-184.sslip.io): updated v1.0.8 to v1.0.9 on 2026-12-29; health check passed; HTTPS
certificate valid. Backup taken first: /srv/bidsuite/backups/bidsuite-20261229T030125Z.tar.age. Log: /root/up109.log.
Not verified: the new takeoff tools on the server itself with a signed-in person (checked on the local stack only).
Open: BS-084 (needs the owner's AIA files), BS-097, BS-098 (owner decides). Second reviewer still needed (see REPORT.md).
On the owner's test instance: bid SAMPLE-AI-TEST and about 37 Ask AI conversations are test leftovers. Its PMI bids were not changed.
Resume: validation/README.md; stack at /tmp/bsv (temporary). Browser tool checks: harness/browser_takeoff_tools_{a,b,c}.py with
BSV_RUN=1228e (they need bids SAMPLE-M2-2e and SAMPLE-X1-2e on the local stack).
