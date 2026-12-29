# Checkpoint, 2026-12-28 (after run-1228e)

Done and verified: PR #228 merged to main (122f1ee). Rating Ready by the rules (98.30 %); see reports/REPORT.md.
PR #229 merged (bf7cdb5): takeoff measuring page and tools (B165 to B167). 9 server tests and 74 browser checks Pass; CI Pass.
Release v1.0.9: published from bf7cdb5, marked latest, 15 files.
Server (bidsuite-test, https://34-41-211-184.sslip.io): updated v1.0.8 to v1.0.9 on 2026-12-29; health check passed; HTTPS
certificate valid. Backup taken first: /srv/bidsuite/backups/bidsuite-20261229T030125Z.tar.age. Log: /root/up109.log.
Takeoff tools checked on the server at v1.0.9 with a signed-in estimator (bid SAMPLE-AI-TEST, sheet M-111): 34 checks.
PR #231 merged (59606e5): B168 = BS-098 (BidSuite rounding wins in the workbook), BS-097 (acknowledged addenda), Full view of
the takeoff page, viewer polish. Owner accepted B166 and B167 as sole reviewer and deferred BS-084 (2026-12-28).
Release v1.0.10: published, latest, 15 files. Server updated v1.0.9 to v1.0.10 on 2026-12-29; health check passed. Backup taken
first: /srv/bidsuite/backups/bidsuite-20261229T141315Z.tar.age. Log: /root/up1010.log.
Not verified: Full view on the server with a signed-in person (the session had ended; the owner signs in). Harness check
X1-O-WB-recalc not rerun after BS-098.
Open: BS-084 (deferred by the owner; needs the AIA files). Second reviewer still needed (see REPORT.md).
On the owner's test instance: bid SAMPLE-AI-TEST and about 37 Ask AI conversations are test leftovers. Its PMI bids were not changed.
Resume: validation/README.md; stack at /tmp/bsv (temporary). Browser tool checks: harness/browser_takeoff_tools_{a,b,c}.py with
BSV_RUN=1228e (they need bids SAMPLE-M2-2e and SAMPLE-X1-2e on the local stack).
