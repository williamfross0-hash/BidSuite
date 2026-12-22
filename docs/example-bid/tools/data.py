"""Single source of facts for the FICTITIOUS example federal bid (BidSuite test and user example).

Everything here is invented: the agency, the solicitation, the building, the wage rates, the
suppliers, every price and every person. Nothing here is a real procurement. The generator
(build_package.py) turns these facts into the solicitation package PDFs, and example-bid.json
(written next to them) feeds the tester script and the automated tests.
"""

from __future__ import annotations

from decimal import Decimal as D

FICTITIOUS = "FICTITIOUS - FOR BIDSUITE TESTING ONLY - NOT A REAL SOLICITATION"

AGENCY = "Federal Test Research Agency (FTRA) - FICTITIOUS"
OFFICE = "FTRA Contracting Office, 100 Test Center Road, Example City, FL 32900"
CONTRACTING_OFFICER = "Jordan Example, Contracting Officer (fictitious)"
CO_EMAIL = "bids@ftra.example"

SOLICITATION = "XX9999-27-B-0001"
TITLE = "Analytical Chemistry Laboratory HVAC and Laboratory Utilities Renovation, Building 214"
SITE = "Building 214, FTRA Test Center, 100 Test Center Road, Example City, FL 32900 (fictitious)"
METHOD = "Invitation for Bids (IFB), sealed bidding (FAR Part 14), firm-fixed-price"
SET_ASIDE = "Total Small Business Set-Aside"
NAICS = "238220 - Plumbing, Heating, and Air-Conditioning Contractors"
SIZE_STANDARD = "As stated in the SBA size-standard table for NAICS 238220 (13 CFR 121.201); not verified for this fictitious solicitation"
MAGNITUDE = "Between $1,000,000 and $5,000,000"
PERFORMANCE_DAYS = 240
ISSUE_DATE = "2026-12-01"
SITE_VISIT = "2026-12-09 10:00 ET at Building 214 main entrance"
QUESTIONS_DUE = "2026-12-15 16:00 ET"
BID_OPENING_ORIGINAL = "2027-01-14 14:00 ET"
BID_OPENING = "2027-01-19 14:00 ET"  # extended by Amendment 0002
BID_GUARANTEE = "20 percent of the bid price, not to exceed $3 million (SF 24 bid bond or other FAR 28.204 security)"
BONDS = "Performance bond (SF 25) and payment bond (SF 25A), each 100 percent of the contract price, within 10 days after award"
INSURANCE = "FAR 28.307-2 minimums: workers' compensation, general liability ($500,000 per occurrence bodily injury), automobile liability"
ACCEPTANCE_PERIOD = "60 calendar days after bid opening (bidders may not offer fewer)"

# Bid schedule (Section B). Options are evaluated (FAR 52.217-5); evaluated total = all lines.
BID_SCHEDULE = [
    {
        "clin": "0001",
        "type": "Base",
        "desc": "Laboratory HVAC: AHU-1 replacement, supply and exhaust ductwork, laboratory airflow valves, fume hood exhaust, exhaust fans, controls, testing and balancing",
        "qty": 1,
        "unit": "LS",
    },
    {
        "clin": "0002",
        "type": "Base",
        "desc": "Plumbing and laboratory waste: domestic water, laboratory sinks, emergency shower/eyewash units, acid-resistant laboratory waste",
        "qty": 1,
        "unit": "LS",
    },
    {
        "clin": "0003",
        "type": "Base",
        "desc": "Laboratory gases: nitrogen, compressed air and laboratory vacuum piping and outlets",
        "qty": 1,
        "unit": "LS",
    },
    {
        "clin": "0004",
        "type": "Unit price",
        "desc": "Additional fume hood exhaust connection (complete, per hood), estimated quantity",
        "qty": 2,
        "unit": "EA",
    },
    {
        "clin": "0005",
        "type": "Option 1",
        "desc": "Replace neutralization tank NT-1 (in-kind, 300 gallon)",
        "qty": 1,
        "unit": "LS",
    },
    {
        "clin": "0006",
        "type": "Option 2",
        "desc": "Building automation integration and graphics for new HVAC equipment",
        "qty": 1,
        "unit": "LS",
    },
]

# Geometry (feet) used by the drawings and the expected takeoff. Building 120 x 50, corridor north.
BUILDING_W, BUILDING_D = 120, 50
LABS = ["101", "102", "103", "104", "105", "106"]  # each 20 ft wide, south side

