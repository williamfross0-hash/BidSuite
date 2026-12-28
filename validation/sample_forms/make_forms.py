"""Original SAMPLE test forms (owner request 2026-12-28). Each is a fillable PDF that holds the kinds of information the common
licensed or owner-issued form of that purpose asks for, so the form mapper, fills and blank-field review can be tested.
They are NOT copies: no publisher's wording, layout, numbering or name is reproduced, and none may be used on a real bid.
The company replaces each with its own licensed or owner-issued form at deployment and maps that form once.
  uv run python validation/sample_forms/make_forms.py      (writes the PDFs beside this file)"""
from pathlib import Path
from weasyprint import HTML

T, S, C = "text", "sig", "check"
PARTY = lambda who: [(f"{who} legal name", T), (f"{who} address", T)]
SIGN = lambda who: [(f"{who} signer name and title", T), (f"{who} signature", S), (f"{who} date signed", T)]
PROJECT = [("Project name", T), ("Project location", T), ("Solicitation or project number", T), ("Owner name", T)]
FORMS = {  # file stem: (title, stands in for, sections of (heading, fields))
 "SAMPLE-T01_Bid_Bond": ("Bid bond", "a licensed or owner-issued bid bond form", [
    ("Parties", PARTY("Contractor (principal)") + PARTY("Surety") + PARTY("Owner (obligee)")),
    ("Bid", PROJECT + [("Bid due date", T), ("Bid amount", T), ("Bond amount (sum)", T), ("Bond amount (percent of bid)", T), ("Bond number", T)]),
    ("Execution: left blank by BidSuite", SIGN("Contractor") + SIGN("Surety") + [("Surety seal and power of attorney attached", C)])]),
 "SAMPLE-T02_Performance_Bond": ("Performance bond", "a licensed or owner-issued performance bond form", [
    ("Parties", PARTY("Contractor (principal)") + PARTY("Surety") + PARTY("Owner (obligee)")),
    ("Contract", PROJECT + [("Contract number", T), ("Contract date", T), ("Contract amount", T), ("Bond amount", T), ("Bond date", T), ("Bond number", T), ("Changes to this bond", T)]),
    ("Execution: left blank by BidSuite", SIGN("Contractor") + SIGN("Surety"))]),
 "SAMPLE-T03_Payment_Bond": ("Payment bond", "a licensed or owner-issued payment bond form", [
    ("Parties", PARTY("Contractor (principal)") + PARTY("Surety") + PARTY("Owner (obligee)")),
    ("Contract", PROJECT + [("Contract number", T), ("Contract date", T), ("Contract amount", T), ("Bond amount", T), ("Bond date", T), ("Bond number", T)]),
    ("Execution: left blank by BidSuite", SIGN("Contractor") + SIGN("Surety"))]),
 "SAMPLE-T04_Payment_Application": ("Application for payment", "a licensed or owner-issued payment application form", [
    ("Application", PROJECT + PARTY("Contractor") + [("Contract number", T), ("Contract date", T), ("Application number", T), ("Period to", T), ("Architect or engineer", T)]),
    ("Change order summary", [("Additions approved in earlier months", T), ("Deductions approved in earlier months", T), ("Additions approved this month", T), ("Deductions approved this month", T), ("Net change by change orders", T)]),
    ("Amounts", [("1 Original contract sum", T), ("2 Net change by change orders", T), ("3 Contract sum to date", T), ("4 Total completed and stored to date", T), ("5a Retainage on completed work (percent and amount)", T), ("5b Retainage on stored material (percent and amount)", T),
                 ("5 Total retainage", T), ("6 Total earned less retainage", T), ("7 Less earlier certificates for payment", T), ("8 Current payment due", T), ("9 Balance to finish including retainage", T)]),
    ("Certification: left blank by BidSuite", [("Contractor certifies the work and payments", C)] + SIGN("Contractor") + [("Notary", S), ("Amount certified", T)] + SIGN("Architect or engineer"))]),
 "SAMPLE-T05_Payment_Continuation_Sheet": ("Payment application continuation sheet", "a licensed or owner-issued schedule-of-values continuation sheet", [
    ("Header", [("Application number", T), ("Application date", T), ("Period to", T), ("Project number", T)]),
    ("Line 1", [(f"L1 {c}", T) for c in ("Item number", "Description of work", "Scheduled value", "Work completed, earlier applications", "Work completed, this period", "Materials stored now", "Total completed and stored to date", "Percent complete", "Balance to finish", "Retainage")]),
    ("Line 2", [(f"L2 {c}", T) for c in ("Item number", "Description of work", "Scheduled value", "Work completed, earlier applications", "Work completed, this period", "Materials stored now", "Total completed and stored to date", "Percent complete", "Balance to finish", "Retainage")]),
    ("Totals", [(f"Total {c}", T) for c in ("Scheduled value", "Work completed, earlier applications", "Work completed, this period", "Materials stored now", "Completed and stored to date", "Balance to finish", "Retainage")])]),
 "SAMPLE-T06_Contractor_Qualification_Statement": ("Contractor qualification statement", "a licensed or owner-issued contractor qualification form", [
    ("Organization", PARTY("Contractor") + [("Telephone", T), ("E-mail", T), ("Type of organization", T), ("Year founded", T), ("State of incorporation", T), ("Owners and officers", T), ("Federal tax ID on file (yes/no)", T), ("UEI", T), ("CAGE code", T)]),
    ("Licences and capability", [("Licence state, type and number", T), ("Trades self-performed", T), ("Largest contract completed", T), ("Work in progress (value)", T), ("Projects completed, last five years", T), ("References", T)]),
    ("Safety, claims and finance", [("Experience modification rate", T), ("Recordable incident rate", T), ("Claims or litigation, last five years", T), ("Failed to complete a contract (yes/no, explain)", T), ("Bonding company and agent", T), ("Bonding capacity, single", T), ("Bonding capacity, aggregate", T), ("Bank reference", T), ("Insurance carrier and limits", T)]),
    ("Certification: left blank by BidSuite", [("Statement is true and complete", C)] + SIGN("Contractor") + [("Notary", S)])]),
 "SAMPLE-T07_Change_Order": ("Change order", "a licensed or owner-issued change order form", [
    ("Change", PROJECT + PARTY("Contractor") + [("Contract number", T), ("Contract date", T), ("Change order number", T), ("Change order date", T), ("Description of the change", T)]),
    ("Amounts and time", [("Original contract sum", T), ("Net change by earlier change orders", T), ("Contract sum before this change", T), ("Amount of this change (add or deduct)", T), ("New contract sum", T), ("Contract time change (days)", T), ("New completion date", T)]),
    ("Agreement: left blank by BidSuite", SIGN("Contractor") + SIGN("Owner") + SIGN("Architect or engineer"))]),
 "SAMPLE-T08_Substantial_Completion": ("Certificate of substantial completion", "a licensed or owner-issued completion certificate", [
    ("Project", PROJECT + PARTY("Contractor") + [("Contract number", T), ("Contract date", T), ("Work or portion covered", T), ("Date of substantial completion", T), ("Warranty start date", T), ("Punch list attached", C), ("Cost estimate of punch list work", T), ("Days to finish the punch list", T), ("Who is responsible for security, utilities and insurance", T)]),
    ("Acceptance: left blank by BidSuite", SIGN("Architect or engineer") + SIGN("Contractor") + SIGN("Owner"))]),
 "SAMPLE-T09_Final_Payment_Affidavits": ("Affidavits for final payment and consent of surety", "licensed or owner-issued closeout affidavits and a surety consent", [
    ("Project", PROJECT + PARTY("Contractor") + PARTY("Surety") + [("Contract number", T), ("Contract date", T), ("Bond number", T)]),
    ("Statements: left blank by BidSuite", [("All debts and claims are paid except as listed", C), ("Exceptions listed", T), ("All liens are released except as listed", C), ("Lien exceptions listed", T), ("Surety consents to final payment", C)] + SIGN("Contractor") + [("Notary", S)] + SIGN("Surety"))]),
 "SAMPLE-T10_Certificate_of_Insurance": ("Certificate of insurance", "the insurance agent's certificate form (issued by the agent, never filled by BidSuite)", [
    ("Parties", [("Producer (agent) name and contact", T), ("Insured legal name", T), ("Insured address", T), ("Certificate holder name and address", T), ("Certificate number and date", T)]),
    ("Coverage", [(f"{k}: insurer, policy number, dates and limits", T) for k in ("General liability", "Automobile liability", "Umbrella or excess", "Workers compensation and employer liability", "Other (pollution, professional, builder's risk)")] + [("Additional insured", C), ("Waiver of subrogation", C), ("Description of operations, project and endorsements", T)]),
    ("Issued by the agent: left blank by BidSuite", SIGN("Authorized representative"))]),
 "SAMPLE-T11_State_Bid_Form": ("Public works bid form", "the bid or proposal form the public owner issues with each project", [
    ("Bidder", PARTY("Bidder") + [("Telephone", T), ("E-mail", T), ("Contractor licence number", T)]),
    ("Bid", PROJECT + [("Bid due date", T), ("Base bid in figures", T), ("Base bid in words", T), ("Alternate 1 (add or deduct)", T), ("Unit prices attached", C), ("Addenda received (numbers and dates)", T), ("Days the bid stays open", T), ("Days to complete", T), ("Bid security type and amount", T), ("Listed subcontractors", T)]),
    ("Certifications: left blank by BidSuite", [("Non-collusion statement", C), ("Other certifications the owner requires", C)] + SIGN("Bidder"))]),
 "SAMPLE-T12_Subcontract_Data_Sheet": ("Subcontract agreement data sheet", "the data page of a licensed or company subcontract form", [
    ("Parties", PARTY("Contractor") + PARTY("Subcontractor") + PROJECT + [("Prime contract number", T), ("Subcontract number", T), ("Subcontract date", T)]),
    ("Terms", [("Scope of the subcontract work", T), ("Subcontract sum", T), ("Unit prices and alternates", T), ("Start and completion dates", T), ("Retainage percent", T), ("Payment terms", T), ("Insurance limits required", T), ("Bonds required", T), ("Flow-down clauses attached", C)]),
    ("Agreement: left blank by BidSuite", SIGN("Contractor") + SIGN("Subcontractor"))]),
}
CSS = """@page { size: letter; margin: 14mm; @top-center { content: "SAMPLE TEST FORM – NOT FOR REAL USE"; font-weight: bold; font-size: 9pt; } @bottom-center { content: "Original BidSuite test form. Not a copy of any publisher's or owner's form."; font-size: 7.5pt; } }
body { font-family: "DejaVu Sans", sans-serif; font-size: 8.5pt; } h1 { font-size: 13pt; margin: 0; } h2 { font-size: 10pt; margin: 4mm 0 1mm; border-bottom: 0.5pt solid #000; }
p.note { font-size: 8pt; } div.f { display: flex; margin: 0.8mm 0; break-inside: avoid; } label { width: 78mm; } input { appearance: auto; flex: 1; height: 5.5mm; border: 0.5pt solid #666; } input[type=checkbox] { flex: none; width: 5mm; }"""


def html(stem, title, stands_for, sections):
    out = [f"<html><head><meta charset='utf-8'><title>{stem}</title><style>{CSS}</style></head><body><h1>SAMPLE {title}</h1>",
           f"<p class='note'>Test stand-in for {stands_for}. Replace it with the real form before any real bid.</p>"]
    for heading, fields in sections:
        out.append(f"<h2>{heading}</h2>")
        for name, kind in fields:
            box = f"<input type='checkbox' name='{name}'>" if kind == C else f"<input type='text' name='{name}' value=''>"
            out.append(f"<div class='f'><label>{name}</label>{box}</div>")
    return "".join(out) + "</body></html>"


if __name__ == "__main__":
    here = Path(__file__).parent
    for stem, (title, stands_for, sections) in FORMS.items():
        (here / f"{stem}.pdf").write_bytes(HTML(string=html(stem, title, stands_for, sections)).write_pdf(pdf_forms=True))
        print(stem)
