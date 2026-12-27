"""Makes the invented bid documents (PDF). Every page says it is fictitious. Nothing here copies a real solicitation."""
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib import colors
import io
ST = getSampleStyleSheet()
BANNER = "FICTITIOUS SAMPLE - VALIDATION TEST DATA - NOT A REAL PROCUREMENT DOCUMENT"


def pdf(title, parts):
    buf = io.BytesIO()
    def deco(c, d):
        c.setFont("Helvetica-Bold", 8); c.drawCentredString(306, 770, BANNER); c.drawCentredString(306, 24, f"{BANNER} - page {d.page}")
    s = [Paragraph(title, ST["Title"])]
    for p in parts:
        if isinstance(p, str): s.append(Paragraph(p, ST["Heading2"] if p.startswith("#") is False and p.isupper() else ST["BodyText"]))
        else:
            t = Table([[Paragraph(str(x), ST["BodyText"]) for x in r] for r in p], repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("VALIGN", (0, 0), (-1, -1), "TOP")])); s.append(t)
        s.append(Spacer(1, 6))
    SimpleDocTemplate(buf, pagesize=letter, topMargin=54, bottomMargin=48, invariant=1, title=title).build(s, onFirstPage=deco, onLaterPages=deco)
    return buf.getvalue()


def package(m):
    """name -> bytes for one master bid description."""
    no, out = m["no"], {}
    lines = [["Line", "Description", "Type", "Qty", "Unit"]] + [[l["line"], l["desc"], l["type"], l.get("owner_qty", "1"), l.get("unit", "LS")] for l in m["lines"]]
    out["01_Solicitation.pdf"] = pdf(f"Solicitation {no} - {m['name']}", ["SECTION A - NOTICE", f"Buyer: {m['owner']} (invented). Contract type: {m['contract_type']}. Selection: {m['selection']}.",
        "SECTION B - PRICE SCHEDULE", lines, "SECTION C - STATEMENT OF WORK", m["sow"], "PERFORMANCE SPECIFICATION", m["spec"], "DELIVERABLES", m["deliverables"],
        "SECTION I - CLAUSES", [["Clause", "Subject"]] + [[c, d] for c, d in m["clauses"]], "SECTION L - INSTRUCTIONS", [["Ref", "The offeror shall"]] + [[r["ref"], r["text"]] for r in m["reqs"]],
        "SECTION M - EVALUATION", f"Evaluated price: {m['eval_rule']}. Factors: {m['factors']}.", "SECTION K - REPRESENTATIONS", "Complete the SAM.gov representations and certifications (sample)."])
    out["02_Drawings_and_Schedules.pdf"] = pdf(f"{no} drawings and schedules (sample)", ["LINE QUANTITIES AND TAGS", [["Tag", "Description", "Quantity", "Unit"]] + [[i["key"], i["desc"], i["raw_qty"], i["unit"]] for i in m["items"]]])
    if m.get("amendment"): out["03_Amendment_0001.pdf"] = pdf(f"Amendment 0001 to solicitation {no}", ["AMENDMENT OF SOLICITATION", m["amendment"], "Acknowledge this amendment with the offer."])
    for q in m.get("quotes", []): out[f"Quote_{q['ref']}.pdf"] = pdf(f"Quotation {q['ref']} - {q['bidder']}", ["PRICE", f"Amount ${q['amount']} for {q['scope']}. Tax: {q['tax']}. Freight: {q['freight']}. Valid until {q['expires']}.", "Exclusions: " + q.get("out", "none")])
    out["10_Technical_Proposal.pdf"] = pdf(f"Technical proposal - {no}", ["APPROACH", "SAMPLE approach: " + m["sow"], "QUALITY PLAN", "SAMPLE inspection and test plan."])
    out["11_Management_Proposal.pdf"] = pdf(f"Management proposal - {no}", ["ORGANIZATION", "SAMPLE organization chart, key people and schedule."])
    out["12_Signed_Offer.pdf"] = pdf(f"Signed offer - {no}", ["OFFER", "SAMPLE signed offer page. No real signature."])
    out["20_Release_Evidence.pdf"] = pdf("Release evidence", ["CHECKS", "SAMPLE evidence for the release checks."])
    out["21_Submission_Receipt.pdf"] = pdf("Simulated submission receipt", ["RECEIPT", "SIMULATED. Nothing was sent to any buyer."])
    out["30_Notice.pdf"] = pdf(f"Notice of result - {no}", ["RESULT", "SAMPLE award or non-award notice."])
    out["31_Contract.pdf"] = pdf(f"Contract SAMPLE-K-{no}", ["CONTRACT", "SAMPLE contract terms, " + m["contract_type"]])
    out["40_Closeout.pdf"] = pdf("Closeout record", ["CLOSEOUT", "SAMPLE final payment, release of claims and acceptance."])
    return out