# Expected takeoff quantities as drawn. "amend1" lists what Amendment 0001 (M-101/M-401 Rev 1) adds.
TAKEOFF = {
    "base": [
        ("HVAC", "Supply duct, galvanized, 24x16", 110, "LF", "M-101"),
        ("HVAC", "Supply branch duct, galvanized, 12x10", 90, "LF", "M-101"),
        ("HVAC", "Supply airflow valve SV-1 to SV-6", 6, "EA", "M-101"),
        ("HVAC", "General exhaust valve GEX-1 to GEX-6", 6, "EA", "M-101"),
        ("HVAC", "Fume hood exhaust valve HEX-1 to HEX-6", 6, "EA", "M-101"),
        ("HVAC", "Fume hood exhaust duct, 316 stainless steel, 10 in round", 84, "LF", "M-101"),
        ("HVAC", "Exhaust main on roof, 316 stainless steel, 14 in round", 120, "LF", "M-101"),
        ("HVAC", "Air handling unit AHU-1, 6,000 cfm, 100% outside air", 1, "EA", "M-401"),
        ("HVAC", "Exhaust fan EF-1 and EF-2 (N+1), high plume", 2, "EA", "M-401"),
        ("PLUMBING", "Domestic cold water, copper Type L, 1 in", 120, "LF", "P-101"),
        ("PLUMBING", "Domestic hot water, copper Type L, 3/4 in", 120, "LF", "P-101"),
        ("PLUMBING", "Laboratory sink with faucet", 6, "EA", "P-101"),
        ("PLUMBING", "Emergency shower/eyewash combination unit", 3, "EA", "P-101"),
        ("PLUMBING", "Acid waste, polypropylene, 4 in main", 120, "LF", "P-101"),
        ("PLUMBING", "Acid waste, polypropylene, 2 in branches", 108, "LF", "P-101"),
        (
            "LAB GAS",
            "Nitrogen, copper Type K cleaned for oxygen service, 3/4 in",
            192,
            "LF",
            "P-501",
        ),
        ("LAB GAS", "Compressed air, copper Type K, 3/4 in", 192, "LF", "P-501"),
        ("LAB GAS", "Laboratory vacuum, copper Type K, 3/4 in", 192, "LF", "P-501"),
        ("LAB GAS", "Laboratory gas outlet (N2, CA, VAC)", 18, "EA", "P-501"),
    ],
    "amend1": [
        ("HVAC", "Fume hood exhaust valve HEX-7 (Lab 106, new FH-7)", 1, "EA", "M-101 Rev 1"),
        (
            "HVAC",
            "Fume hood exhaust duct, 316 stainless steel, 10 in round (FH-7 to EF-3)",
            30,
            "LF",
            "M-101 Rev 1",
        ),
        ("HVAC", "Exhaust fan EF-3, dedicated to FH-7", 1, "EA", "M-401 Rev 1"),
    ],
}

# Fictitious Davis-Bacon wage determination (Building, Brevard County, FL). Rates are invented.
WAGE_DETERMINATION = "FL-TEST-0099 (fictitious)"
WAGE_RATES_MOD0 = [
    ("Pipefitter (incl. HVAC pipe)", D("36.10"), D("14.20")),
    ("Plumber", D("34.85"), D("13.60")),
    ("Sheet Metal Worker (incl. HVAC duct)", D("33.40"), D("12.95")),
    ("Electrician", D("35.20"), D("13.10")),
    ("Laborer: Common or General", D("18.40"), D("4.75")),
    ("Insulator - Mechanical", D("29.75"), D("10.40")),
]
WAGE_MOD1_CHANGES = [  # Amendment 0002: modification 1
    ("Pipefitter (incl. HVAC pipe)", D("38.75"), D("14.20")),
]

