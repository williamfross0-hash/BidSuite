# BidSuite validation harness – rerun guide

This folder checks, without a person watching, whether estimators can take a bid from the
solicitation to closeout in BidSuite. It drives the real pages as nine SAMPLE people, compares
every number with an answer key that shares no code with BidSuite, and scores the result.
AI tasks are left out. All data is invented and labelled SAMPLE.

## What is here

| Path | What it is |
|---|---|
| `stack.sh` | Starts an isolated BidSuite on this machine: PostgreSQL, Gunicorn with TLS, the worker and a real ClamAV scanner. Everything lives in `/tmp/bsv`. |
| `bsv_settings.py` | BidSuite's production settings, unchanged. |
| `harness/ui.py` | A person at a browser, without the browser. It fills only fields that are on the page and presses only buttons that are there and enabled. A missing or disabled control fails the step, so no workaround can pass. |
| `harness/company.py` | Sets up the SAMPLE company and the nine accounts through the Administration pages. |
| `harness/masters.py` | The six master bids and the inputs for every payment type. |
| `harness/docs.py` | Makes the mock solicitation, drawings, amendment, quotes, proposals, notice, contract and closeout files (PDF). |
| `harness/lifecycle.py` | One bid from start to closeout, page by page. |
| `harness/run_master.py` | Runs one master bid, compares its numbers and files, logs each test. |
| `harness/checks.py` | Everything else: payment types, bad input, access, records, outages, speed, lists and reports, other branches. |
| `harness/browser.py` | Real Chromium at three window sizes. |
| `harness/run_variants.py` | Full lifecycles for the payment types no master bid uses (SAMPLE copies of M1). |
| `harness/run_service_quote.py` | Service-quote lifecycle with hand-worked numbers. |
| `harness/ai_matrix.py` | AI task IDs, the unit tests naming them and their last result. |
| `harness/build_report.py` | Scores the log and writes the workbook and the summary. |
| `oracle/oracle.py` | The answer key (design 5.1, 7.6, 7.7). It imports nothing from BidSuite. |
| `reports/results.jsonl` | One line per test run. A rerun adds a line; the workbook shows the latest and keeps the first result. |
| `reports/BidSuite_Validation_Results.xlsx` | Scores, every test, one sheet per bid and per area, defects, requirement map, feature map. |
| `reports/REPORT.md` | The plain-English report. |
| `reports/defects.json` | The defects found, also logged in `/bsbugs.md`. |
| `evidence/` | Per master bid: the tables BidSuite showed, the generated PDFs and workbooks; browser screenshots. |

## What you need

Ubuntu 24.04 or later (a Killercoda Ubuntu playground works), 2 cores, 4 GB memory, and:

```
sudo apt-get update
sudo apt-get install -y postgresql clamav-daemon libpango-1.0-0 libpangoft2-1.0-0 libreoffice-calc
curl -LsSf https://astral.sh/uv/install.sh | sh          # then, in the repository:
uv python install 3.14 && uv sync --locked
python3 -m venv ~/hv && ~/hv/bin/pip install requests beautifulsoup4 lxml openpyxl pypdf reportlab pyotp playwright
~/hv/bin/playwright install chromium                      # only for browser.py
```

Nothing is sent outside the machine: no mail server, no AI connector and no outside address is
set, and the harness refuses to talk to anything but `localhost`.

## Full run (about 45 minutes on 2 cores)

```
cd validation
./stack.sh reset && ./stack.sh up                 # a fresh, empty BidSuite
(cd harness && ~/hv/bin/python company.py)        # company and accounts, through the pages
./stack.sh save company                           # keep this state to come back to

cd harness
export BSV_RUN=run-$(date +%m%d-%H%M)             # a label for this run
for m in M1 M2 M3 M4 M5 M6; do ~/hv/bin/python run_master.py $m -$BSV_RUN & done; wait
~/hv/bin/python checks.py types bad access integrity grid branch
~/hv/bin/python browser.py
~/hv/bin/python checks.py recover                 # stops and starts services: run it alone
~/hv/bin/python checks.py speed                   # 5,000 lines: run it alone
for v in V-EPA V-INC V-JOC V-CP; do ~/hv/bin/python run_variants.py $v -$BSV_RUN; done
~/hv/bin/python run_service_quote.py -$BSV_RUN; ~/hv/bin/python run_service_quote.py -$BSV_RUN-w --workaround
~/hv/bin/python two_people.py setup; for m in M1 M2 M4 X1; do ~/hv/bin/python two_people.py $m -2p --quick; done
~/hv/bin/python doc_checks.py SAMPLE-X1-2p            # duplicates, extreme quantities
~/hv/bin/python ai_matrix.py
~/hv/bin/python build_report.py
```

The second argument of `run_master.py` is added to the bid number, so a rerun never meets a
number already in use (BS-060).

Since 2026-12-28: the service-quote run also covers award, start of Purchasing and contract closeout. The V-CP variant records a
checked threshold row and an award date, and carries a fee of 452.42 so its price ties to M1's price lines. The five master bids
are M2 to M6; M1 is an extra bid that still counts in every score.

`two_people.py setup` once, then `two_people.py M1 <suffix> --quick`: a company of two people, using the pages that save several
things at once. `sample_forms.py <bid uuid> "<bid type>"`: the SAMPLE forms on an awarded bid. The awarded masters also price a
contract change and issue a pay application ("billing"); its figures are worked out in the harness.

## Rerun only what changed

Every test has a fixed ID, so run only the part a fix touches and build the report again:

```
~/hv/bin/python run_master.py M1 -retest1         # one master bid
~/hv/bin/python checks.py bad                     # one group
~/hv/bin/python build_report.py
```

The workbook then shows the new result, the first result and "Retest". Nothing else is run again.
`./stack.sh restore company` brings back the saved company state without the setup.

## Existing test suite (regression)

```
uv run pytest -q --junitxml=validation/reports/suite_after.xml \
  --ignore=tests/test_b02_stack.py --ignore=tests/test_b03_release.py --ignore=tests/test_b04_install.py \
  --ignore=tests/test_b05a_wizard.py --ignore=tests/test_b05b_start.py --ignore=tests/test_b06_backup.py \
  --ignore=tests/test_b06b_update.py --ignore=tests/test_b112_installer_fixes.py --ignore=tests/test_b90_private_release.py
```

The ignored files need Docker; run them separately once `dockerd` is up (about 75 minutes on 2 cores). Behind a
proxy that re-signs TLS set `BIDSUITE_EXTRA_CA` to its CA file. `reports/suite_before.xml` is the
same run on `main` before the fixes; the report lists any test that passed before and fails after.

## Rules the harness keeps

- Only Pass counts. Fail, Blocked and Not Tested all score zero. Not Applicable is left out.
- A harness error is logged Not Tested, never as a BidSuite failure.
- The answer key is never changed to match BidSuite. When they differ, the test fails.
- A step that needs a control the page does not offer fails; the harness never calls BidSuite's code directly.
- The readiness rating is worked out by `build_report.py` from fixed rules: Ready needs 98 % overall,
  every mandatory check, every master lifecycle through closeout, no new regression and no open High defect.

## Scores

Finance 25, compliance 20, functions and workflows 15, proposal completeness and readiness 15,
integrity and traceability 10, post-award and closeout 5, security, access and audit 5,
reliability, recovery and performance 5. Each area's score is its pass rate; the overall score is
the weighted sum.

## Not covered here

Install, update, backup, restore and the Caddy proxy are covered by the existing Docker tests, not by this harness; SSO; the
service-quote path end to end; Firefox and Safari; every AI task.
