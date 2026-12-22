"""Build the FICTITIOUS example federal bid package for BidSuite testing.

Run from the repository root:  python3 docs/example-bid/tools/build_package.py [--award-amount 1234567.89]
Needs reportlab (pip install reportlab); it is a docs tool, not an application dependency.
Writes the PDFs under docs/example-bid/package/ and docs/example-bid/example-bid.json.
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import TABLOID as tabloid, landscape, letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

sys.path.insert(0, str(Path(__file__).parent))
import data as d  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "package"
SS = getSampleStyleSheet()
BODY = ParagraphStyle("b", parent=SS["Normal"], fontSize=10, leading=13)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=8.5, leading=10.5)
H1 = ParagraphStyle("h1", parent=SS["Heading1"], fontSize=15, spaceAfter=6)
H2 = ParagraphStyle("h2", parent=SS["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=4)
CELL = ParagraphStyle("c", parent=BODY, fontSize=8.5, leading=10.5)
CELLB = ParagraphStyle("cb", parent=CELL, fontName="Helvetica-Bold")


def money(v: Decimal) -> str:
    return f"${v:,.2f}"


def banner(c: canvas.Canvas, w: float, h: float, label: str) -> None:
    c.saveState()
    c.setFont("Helvetica-Bold", 7.5)
    c.setFillColor(colors.HexColor("#b00020"))
    c.drawCentredString(w / 2, h - 0.32 * inch, d.FICTITIOUS)
    c.drawCentredString(w / 2, 0.22 * inch, f"{d.FICTITIOUS} | {label} | page {c.getPageNumber()}")
    c.restoreState()


def doc(path: Path, label: str, story: list, size=letter) -> None:
    def deco(c, _doc):
        banner(c, size[0], size[1], label)

    SimpleDocTemplate(
        str(path),
        pagesize=size,
        title=f"{label} (FICTITIOUS)",
        author="BidSuite test data",
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.55 * inch,
    ).build(story, onFirstPage=deco, onLaterPages=deco)


def table(rows, widths, head=True):
    data = [
        [Paragraph(str(x), CELLB if head and i == 0 else CELL) for x in r]
        for i, r in enumerate(rows)
    ]
    t = Table(data, colWidths=widths, repeatRows=1 if head else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    if head:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6e6e6")))
    t.setStyle(TableStyle(style))
    return t


def P(text, style=BODY):
    return Paragraph(text, style)


# ---------------------------------------------------------------- solicitation
def solicitation() -> None:
    s: list = [
        P(
            f"SOLICITATION, OFFER AND AWARD (Construction) - SF 1442 data, facsimile for testing",
            H1,
        ),
        P(
            "This is an invented solicitation for software testing. It is not a government form and was not issued by any agency.",
            SMALL,
        ),
        Spacer(1, 6),
    ]
    rows = [
        ["Item", "Entry"],
        ["1. Solicitation number", d.SOLICITATION],
        ["2. Type of solicitation", "Sealed bid (IFB)"],
        ["3. Date issued", d.ISSUE_DATE],
        ["5. Project", d.TITLE],
        ["6/7. Issued by / address offer to", d.OFFICE],
        ["8. Contracting Officer", f"{d.CONTRACTING_OFFICER}; {d.CO_EMAIL}"],
        [
            "9. Set-aside / NAICS / size standard",
            f"{d.SET_ASIDE}; NAICS {d.NAICS}; size standard: {d.SIZE_STANDARD}",
        ],
        ["10. Magnitude of construction", d.MAGNITUDE],
        [
            "11. Period of performance",
            f"Complete all work within {d.PERFORMANCE_DAYS} calendar days after notice to proceed",
        ],
        ["12a. Performance and payment bonds required", f"Yes. {d.BONDS}"],
        [
            "13a. Sealed bids received",
            f"Until {d.BID_OPENING_ORIGINAL} (see amendments); bids opened publicly at that time by video link",
        ],
        ["13c. Bid guarantee", f"Required: {d.BID_GUARANTEE}"],
        ["13d. Offer acceptance period", d.ACCEPTANCE_PERIOD],
        ["Site visit", d.SITE_VISIT],
        ["Questions due", d.QUESTIONS_DUE],
        ["Place of performance", d.SITE],
    ]
    s += [table(rows, [2.2 * inch, 4.8 * inch]), PageBreak()]

    s += [
        P("SECTION B - BID SCHEDULE", H1),
        P(
            "Bid every line. A bid that omits a line, including an option, is nonresponsive. Line 0004 is a unit-price line: "
            "the evaluated amount is the unit price multiplied by the estimated quantity. Options are evaluated by adding "
            "their prices to the base (FAR 52.217-5); evaluation does not obligate the Government to exercise them."
        ),
        Spacer(1, 6),
    ]
    rows = [["CLIN", "Type", "Description", "Qty", "Unit", "Unit price", "Amount"]]
    for b in d.BID_SCHEDULE:
        rows.append(
            [b["clin"], b["type"], b["desc"], b["qty"], b["unit"], "$ ________", "$ ________"]
        )
    rows.append(["", "", "TOTAL EVALUATED BID (all lines)", "", "", "", "$ ________"])
    s += [
        table(
            rows,
            [
                0.5 * inch,
                0.75 * inch,
                3.0 * inch,
                0.4 * inch,
                0.45 * inch,
                0.85 * inch,
                0.85 * inch,
            ],
        ),
        Spacer(1, 8),
        P(
            "Award will be made to the responsible bidder whose bid, conforming to the IFB, is lowest in total evaluated price."
        ),
        PageBreak(),
    ]

    s += [P("SECTION C - DESCRIPTION OF WORK", H1)]
    for t in [
        "Renovate the HVAC and laboratory utilities serving six analytical chemistry laboratories (Rooms 101-106) and the north corridor of Building 214, an occupied single-story laboratory building, as shown on drawings G-001, M-001, M-101, M-401, P-101 and P-501 and specified in Divisions 01, 22 and 23.",
        "HVAC: replace roof-mounted AHU-1 with a 6,000 cfm 100 percent outside air unit; new supply main and branches; laboratory airflow (venturi) valves for supply, general exhaust and fume hood exhaust; 316 stainless steel fume hood exhaust ductwork and roof exhaust main; high-plume exhaust fans EF-1 and EF-2 (N+1); controls; testing, adjusting and balancing; fume hood face-velocity tests.",
        "Plumbing: domestic hot and cold water mains, six laboratory sinks, three emergency shower/eyewash units, polypropylene acid waste to the existing neutralization tank NT-1.",
        "Laboratory gases: nitrogen (cleaned for oxygen service), compressed air and laboratory vacuum mains, drops and 18 outlets.",
        "Power wiring and disconnects for new mechanical equipment are part of this contract.",
        "The building stays occupied. Labs are released two at a time; each lab outage may not exceed 21 calendar days. Hot work needs a permit 24 hours in advance.",
    ]:
        s += [P(t), Spacer(1, 4)]

    s += [PageBreak(), P("SECTION L-TYPE - INSTRUCTIONS TO BIDDERS (summary)", H1)]
    for t in [
        "Submit the SF 1442 (blocks 14-20 completed and signed), the Section B bid schedule, the bid guarantee, and an acknowledgment of every amendment (SF 30 or block 19 of the SF 1442).",
        "Submit bids by email to the Contracting Officer before the bid opening time. Late bids are handled under FAR 52.214-7.",
        "Representations and certifications are by reference to SAM.gov (FAR 52.204-8); bidders must be registered and active in SAM.gov at bid opening.",
        "Questions must be emailed to the Contracting Officer by the date in the cover sheet. Answers are issued only by amendment.",
        "Bidders must hold the Florida mechanical and plumbing contractor licences needed for the work at the time of award.",
    ]:
        s += [P("&bull; " + t), Spacer(1, 3)]

    s += [P("CLAUSES INCORPORATED (selected; full text by reference)", H2)]
    clauses = [
        ("52.204-7", "System for Award Management"),
        ("52.214-7", "Late Submissions, Modifications, and Withdrawals of Bids"),
        ("52.217-5", "Evaluation of Options"),
        ("52.219-6", "Notice of Total Small Business Set-Aside"),
        ("52.219-14", "Limitations on Subcontracting"),
        ("52.222-6", "Construction Wage Rate Requirements"),
        ("52.228-1", "Bid Guarantee"),
        ("52.228-15", "Performance and Payment Bonds - Construction"),
        ("52.236-2", "Differing Site Conditions"),
        ("52.236-27", "Site Visit (Construction)"),
    ]
    s += [
        table([["Clause", "Title"]] + [list(x) for x in clauses], [1.2 * inch, 5.8 * inch]),
        P(
            "Clause numbers and titles are given for testing the compliance matrix; they are Not verified for this fictitious solicitation, and their current text is not reproduced here.",
            SMALL,
        ),
    ]

    s += [
        PageBreak(),
        P(f"ATTACHMENT J-1 - WAGE DETERMINATION {d.WAGE_DETERMINATION}, MODIFICATION 0", H1),
        P(
            "Building construction, Brevard County, Florida. Invented rates for software testing only.",
            SMALL,
        ),
        Spacer(1, 4),
    ]
    s += [
        table(
            [["Classification", "Base rate ($/hr)", "Fringe ($/hr)"]]
            + [[c, f"{b:.2f}", f"{f:.2f}"] for c, b, f in d.WAGE_RATES_MOD0],
            [3.6 * inch, 1.4 * inch, 1.4 * inch],
        )
    ]
    doc(OUT / "01_Solicitation_XX9999-27-B-0001.pdf", f"Solicitation {d.SOLICITATION}", s)


# ---------------------------------------------------------------- drawings
SCALE = inch * 3 / 32  # 3/32 in = 1 ft
OX, OY = 0.9 * inch, 2.6 * inch  # plan origin (building SW corner) on an 17x11 sheet


def xy(x_ft, y_ft):
    return OX + x_ft * SCALE, OY + y_ft * SCALE


def titleblock(c, sheet, title, rev="0", revnote=""):
    w, h = landscape(tabloid)
    c.setLineWidth(1.2)
    c.rect(0.4 * inch, 0.45 * inch, w - 0.8 * inch, h - 0.9 * inch)
    tbx = w - 3.6 * inch
    c.rect(tbx, 0.45 * inch, 3.2 * inch, 2.2 * inch)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(tbx + 0.1 * inch, 2.45 * inch, "FTRA - FICTITIOUS (TEST DATA)")
    c.setFont("Helvetica", 7.5)
    lines = [
        d.TITLE[:52],
        d.TITLE[52:],
        f"Solicitation {d.SOLICITATION}",
        f"Sheet title: {title}",
        "Scale: 3/32 in = 1 ft-0 in (unless noted)",
        f"Revision: {rev} {revnote}",
        "Designed by: Example Engineers (fictitious)",
    ]
    for i, ln in enumerate(lines):
        c.drawString(tbx + 0.1 * inch, 2.25 * inch - i * 0.17 * inch, ln)
    c.setFont("Helvetica-Bold", 26)
    c.drawString(tbx + 0.15 * inch, 0.6 * inch, sheet)
    banner(c, w, h, f"Drawing {sheet} rev {rev}")


def scalebar(c):
    x0, y0 = OX, 1.3 * inch
    c.setFont("Helvetica", 7)
    for i in range(5):
        c.setFillColor(colors.black if i % 2 == 0 else colors.white)
        c.rect(x0 + i * 10 * SCALE, y0, 10 * SCALE, 0.08 * inch, fill=1)
        c.setFillColor(colors.black)
        c.drawString(x0 + i * 10 * SCALE - 2, y0 - 0.14 * inch, str(i * 10))
    c.drawString(
        x0 + 50 * SCALE + 4,
        y0 - 0.14 * inch,
        "50 ft   GRAPHIC SCALE 3/32 in = 1 ft-0 in (check before measuring)",
    )


def plan_shell(c):
    c.setLineWidth(2)
    c.rect(*xy(0, 0), d.BUILDING_W * SCALE, d.BUILDING_D * SCALE)
    c.setLineWidth(0.8)
    c.line(*xy(0, 42), *xy(120, 42))
    c.setFont("Helvetica", 8)
    for i, lab in enumerate(d.LABS):
        if i:
            c.line(*xy(i * 20, 0), *xy(i * 20, 42))
        c.drawCentredString(*xy(i * 20 + 10, 36), f"LAB {lab}")
    c.drawString(*xy(2, 44.5), "CORRIDOR C100")
    # overall dimension
    c.setFont("Helvetica", 7)
    c.line(*xy(0, -4), *xy(120, -4))
    c.drawCentredString(*xy(60, -5.5), "120'-0\"")
    c.line(*xy(-4, 0), *xy(-4, 50))
    c.saveState()
    c.translate(*xy(-5.5, 25))
    c.rotate(90)
    c.drawCentredString(0, 0, "50'-0\"")
    c.restoreState()


def notes(c, items, x=None, y=None):
    w, h = landscape(tabloid)
    x = x or (w - 3.6 * inch)
    y = y or (h - 0.9 * inch)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(x, y, "NOTES")
    c.setFont("Helvetica", 7.5)
    yy = y - 0.18 * inch
    for n, t in enumerate(items, 1):
        words, line = t.split(), ""
        first = True
        for wd in words:
            if c.stringWidth(line + " " + wd, "Helvetica", 7.5) > 3.0 * inch:
                c.drawString(x, yy, (f"{n}. " if first else "    ") + line.strip())
                yy -= 0.14 * inch
                line, first = "", False
            line += " " + wd
        c.drawString(x, yy, (f"{n}. " if first else "    ") + line.strip())
        yy -= 0.2 * inch


def sheet_cover(c):
    titleblock(c, "G-001", "COVER SHEET AND DRAWING INDEX")
    c.setFont("Helvetica-Bold", 20)
    c.drawString(1 * inch, 9.4 * inch, "ANALYTICAL CHEMISTRY LABORATORY")
    c.drawString(1 * inch, 9.0 * inch, "HVAC AND LABORATORY UTILITIES RENOVATION - BUILDING 214")
    c.setFont("Helvetica", 11)
    c.drawString(
        1 * inch,
        8.6 * inch,
        f"Federal Test Research Agency (FICTITIOUS)  |  Solicitation {d.SOLICITATION}",
    )
    c.drawString(1 * inch, 8.35 * inch, d.SITE)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(1 * inch, 7.7 * inch, "DRAWING INDEX")
    c.setFont("Helvetica", 10)
    for i, (sh, t) in enumerate(
        [
            ("G-001", "Cover sheet and drawing index"),
            ("M-001", "Mechanical legend, abbreviations and general notes"),
            ("M-101", "HVAC floor and roof plan"),
            ("M-401", "Mechanical schedules"),
            ("P-101", "Plumbing and laboratory waste plan"),
            ("P-501", "Laboratory gas plan and details"),
        ]
    ):
        c.drawString(1.1 * inch, 7.4 * inch - i * 0.26 * inch, f"{sh}    {t}")
    c.showPage()


def sheet_legend(c):
    titleblock(c, "M-001", "LEGEND, ABBREVIATIONS AND GENERAL NOTES")
    c.setFont("Helvetica-Bold", 10)
    c.drawString(1 * inch, 9.6 * inch, "LEGEND")
    c.setFont("Helvetica", 9)
    items = [
        ("solid", "Supply duct (size shown, w x h in inches)"),
        ("dash", "Exhaust duct, 316 stainless steel (diameter shown)"),
        ("dot", "Laboratory gas main: N = nitrogen, CA = compressed air, V = vacuum"),
        ("cw", "Domestic cold water (CW)"),
        ("hw", "Domestic hot water (HW)"),
        ("aw", "Acid waste, polypropylene (AW)"),
    ]
    for i, (k, t) in enumerate(items):
        y = 9.3 * inch - i * 0.32 * inch
        c.setDash(
            []
            if k in ("solid", "cw")
            else [6, 3]
            if k in ("dash", "hw")
            else [1, 2]
            if k == "dot"
            else [8, 2, 2, 2]
        )
        c.line(1 * inch, y, 2 * inch, y)
        c.setDash([])
        c.drawString(2.2 * inch, y - 3, t)
    sym = [
        ("SV", "Supply airflow valve"),
        ("GEX", "General exhaust airflow valve"),
        ("HEX", "Fume hood exhaust airflow valve"),
        ("FH", "Fume hood (furnished by others, connected under this contract)"),
        ("LS", "Laboratory sink"),
        ("ESEW", "Emergency shower/eyewash"),
        ("OUT", "Laboratory gas outlet set (N2, CA, VAC)"),
    ]
    for i, (k, t) in enumerate(sym):
        y = 7.2 * inch - i * 0.3 * inch
        c.circle(1.2 * inch, y, 0.11 * inch)
        c.setFont("Helvetica", 6)
        c.drawCentredString(1.2 * inch, y - 2, k)
        c.setFont("Helvetica", 9)
        c.drawString(1.5 * inch, y - 3, f"{k} - {t}")
    notes(
        c,
        [
            "Verify all existing conditions before bidding; the building is occupied.",
            "Lengths shown are to centreline at the drawn scale. Risers from fume hoods to the roof are 14 LF each.",
            "Drops from corridor mains into each lab are 12 LF per gas service and 15 LF per supply branch.",
            "Acid waste branches are 18 LF each from sink to main.",
            "Coordinate all roof penetrations with the Contracting Officer's Representative.",
            "Remove and dispose of existing ductwork and piping shown dashed light (not drawn).",
        ],
        x=5 * inch,
        y=9.6 * inch,
    )
    c.showPage()


def sheet_m101(c, rev1: bool):
    titleblock(
        c,
        "M-101",
        "HVAC FLOOR AND ROOF PLAN",
        rev="1" if rev1 else "0",
        revnote="(Amendment 0001: adds FH-7, HEX-7, EF-3)" if rev1 else "",
    )
    plan_shell(c)
    c.setLineWidth(3)
    c.setStrokeColor(colors.HexColor("#1f4e9c"))
    c.line(*xy(5, 46), *xy(115, 46))
    c.setFont("Helvetica", 7)
    c.setFillColor(colors.HexColor("#1f4e9c"))
    c.drawString(*xy(40, 47.2), "24x16 SUPPLY MAIN (110 LF) FROM AHU-1 ON ROOF")
    c.setLineWidth(1.6)
    for i in range(6):
        x = i * 20 + 10
        c.line(*xy(x, 46), *xy(x, 31))
        c.drawString(*xy(x + 0.6, 39), "12x10")
        c.circle(*xy(x, 31), 0.09 * inch)
        c.drawString(*xy(x + 0.8, 30.5), f"SV-{i + 1}")
        c.drawString(*xy(x - 8.5, 24), f"GEX-{i + 1}")
        c.circle(*xy(x - 6, 25), 0.09 * inch)
    c.setStrokeColor(colors.HexColor("#9c1f1f"))
    c.setFillColor(colors.HexColor("#9c1f1f"))
    c.setDash([6, 3])
    c.setLineWidth(1.4)
    hoods = [(i * 20 + 10, 6) for i in range(6)]
    for i, (x, y) in enumerate(hoods):
        c.rect(*xy(x - 3, y - 2), 6 * SCALE, 3 * SCALE)
        c.drawString(*xy(x - 2.6, y - 4.2), f"FH-{i + 1}  HEX-{i + 1}")
        c.drawString(*xy(x + 3.4, y + 1.6), '10" SS RISER 14 LF TO ROOF')
    c.setDash([])
    c.setLineWidth(2.4)
    c.setDash([10, 4])
    c.line(*xy(0, 4), *xy(120, 4))
    c.setDash([])
    c.drawString(*xy(46, 1.2), '14" 316 SS EXHAUST MAIN ON ROOF (120 LF) TO EF-1 / EF-2 (N+1)')
    c.rect(*xy(121, 2), 5 * SCALE, 5 * SCALE)
    c.drawString(*xy(127, 3.5), "EF-1/EF-2")
    if rev1:
        c.setLineWidth(1.4)
        c.setDash([6, 3])
        c.rect(*xy(107, 14), 6 * SCALE, 3 * SCALE)
        c.drawString(*xy(104, 11.6), "FH-7  HEX-7 (ADDED)")
        c.line(*xy(113, 15.5), *xy(119, 15.5))
        c.setDash([])
        c.rect(*xy(121, 13), 5 * SCALE, 5 * SCALE)
        c.drawString(*xy(127, 14.5), "EF-3 (ADDED)")
        c.drawString(*xy(98, 18.5), '10" SS EXHAUST FH-7 TO EF-3: 30 LF TOTAL')
        c.setStrokeColor(colors.black)
        c.setFillColor(colors.black)
        c.setLineWidth(1)
        c.circle(*xy(110, 21), 3 * SCALE)  # revision cloud marker
        c.drawString(*xy(108.8, 20.5), "1")
    c.setStrokeColor(colors.black)
    c.setFillColor(colors.black)
    scalebar(c)
    notes(
        c,
        [
            "Supply branches: 12x10 galvanized, 15 LF each, from main to SV valve.",
            "Each fume hood: HEX valve and 10 in 316 SS riser, 14 LF each, to roof exhaust main.",
            "Exhaust main: 14 in 316 SS on roof supports, 120 LF.",
            "All airflow valves by one manufacturer; see M-401.",
        ]
        + (
            [
                "REV 1 (Amendment 0001): FH-7 in Lab 106 with HEX-7 and 30 LF 10 in SS duct to new EF-3."
            ]
            if rev1
            else []
        ),
        y=8.0 * inch,
    )
    c.showPage()


def sheet_m401(c, rev1: bool):
    titleblock(
        c,
        "M-401",
        "MECHANICAL SCHEDULES",
        rev="1" if rev1 else "0",
        revnote="(Amendment 0001: adds EF-3, HEX-7)" if rev1 else "",
    )
    c.setFont("Helvetica-Bold", 10)
    c.drawString(1 * inch, 9.7 * inch, "EQUIPMENT SCHEDULE")
    rows = [
        ["TAG", "DESCRIPTION", "CAPACITY", "ELECTRICAL", "NOTES"],
        [
            "AHU-1",
            "Air handling unit, 100% OA, roof",
            "6,000 cfm, 2 in ESP",
            "460V/3ph, 15 hp",
            "Energy recovery not required",
        ],
        ["EF-1", "Exhaust fan, high plume", "6,500 cfm", "460V/3ph, 10 hp", "N+1 with EF-2"],
        ["EF-2", "Exhaust fan, high plume", "6,500 cfm", "460V/3ph, 10 hp", "N+1 with EF-1"],
    ]
    if rev1:
        rows.append(
            [
                "EF-3",
                "Exhaust fan, high plume (ADDED REV 1)",
                "1,200 cfm",
                "460V/3ph, 3 hp",
                "Dedicated to FH-7",
            ]
        )
    y = 9.4 * inch
    for r in rows:
        for j, (txt, wd) in enumerate(zip(r, [0.8, 2.6, 1.5, 1.4, 2.4])):
            x = 1 * inch + sum([0.8, 2.6, 1.5, 1.4, 2.4][:j]) * inch
            c.rect(x, y - 0.06 * inch, wd * inch, 0.26 * inch)
            c.setFont("Helvetica-Bold" if r is rows[0] else "Helvetica", 8)
            c.drawString(x + 0.05 * inch, y + 0.02 * inch, txt)
        y -= 0.26 * inch
    c.setFont("Helvetica-Bold", 10)
    c.drawString(1 * inch, y - 0.4 * inch, "LABORATORY AIRFLOW VALVE SCHEDULE")
    c.setFont("Helvetica", 8.5)
    lines = [
        "SV-1 to SV-6: supply, 10 in, 150-900 cfm each",
        "GEX-1 to GEX-6: general exhaust, 10 in, 100-600 cfm each",
        "HEX-1 to HEX-6: fume hood exhaust, 10 in, 200-1,000 cfm each, constant volume at 100 fpm face velocity",
    ]
    if rev1:
        lines.append(
            "HEX-7 (ADDED REV 1): fume hood exhaust, 10 in, 200-1,000 cfm, serves FH-7, exhausts via EF-3"
        )
    for i, t in enumerate(lines):
        c.drawString(1.1 * inch, y - 0.7 * inch - i * 0.22 * inch, t)
    c.showPage()


def sheet_p101(c):
    titleblock(c, "P-101", "PLUMBING AND LABORATORY WASTE PLAN")
    plan_shell(c)
    c.setFont("Helvetica", 7)
    c.setLineWidth(1.4)
    c.setStrokeColor(colors.HexColor("#1f6f9c"))
    c.line(*xy(0, 48.5), *xy(120, 48.5))
    c.drawString(*xy(2, 49.1), '1" CW TYPE L (120 LF)')
    c.setDash([6, 3])
    c.line(*xy(0, 47), *xy(120, 47))
    c.setDash([])
    c.drawString(*xy(25, 47.6), '3/4" HW TYPE L (120 LF)')
    c.setStrokeColor(colors.HexColor("#6b3fa0"))
    c.setLineWidth(2.2)
    c.setDash([8, 2, 2, 2])
    c.line(*xy(0, 43.5), *xy(120, 43.5))
    c.setDash([])
    c.drawString(*xy(60, 44.1), '4" AW POLYPROPYLENE MAIN (120 LF) TO EXISTING NT-1')
    c.setLineWidth(1.2)
    for i in range(6):
        x = i * 20 + 4
        c.line(*xy(x, 43.5), *xy(x, 25.5))
        c.circle(*xy(x, 25), 0.09 * inch)
        c.drawString(*xy(x + 0.8, 24.5), f"LS-{i + 1}")
        c.drawString(*xy(x + 0.6, 34), '2" AW 18 LF')
        if i % 2 == 0:
            c.rect(*xy(i * 20 + 15, 2), 3 * SCALE, 3 * SCALE)
            c.drawString(*xy(i * 20 + 12.5, 6), f"ESEW-{i // 2 + 1}")
    c.setStrokeColor(colors.black)
    c.rect(*xy(121, 42), 4 * SCALE, 4 * SCALE)
    c.drawString(*xy(126, 43), "NT-1 (EXISTING; REPLACE UNDER OPTION 1)")
    scalebar(c)
    notes(
        c,
        [
            "Each lab sink LS-1 to LS-6 gets HW and CW and a 2 in AW branch of 18 LF.",
            "Emergency shower/eyewash ESEW-1 to ESEW-3 in Labs 101, 103 and 105, tempered water by others.",
            "Acid waste: polypropylene, fusion joints, to existing neutralization tank NT-1.",
        ],
        y=8.0 * inch,
    )
    c.showPage()


def sheet_p501(c):
    titleblock(c, "P-501", "LABORATORY GAS PLAN AND DETAILS")
    plan_shell(c)
    c.setFont("Helvetica", 7)
    c.setLineWidth(1.2)
    for k, (yy, lab) in enumerate([(49, "N2"), (47.5, "CA"), (46, "VAC")]):
        c.setDash([1, 2 + k])
        c.line(*xy(0, yy), *xy(120, yy))
        c.setDash([])
        c.drawString(*xy(8 + k * 36, yy + 0.3), f'3/4" {lab} TYPE K (120 LF MAIN)')
    for i in range(6):
        x = i * 20 + 16
        c.line(*xy(x, 46), *xy(x, 34))
        c.circle(*xy(x, 33.5), 0.09 * inch)
        c.drawString(*xy(x + 0.8, 33), "OUT (N2/CA/VAC)")
        c.drawString(*xy(x + 0.6, 40), "3 DROPS x 12 LF")
    scalebar(c)
    notes(
        c,
        [
            "Each lab: one outlet set (N2, CA, VAC) = 3 outlets; 18 outlets total.",
            "Drops: 12 LF per gas per lab. Totals per gas: 120 LF main + 72 LF drops = 192 LF.",
            "Nitrogen piping cleaned for oxygen service (see 22 63 00).",
            "Pressure test each system at 150 psig for 24 hours; vacuum system per 22 63 00.",
        ],
        y=8.0 * inch,
    )
    c.showPage()


def drawings() -> None:
    c = canvas.Canvas(str(OUT / "02_Drawings_Rev0.pdf"), pagesize=landscape(tabloid))
    c.setTitle("Drawings rev 0 (FICTITIOUS)")
    sheet_cover(c)
    sheet_legend(c)
    sheet_m101(c, False)
    sheet_m401(c, False)
    sheet_p101(c)
    sheet_p501(c)
    c.save()


# ---------------------------------------------------------------- specifications
SPECS = [
    (
        "01 11 00",
        "Summary of Work",
        [
            "Work covered: see Section C of the solicitation.",
            "Occupied building: labs released two at a time; 21-day maximum outage per lab.",
            "Contractor use of premises: staging in the east lot only.",
        ],
    ),
    (
        "01 33 00",
        "Submittal Procedures",
        [
            "Submit product data and shop drawings within 30 days after notice to proceed.",
            "Government review period: 14 calendar days.",
            "Submittal register required within 15 days after notice to proceed.",
        ],
    ),
    (
        "22 05 00",
        "Common Work Results for Plumbing",
        [
            "Pipe supports per MSS SP-58.",
            "Firestopping at rated walls.",
            "Pressure test domestic water at 125 psig for 2 hours.",
        ],
    ),
    (
        "22 11 16",
        "Domestic Water Piping",
        [
            "Copper tube Type L, ASTM B88, wrought copper fittings, lead-free solder.",
            "Disinfect before use.",
        ],
    ),
    (
        "22 66 00",
        "Chemical-Waste Systems for Laboratory Facilities",
        [
            "Polypropylene pipe and fittings, fusion joints.",
            "Connect to existing neutralization tank NT-1 unless Option 1 is exercised.",
            "Test with water to 10 ft head for 15 minutes.",
        ],
    ),
    (
        "22 63 00",
        "Gas Systems for Laboratory Facilities",
        [
            "Copper tube Type K, brazed joints with nitrogen purge.",
            "Nitrogen system cleaned for oxygen service per CGA G-4.1.",
            "Test at 150 psig for 24 hours; vacuum system to hold 24 in Hg for 1 hour.",
        ],
    ),
    (
        "23 05 00",
        "Common Work Results for HVAC",
        [
            "1.4 Power wiring: the mechanical contractor provides power wiring and disconnects for equipment it furnishes, by a licensed electrical subcontractor.",
            "Equipment nameplates and labels in English.",
        ],
    ),
    (
        "23 05 93",
        "Testing, Adjusting and Balancing for HVAC",
        [
            "Independent TAB agency (AABC or NEBB certified).",
            "Fume hood face velocity 100 fpm +/- 10 percent at 18 in sash; ASHRAE 110 as-installed test for each hood.",
        ],
    ),
    (
        "23 07 00",
        "HVAC Insulation",
        [
            "Supply duct: 2 in mineral fiber with FSK.",
            "Roof exhaust main: 2 in with aluminum jacket.",
            "Chilled and hot water piping: per table.",
        ],
    ),
    (
        "23 09 00",
        "Instrumentation and Control for HVAC",
        [
            "Direct digital controls integrated with the existing site BAS (open protocol).",
            "Sequences: occupied/unoccupied, hood sash interface, exhaust fan lead/lag with automatic changeover.",
            "Option 2: graphics and trend logs in the site BAS front end.",
        ],
    ),
    (
        "23 31 13",
        "Metal Ducts",
        [
            "Supply: galvanized steel, SMACNA 2 in w.g. class.",
            "Fume hood exhaust: 316 stainless steel, welded, round.",
        ],
    ),
    (
        "23 36 00",
        "Air Terminal Units (Laboratory Airflow Valves)",
        [
            "Venturi-type pressure-independent valves, one manufacturer.",
            "Response time under 1 second; factory characterized.",
        ],
    ),
    (
        "23 73 13",
        "Modular Indoor/Outdoor Central-Station Air-Handling Units",
        [
            "AHU-1: 6,000 cfm 100 percent outside air, double-wall, MERV 14 final filters.",
            "Factory start-up and owner training (4 hours).",
        ],
    ),
]


def specifications() -> None:
    s: list = [
        P("PROJECT SPECIFICATIONS - TABLE OF CONTENTS", H1),
        P(d.TITLE),
        Spacer(1, 6),
        table([["Section", "Title"]] + [[n, t] for n, t, _ in SPECS], [1.1 * inch, 5.9 * inch]),
        PageBreak(),
    ]
    for n, t, paras in SPECS:
        s += [P(f"SECTION {n} - {t.upper()}", H2)]
        s += [P(f"{i}. {x}") for i, x in enumerate(paras, 1)]
        s.append(Spacer(1, 8))
    s.append(
        P(
            "Specification text is abbreviated and invented for software testing. Standards are named for realism; their requirements are not reproduced here.",
            SMALL,
        )
    )
    doc(OUT / "03_Specifications.pdf", "Specifications", s)


# ---------------------------------------------------------------- amendments
def amendment(a: dict) -> None:
    s: list = [
        P(f"AMENDMENT OF SOLICITATION - SF 30 data, facsimile for testing", H1),
        table(
            [
                ["Item", "Entry"],
                ["2. Amendment number", a["no"]],
                ["3. Effective date", a["date"]],
                ["9A. Solicitation", d.SOLICITATION],
                ["Issued by", d.OFFICE],
                [
                    "11. Acknowledgment",
                    "Bidders must acknowledge this amendment before bid opening, by SF 30, by block 19 of the SF 1442, or by separate letter. Failure may make the bid nonresponsive.",
                ],
            ],
            [2.0 * inch, 5.0 * inch],
        ),
        P("14. Description of amendment", H2),
    ]
    s += [P(f"{i}. {x}") for i, x in enumerate(a["summary"], 1)]
    if a["no"] == "0001":
        s += [
            PageBreak(),
            P("PRE-BID SITE VISIT MINUTES - 2026-12-09", H2),
            P(
                "Attendance: Contracting Officer, COR, five bidders (names withheld). The building stays occupied; labs are released two at a time. Roof access by the east ladder only. Questions were to be emailed by 2026-12-15; answers follow."
            ),
            P("ANSWERS TO BIDDER QUESTIONS", H2),
            table(
                [["RFI", "Question", "Answer"]] + [list(r) for r in d.RFIS],
                [0.6 * inch, 3.0 * inch, 3.4 * inch],
            ),
        ]
    if a["no"] == "0002":
        s += [
            P(
                f"WAGE DETERMINATION {d.WAGE_DETERMINATION} - MODIFICATION 1 (changed rates only)",
                H2,
            ),
            table(
                [["Classification", "Base rate ($/hr)", "Fringe ($/hr)"]]
                + [[c_, f"{b:.2f}", f"{f:.2f}"] for c_, b, f in d.WAGE_MOD1_CHANGES],
                [3.6 * inch, 1.4 * inch, 1.4 * inch],
            ),
            P("SECTION 22 05 53 - IDENTIFICATION FOR PLUMBING PIPING AND EQUIPMENT (ADDED)", H2),
            P(
                "1. Brass valve tags on every laboratory gas valve. 2. Pipe labels with flow arrows every 20 ft and at each branch."
            ),
        ]
    doc(OUT / f"0{3 + int(a['no'])}_Amendment_{a['no']}.pdf", f"Amendment {a['no']}", s)
    if a["no"] == "0001":
        c = canvas.Canvas(
            str(OUT / "04a_Drawings_Amendment_0001_M-101_M-401_Rev1.pdf"),
            pagesize=landscape(tabloid),
        )
        c.setTitle("Drawings M-101 and M-401 rev 1 (FICTITIOUS)")
        sheet_m101(c, True)
        sheet_m401(c, True)
        c.save()


# ---------------------------------------------------------------- quotes
def quotes() -> None:
    qd = OUT / "quotes"
    qd.mkdir(exist_ok=True)
    for q in d.QUOTES:
        rows = [
            ["Item", "Entry"],
            [
                "Quote",
                q["id"] + (" (revised, received after Amendment 0001)" if q.get("late") else ""),
            ],
            ["From", q["firm"]],
            ["To", "Precision Mechanical Inc. - estimating"],
            ["Project", f"{d.TITLE} ({d.SOLICITATION})"],
            ["Package", f"{q['package']} ({q['kind'].lower()})"],
            ["Date", q["date"]],
            ["Valid for", "60 days"],
            ["Scope included", q["scope"]],
            ["Exclusions", q["excl"]],
            ["Base price", money(q["amount"])],
        ]
        if "option" in q:
            rows.append(["Option 2 (BAS graphics)", money(q["option"])])
        rows.append(["Acknowledged amendments", "0001" if q["date"] >= "2026-12-17" else "None"])
        doc(
            qd / f"{q['id']}.pdf",
            f"Quote {q['id']}",
            [
                P("QUOTATION (fictitious supplier, test data)", H1),
                table(rows, [1.8 * inch, 5.2 * inch]),
            ],
        )


# ---------------------------------------------------------------- award
def award(amount: str) -> None:
    ad = OUT / "award"
    ad.mkdir(exist_ok=True)
    s = [
        P("NOTICE OF AWARD (facsimile for testing)", H1),
        table(
            [
                ["Item", "Entry"],
                ["Contract number", "XX9999-27-C-0007 (fictitious)"],
                ["Solicitation", d.SOLICITATION],
                ["Awardee", "Precision Mechanical Inc., Cocoa, FL (test data; UEI TSTPMX000001)"],
                ["Award date", "2027-02-16"],
                [
                    "Items awarded",
                    "CLINs 0001-0004 (base and unit-price line). Options 0005 and 0006 not exercised at award; may be exercised within 120 days.",
                ],
                ["Award amount", amount],
                [
                    "Period of performance",
                    f"{d.PERFORMANCE_DAYS} calendar days after notice to proceed",
                ],
                [
                    "Bonds",
                    "Furnish SF 25 performance bond and SF 25A payment bond within 10 days of this notice",
                ],
                ["Contracting Officer", d.CONTRACTING_OFFICER],
            ],
            [1.8 * inch, 5.2 * inch],
        ),
    ]
    doc(ad / "Notice_of_Award_XX9999-27-C-0007.pdf", "Notice of Award", s)
    tab = [
        P("ABSTRACT OF BIDS (bid tab) - opened 2027-01-19 14:00 ET", H1),
        table(
            [
                ["Bidder", "Total evaluated bid", "Acknowledged 0001/0002", "Bid guarantee"],
                [
                    "Precision Mechanical Inc. (test data)",
                    "As submitted (see award amount)",
                    "Yes / Yes",
                    "Bid bond 20%",
                ],
                ["Bidder B (fictitious)", "$2,287,400.00", "Yes / Yes", "Bid bond 20%"],
                [
                    "Bidder C (fictitious)",
                    "$2,415,900.00",
                    "Yes / No",
                    "Bid bond 20% (nonresponsive: 0002 not acknowledged)",
                ],
            ],
            [2.2 * inch, 1.6 * inch, 1.4 * inch, 1.8 * inch],
        ),
    ]
    doc(ad / "Bid_Abstract_XX9999-27-B-0001.pdf", "Bid abstract", tab)


def facts() -> dict:
    return {
        "notice": d.FICTITIOUS,
        "solicitation": d.SOLICITATION,
        "title": d.TITLE,
        "agency": d.AGENCY,
        "office": d.OFFICE,
        "method": d.METHOD,
        "set_aside": d.SET_ASIDE,
        "naics": d.NAICS,
        "magnitude": d.MAGNITUDE,
        "issue_date": d.ISSUE_DATE,
        "bid_opening_original": d.BID_OPENING_ORIGINAL,
        "bid_opening": d.BID_OPENING,
        "time_zone": "America/New_York",
        "performance_days": d.PERFORMANCE_DAYS,
        "bid_guarantee": d.BID_GUARANTEE,
        "bid_schedule": d.BID_SCHEDULE,
        "takeoff": {
            k: [dict(zip(("system", "item", "qty", "unit", "sheet"), r)) for r in v]
            for k, v in d.TAKEOFF.items()
        },
        "wage_determination": d.WAGE_DETERMINATION,
        "wage_rates_mod0": [
            {"class": c, "base": str(b), "fringe": str(f)} for c, b, f in d.WAGE_RATES_MOD0
        ],
        "wage_mod1_changes": [
            {"class": c, "base": str(b), "fringe": str(f)} for c, b, f in d.WAGE_MOD1_CHANGES
        ],
        "quotes": [
            {k: (str(v) if isinstance(v, Decimal) else v) for k, v in q.items()} for q in d.QUOTES
        ],
        "amendments": d.AMENDMENTS,
        "rfis": [dict(zip(("id", "question", "answer"), r)) for r in d.RFIS],
        "documents": sorted(str(p.relative_to(OUT)) for p in OUT.rglob("*.pdf")),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--award-amount", default="$ (enter the total of CLINs 0001-0004 as submitted)")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    solicitation()
    drawings()
    specifications()
    for am in d.AMENDMENTS:
        amendment(am)
    quotes()
    award(a.award_amount)
    (ROOT / "example-bid.json").write_text(json.dumps(facts(), indent=2) + "\n")
    print("\n".join(facts()["documents"]))


if __name__ == "__main__":
    main()