# Fictitious supplier and subcontractor quotes (step 5). Two quotes for leveling where useful.
QUOTES = [
    {
        "id": "Q-INS-1",
        "firm": "Coastline Insulation Co. (fictitious)",
        "package": "Mechanical insulation",
        "kind": "Subcontract",
        "amount": D("68400.00"),
        "date": "2027-01-06",
        "scope": "Duct insulation (supply and exhaust), piping insulation, jacketing; Davis-Bacon wages included",
        "excl": "None",
    },
    {
        "id": "Q-INS-2",
        "firm": "Brevard Thermal Services (fictitious)",
        "package": "Mechanical insulation",
        "kind": "Subcontract",
        "amount": D("61900.00"),
        "date": "2027-01-07",
        "scope": "Supply duct insulation, piping insulation, jacketing",
        "excl": "Exhaust duct insulation on roof EXCLUDED; bond premium excluded",
    },
    {
        "id": "Q-BAS-1",
        "firm": "Sunrise Controls Inc. (fictitious)",
        "package": "Controls / BAS",
        "kind": "Subcontract",
        "amount": D("142000.00"),
        "option": D("18500.00"),
        "date": "2027-01-08",
        "scope": "Controls for AHU-1, EF-1/2, airflow valves interface, sequences per 23 09 00; Option 2 graphics priced separately",
        "excl": "Line-voltage power wiring",
    },
    {
        "id": "Q-BAS-2",
        "firm": "Atlantic Building Automation (fictitious)",
        "package": "Controls / BAS",
        "kind": "Subcontract",
        "amount": D("156300.00"),
        "option": D("14700.00"),
        "date": "2027-01-08",
        "scope": "Controls per 23 09 00 including EF-3 (Amendment 0001); Option 2 graphics priced separately",
        "excl": "None",
    },
    {
        "id": "Q-TAB-1",
        "firm": "Precise Balance LLC (fictitious)",
        "package": "Testing, adjusting and balancing",
        "kind": "Subcontract",
        "amount": D("14800.00"),
        "date": "2027-01-05",
        "scope": "TAB per 23 05 93, fume hood face-velocity tests, report",
        "excl": "None",
    },
    {
        "id": "Q-ELE-1",
        "firm": "Spacecoast Electric (fictitious)",
        "package": "Equipment power wiring",
        "kind": "Subcontract",
        "amount": D("38900.00"),
        "date": "2027-01-09",
        "scope": "Power wiring and disconnects for AHU-1, EF-1/2/3 per M-401 Rev 1",
        "excl": "Utility work",
    },
    {
        "id": "Q-AHU-1",
        "firm": "Gulf Air Equipment Supply (fictitious)",
        "package": "HVAC equipment",
        "kind": "Supplier",
        "amount": D("225100.00"),
        "date": "2027-01-04",
        "scope": "AHU-1 $186,500; EF-1 and EF-2 $38,600 (pair); FOB jobsite; 14-week lead time",
        "excl": "Installation",
    },
    {
        "id": "Q-AHU-1R",
        "firm": "Gulf Air Equipment Supply (fictitious)",
        "package": "HVAC equipment",
        "kind": "Supplier",
        "amount": D("244900.00"),
        "date": "2027-01-15",
        "scope": "REVISED after Amendment 0001: adds EF-3 $19,800; AHU-1 and EF-1/2 unchanged",
        "excl": "Installation",
        "late": True,
    },
    {
        "id": "Q-LAB-1",
        "firm": "LabFlow Systems (fictitious)",
        "package": "Laboratory airflow valves",
        "kind": "Supplier",
        "amount": D("97200.00"),
        "date": "2027-01-06",
        "scope": "18 venturi valves (SV-1..6, GEX-1..6, HEX-1..6) with controllers",
        "excl": "HEX-7 (not in original drawings)",
    },
    {
        "id": "Q-NT-1",
        "firm": "PureFlow Tanks (fictitious)",
        "package": "Neutralization tank (Option 1)",
        "kind": "Supplier",
        "amount": D("24700.00"),
        "date": "2027-01-07",
        "scope": "300 gallon polyethylene neutralization tank with limestone chips, pH monitor",
        "excl": "Installation",
    },
]

AMENDMENTS = [
    {
        "no": "0001",
        "date": "2026-12-17",
        "summary": [
            "Pre-bid site visit minutes (2026-12-09) attached.",
            "Answers to bidder questions RFI-01 to RFI-04 attached.",
            "Sheet M-101 replaced with M-101 Rev 1 and M-401 with M-401 Rev 1: adds fume hood FH-7 in Lab 106 with exhaust valve HEX-7, 30 LF of 10 in 316 SS exhaust duct, and dedicated exhaust fan EF-3.",
            "Bid opening date unchanged (2027-01-14 14:00 ET).",
        ],
    },
    {
        "no": "0002",
        "date": "2027-01-05",
        "summary": [
            "Wage determination FL-TEST-0099 is replaced by Modification 1: Pipefitter base rate changes to $38.75 per hour (fringe unchanged).",
            "Specification 22 05 53 (identification) added: valve tags and pipe labels required for all laboratory gas piping.",
            "Bid opening date EXTENDED to 2027-01-19 14:00 ET.",
        ],
    },
]

RFIS = [
    (
        "RFI-01",
        "Is the existing neutralization tank NT-1 to remain if Option 1 is not exercised?",
        "Yes. NT-1 remains and is reconnected to the new 4 in acid waste main.",
    ),
    (
        "RFI-02",
        "Are the laboratory gas pipes to be cleaned for oxygen service?",
        "Nitrogen piping only: cleaned for oxygen service per CGA G-4.1 as specified in 22 63 00. Air and vacuum: standard cleaning.",
    ),
    (
        "RFI-03",
        "Who provides power wiring to AHU-1 and the exhaust fans?",
        "The mechanical contractor, under this contract (see 23 05 00 paragraph 1.4).",
    ),
    (
        "RFI-04",
        "Fume hood FH-7 is shown on the architectural plan but not on M-101. Is it in scope?",
        "Yes. See Amendment 0001: M-101 Rev 1 and M-401 Rev 1 add FH-7, HEX-7 and EF-3.",
    ),
]

PEOPLE = {
    "estimator": "test.estimator (TEST Estimator, Bid Manager and Bid Coordinator)",
    "reviewer": "test.reviewer (TEST Reviewer, Second Reviewer and Pricing Approver)",
    "officer": "test.officer (TEST Officer, Authorized Official, Contracts Lead, Ethics Reviewer, Compliance Officer)",
}
