# Example federal bid – Analytical Chemistry Laboratory (FICTITIOUS)

**Everything in this folder is invented** for testing BidSuite and as a worked user example. The agency
("Federal Test Research Agency"), the solicitation XX9999-27-B-0001, the building, the wage rates, the
suppliers, the prices and the people are fictitious. Every PDF page says so.

It is used three ways:

1. **Tester script** – `TESTER_SCRIPT.md` walks a person from the solicitation to award with the
   three test accounts, with the expected result of every step.
2. **Automated tests** – `tests/test_example_bid_federal_lab.py` checks the package against
   `example-bid.json`, starts the bid through the wizard pages, and pins each bug found on the
   live run as an `xfail(strict=True)` test (BS-006, BS-007, BS-008) that fails loudly once fixed.
3. **User example** – the same script, read start to finish, shows how a federal sealed bid moves
   through BidSuite.

Findings from running it go in `/bsbugs.md` at the repository root. `BID_DECISIONS.md` records
every decision, assumption, fact and fabrication, with a step-by-step log of the live run.

## The solicitation at a glance

| Item | Value |
|---|---|
| Solicitation | XX9999-27-B-0001, Invitation for Bids (sealed bid), firm-fixed-price |
| Project | Analytical Chemistry Laboratory HVAC and Laboratory Utilities Renovation, Building 214 |
| Set-aside / NAICS | Total small business set-aside; 238220 |
| Magnitude | Between $1,000,000 and $5,000,000 |
| Bid opening | 2027-01-14 14:00 ET, extended to **2027-01-19 14:00 ET** by Amendment 0002 |
| Bid schedule | CLINs 0001–0003 lump sum (HVAC, plumbing, lab gases); 0004 unit price (2 EA est.); 0005 Option 1; 0006 Option 2; all evaluated |
| Bonds | Bid guarantee 20 percent (SF 24); performance and payment bonds 100 percent |
| Wage determination | FL-TEST-0099 (fictitious); Modification 1 in Amendment 0002 raises the Pipefitter base rate |

## Package (`package/`)

| File | What it tests |
|---|---|
| `01_Solicitation_XX9999-27-B-0001.pdf` | SF 1442 data, bid schedule, scope, instructions, clauses, wage determination (steps 1–3) |
| `02_Drawings_Rev0.pdf` | G-001, M-001, M-101, M-401, P-101, P-501 at 3/32 in = 1 ft with a graphic scale (step 4 takeoff) |
| `03_Specifications.pdf` | 13 abbreviated sections in Divisions 01, 22 and 23 (compliance matrix, scope map) |
| `04_Amendment_0001.pdf` + `04a_Drawings_Amendment_0001_M-101_M-401_Rev1.pdf` | Pre-bid minutes, RFI answers, revised sheets adding FH-7, HEX-7 and EF-3 (addendum and revised-drawing reopen) |
| `05_Amendment_0002.pdf` | Wage-determination modification, added spec section, bid date extension (wage-change reopen, wage floor) |
| `quotes/Q-*.pdf` | Ten supplier and subcontractor quotes, with two-quote leveling, an exclusion gap and a late revised quote (step 5) |
| `award/` | Notice of award and bid abstract (award setup and closeout) |

Rebuild everything with `python3 docs/example-bid/tools/build_package.py` (needs `reportlab`).
The facts live in `tools/data.py`; `example-bid.json` is written from them.
