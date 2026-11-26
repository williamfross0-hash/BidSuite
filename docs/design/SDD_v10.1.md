# BidSuite Web – Software Design Document – Generic Edition

Nov 26, 2026 · v10.1, revision 25 (Generic Edition, derived from
revision 17)

BidSuite Web is a self-hosted, browser-based application for companies
that bid mechanical construction work, quote cleaning, testing and
fabrication services, or both. It replaces three chat prompts with one
system: Estimating (construction bids and service quotes), Takeoff and
Federal Purchasing, sharing one database and one permanent Item ID
chain. Each company installs its own instance on a barebones, current
Ubuntu Server LTS install (nothing else installed first; 4.2) with one
command that brings every dependency at a current, supported version,
and chooses at install which work types it performs and which security
profile it runs under (1A). Staff sign in from any browser as a User
(start and work bids to close) or an Administrator (run the system). AI
work goes through AI connectors the Administrator sets up, of ten
connector types (OpenAI, Azure OpenAI, Anthropic Claude, Google Gemini,
Groq, Meta, Hugging Face, a local LM Studio or Ollama server, or another
OpenAI-compatible service); every decision the prompts reserve for
people stays a human action.

## 1. Purpose, scope and status

**Status: DRAFT design for review, v10.1 (revision 25), Generic Edition.
Nothing is built or tested yet. The revision history below records what
each revision changed.**

Revision history:

| **Revision** | **Date**   | **Author**                                                       | **Summary**                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
|--------------|------------|------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 3            | 2026-11-23 | The design owner                                                 | Web redesign; superseded the Windows desktop design.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| 4 (v2)       | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Applies the BidSuite Design Verification Report (2026-11-24) findings C-1 to C-13 and I-1 to I-10 and most of its recommendations, using Products 1–4 and the Product 3 Word templates (Appendix A). Each changed section carries a REVISED (v2) note. Finding-by-finding detail, items still open and assumptions needing confirmation are in the companion change log, "BidSuite Web – Software Design Document v2 – Change Log.docx".                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| 5 (v3)       | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Adds Section 4D bid-time and company capture; aligns T1–T3, T8, T9, T11 and T12 to the Product 3 Word templates (7.4c) with per-bid composite keys; completes R-3 (7.3b), R-5 (7.5a), R-10 (7.4d), R-11 (7.4e) and R-15 (2.1 and Basis lines); adds the easy-to-miss checklist (8.4a), qualifications-only handling (7.3a) and 31 acceptance tests. Details and open decisions: "BidSuite Web – Software Design Document v3 – Change Log.docx".                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| 6 (v4)       | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Closes the 9.2a gap. Adds 9.2b: per-bid composite keys for every Purchasing record (packages, vendors, items, quotes, submittals and their history, item–submittal mapping, flowdowns, source citations, exceptions and their links); Sources defined as the T2 register; Exceptions linked to the T8 RFI by original ID; change rules for withdrawn, superseded and reopened records; tests AT-P6 to AT-P12. Also gives quote_level and level_adjustment per-bid keys (7.4). Details: "BidSuite Web – Software Design Document v4 – Change Log.docx".                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| 7 (v5)       | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Adds 7.4f scope assignment, trade packages and coverage (gate G-12, release check 15; closes scope-review findings F-1 to F-14) and 7.4g independent package estimates (ROM) and plug numbers (gate G-13, release check 16, AI task EST-15, worked example on WT-2). Adds 17 tests in 11.3 (AT-SC1 to AT-SC8, AT-ROM1 to AT-ROM9), company settings rows and extension register rows. Details: "BidSuite Web – Software Design Document v5 – Change Log.docx".                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| 8 (v6)       | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Adds 10.2a: every AI call is built from an in-code dynamic prompt template written for that one task and filled at run time with data collected during bid processing (worked example: takeoff). Adds pointer notes in 7.8, 8.1, 9.1 and 10.3, a row in the extensions register (2.1) and 10.2a to block B28. User-directed, 2026-11-24.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| 9 (v7)       | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Applies the 22 findings (F-01 to F-22) of "BidSuite Web – Contracting and Bid-Flow Design Review" (2026-11-24). Adds 7.4h state, local and commercial requirements; 7.5b cost proposals; 7.12 award and contract setup; 9.7 vendor qualification; 9.8 award record, release checklist and approval authority; 9.9 after-release records. Adds gates G-14 to G-16, release checks 17 and 18, the service-quote checklist T12-S, 22 acceptance tests and blocks B49 to B53. REVISED (v7) notes in 4A, 4D.3, 4D.4, 5.3, 5.6, 7.3, 7.3b, 7.4g, 7.8, 7.11, 9.1, 9.4 and 11.4. All v7 changes and their defaults were accepted by the design owner on 2026-11-24 (origin U). The IT/Security Lead designation is renamed Compliance Officer (the design owner, 2026-11-24).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| 10 (v7.1)    | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Labor rates: each bid starts with the labor rates in the company rate card and may change them for that bid only (4D.3, 7.5, test AT-C14). Blocks B15 and B20 are extended. Decided by the design owner on 2026-11-24 (origin U).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| 11 (v7.2)    | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Adds 7.3c: start a new bid by copying the reusable data of a past bid; every approval, gate, check and step status is reset so the new bid is processed from the beginning. Adds provenance CopiedFromBid (4D.2), tests AT-E14 to AT-E16, and extends blocks B17 and B26. Decided by the design owner on 2026-11-24 (origin U).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| 12 (v7.3)    | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Adds 7.9a: the Bid Raw Data Excel export with every template (T1–T12, T5-S) and the bid's other useful data, including the data for the common forms in 7.10. Adds test AT-E17 and extends block B26. Decided by the design owner on 2026-11-24 (origin U).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| 13 (v7.4)    | 2026-11-24 | AI-assisted revision for the design owner; to be reviewed        | Closes two build-plan gaps: adds blocks B54 (7.4f scope coverage), B55 (7.4g ROM and plugs) and B56 (AI task EST-15), and places B50 in Phase 2 and B51 in Phase 4 in both 11.4 and 12.4. B48 also runs AT-SC and AT-ROM. Decided by the design owner on 2026-11-24 (origin U).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| 14 (v7.5)    | 2026-11-25 | AI-assisted revision for the design owner; to be reviewed        | Adds a licensing register to 11.5 (items 5 to 17): component licences and the SBOM, offline-bundle notices, OpenAI terms, GitHub plan, GCC High licences, AIA, SAE AS9102, CSI MasterFormat, customer forms, Acumatica, state contractor licences, export-control licences and the interface font. Decided by the design owner on 2026-11-25 (origin U).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| 15 (v7.6)    | 2026-11-25 | AI-assisted revision for the design owner; to be reviewed        | Build-plan coverage (confirmed by the design owner, 2026-11-25). Adds blocks B57 to B64 for design sections and acceptance tests that no block covered (4D.2, 4D.4 to 4D.6, 7.3a, 7.4d, 7.4e, 7.5a, 5.6, 7.9 pages and outputs, 11.2, closeout, 8.4a and TKO-04), names the sections existing blocks must read (7.4b, 7.4c, 9.2a, 9.2b, 9.4, 10.3, 10.5, 11.6 and others), adds the T8 RFI log to B19 and gate G-9 to B27, has B48 run every 11.3 test family except AT-I and AT-W, and adds tests AT-E18 to AT-E23 for B62 and B63. No requirement text is changed. See the REVISED (v7.6) note in 11.4.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| 16 (v7.7)    | 2026-11-25 | AI-assisted revision for the design owner; to be reviewed        | Release signing method decided (4.5, 11.5 item 1): Sigstore cosign keyless signing in GitHub Actions, verified offline by the installer against the release workflow identity, the GitHub Actions issuer and a Sigstore trusted root file shipped with each release. Decided by the design owner on 2026-11-25 (origin U). Block B04 (image pull) now also reads 4.5 so it verifies signatures as specified. Public transparency-log entry still to be confirmed by the Compliance Officer.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| 17 (v7.8)    | 2026-11-25 | AI-assisted revision for the design owner; to be reviewed        | Closes the five design gaps found on 2026-11-25: the company-setup Generate with AI helper becomes AI task CFG-01 with a template, block B29 and test AT-E24 (7.2); no AI task starts by itself, offers replace automatic runs (7.8, block B28, AT-E25); PUR-01 to PUR-04 each have a defined job (9.1, block B46, AT-P20); SVC-01 is named in block B33, which now depends on B28 (7.11); and a budget rule says what happens at 80% and 100% of an AI budget (10.5, block B27, AT-E26). The 10.2a template list now includes EST-16, PUR-06 and CFG-01. Requested by the design owner on 2026-11-25 (origin U).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| Generic 2    | 2026-11-25 | AI-assisted generic edition for the design owner; to be reviewed | Generic Edition derived from revision 17 (v7.8), requested by the design owner on 2026-11-25 (origin U). Replaces the two source companies with settings: one install per company, work types chosen at install, business units from company settings, an Enclave or Standard security profile, and the source companies' content as an optional, labelled example pack (1A, 4B, 11.1). Adds tests AT-G1 to AT-G5 to blocks B05, B11, B14, B15 and B17. Every other function and flow is unchanged.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| 18 (v9)      | 2026-11-26 | AI-assisted revision for the design owner; to be reviewed        | Requested by the design owner on 2026-11-26 (origin U). Replaces the takeoff module with the functions of the standalone BidSuite Takeoff V1 app (8.0 to 8.8): intake defaults and waste factors, metric units, sheet-register rules, cross-sheet legends, schedule cross-check, takeoff aids, fourteen QA checks and checks on takeoff AI results. Replaces the single OpenAI endpoint with AI connectors for OpenAI, Azure OpenAI, Anthropic Claude, Google Gemini, Groq, Meta, Hugging Face, LM Studio, Ollama and other OpenAI-compatible services, with a CUI/ITAR mark in place of the CUI endpoint (10.0, 5.5). Adds Ask AI (10.6), the AI evaluation kit (10.7), tests AT-T11 to AT-T24 and AT-AI1 to AT-AI6, and blocks B65 to B69.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| 19 (v10)     | 2026-11-26 | AI-assisted revision for the design owner; to be reviewed        | Requested by the design owner on 2026-11-26 (origin U): apply every finding (DR-01 to DR-21) of the Contracting Design Review of v9. Adds size status, set-aside eligibility and the bid-time subcontracting plan (gate G-17); the limitations-on-subcontracting calculator (gate G-18); consent to subcontract, package and payment terms and the FASCSA screen (9.8 checks 12 to 15, 9.8a, release checks 19 to 21); contract changes after award and prime closeout (7.12a, 7.13); negotiated-proposal records and teaming (7.14); a threshold table by baseline and award date; CMMC level type; CAS and accounting-system checks; supplier quality and ratings (9.10); a purchasing-system criteria map (9.11); certified payroll review; at-risk purchases; and a retention clock from final payment. Adds AI tasks EST-17 and PUR-07, the Quality Reviewer designation, 25 tests and blocks B70 to B77 (Phase 6b).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| 20 (v10.1)   | 2026-11-26 | AI-assisted revision for the design owner; to be reviewed        | Decided by the design owner on 2026-11-26 (origin U): accept the defaults in "BidSuite Web – Open Questions and Assumptions" (Q1 to Q55 and the section 3 proposed defaults) and list them in a new Appendix B, Accepted defaults register, marking each as a Setting (changeable on Administration → Company settings → Defaults, logged) or a Design rule (changed by design revision). Record retention (Q33, PD-06) is set to 25 years by the design owner on 2026-11-26. Adds the Defaults page (4D.3), a Defaults sheet in Bid Raw Data (7.9a) and test AT-C16; block B15 is extended. Also requested by the design owner on 2026-11-26: the final application must install on a barebones, current Ubuntu Server LTS install (1, 2 item 2, 4, 4.1, 4.2, AT-I1, AT-I3, blocks B04 and B47). The 80% AI budget warning level is recorded as accepted in 2.1 and 10.5, matching Appendix B (PD-16). Alignment review the same day: Phase 6b is listed in 11.4; the copy-bid reset rule covers gates G-1 to G-18 (7.3c); the 10.2a template list includes EST-17 and PUR-07; "endpoint" wording in 10.1, 11.1 and AT-G1 now reads AI connector. Second alignment review the same day: version labels and history notes removed from the body text (history is kept in this table); the extensions-register rows that sat in this table moved back to 2.1; the T12 seed list (7.4c, Appendix A) gives all 21 checks in the Product 3 Word wording; open item 20 added (release checks 15 to 21 on a qualifications-only version, 7.3a.4); the 11.6 basis column and the wage-rate floor cite Appendix B; generic wording for state-law examples, server sizing and Entra ID licences; the process option Precision Clean renamed Critical Clean; the AI connectors counted as ten connector types; the field name cmmc_required used throughout. Also decided by the design owner on 2026-11-26: every accepted default except the build rules can be changed within the app on the Defaults page; defaults that protect a control are protected settings, changed only with a second person's approval (Appendix B, 4D.3, AT-C16). |
| 21 (v10.1)   | 2026-11-26 | AI-assisted revision for the design owner; to be reviewed        | Decided by the design owner on 2026-11-26 (origin U), after a flow validation of Commercial, State and local, Federal and Defense bids: every bid and service quote has a bid type, derived from its routing and confirmed by the Contracts Lead, that decides which checks, screens, forms and flowdown seeds apply (1A, 4B, 4D.4 A, 7.4 bid table, 7.11, 9.1); release check 6 (bid guarantee) applies to every bid whose solicitation requires one, and accepted default Q22 is changed to match (7.3a.4, 7.4c T12, Appendix A, Appendix B); post-award bonds on state and local work follow the contract and the state's bond law (7.12); a bid-type change reopens step 3 (7.3); interface standards are added as 11.2a with tests AT-UI1 to AT-UI4; end-to-end tests AT-E28 to AT-E30 cover the bid type, a state public bid and a defense subcontract; the pilot adds a bid-team task test on a SAMPLE bid of each bid type (11.4); blocks B17, B48 and B62 are extended.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| 22 (v10.1)   | 2026-11-26 | AI-assisted revision for the design owner; to be reviewed        | Requested by the design owner on 2026-11-26 (origin U): adds the form library package and its register of official forms, link-only and licence-required entries and original SAMPLE templates LT01 to LT20 (4C, 7.10, 2.1); 7.10 editions of the GSA forms and WH-347 are now read from the official files downloaded on 2026-11-26 (SF 24, SF 25, SF 25A, SF 25B, SF 28 and SF 1413 at REV. 10/2023; SF 33 at REV. 12/2022; OF 347 at REV. 2/2012; WH-347 Rev. January 2025).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| 23 (v10.1)   | 2026-11-26 | AI-assisted revision for the design owner; to be reviewed        | Decided by the design owner on 2026-11-26 (origin U): adds 7.9b with management reports A1 to A7 for the Bid Manager designation (bid log, win/loss with competitor results only from public award documents, deadline and workload calendar, bonding capacity, company expiring items, estimate-award-buyout variance, cost history from the company's own records) and bid-team reports B1 to B8 (bid summary, version comparison, quote coverage and outreach, addenda impact, labor hours, long-lead items, award handoff pack, bid record pack); Excel and PDF for every report; report schedules by email; bid effort tracking left out. Design choices (origin D): restricted CUI and export-controlled bids, the email attachment rule and the new record fields. Updates 4A, 7.9, 11.2, 2.1, tests AT-RP1 to AT-RP14 and blocks B22, B49, B53, B62, B63 and B70.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| 24 (v10.1)   | 2026-11-26 | AI-assisted revision for the design owner; to be reviewed        | Decided by the design owner on 2026-11-26 (origin U): adds 8.7a, manual takeoff entry in the program, with a line form and a grid, a dimension calculator that stores its formula, all five measurement methods (Scaled only on a sheet whose scale check passed) and a required source (a drawing sheet, or another document with a reason; lines with no drawing sheet capped at Medium confidence). Design choices (origin D): the calculator syntax and the grid save behaviour. Updates 8.0, 8.2, 8.7, 11.2, 2.1, tests AT-T25 to AT-T27 and block B39.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| 25 (v10.1)   | 2026-11-26 | AI-assisted revision for the design owner; to be reviewed        | Decided by the design owner on 2026-11-26 (origin U): adds AI assist tasks EST-18 to EST-24, TKO-05, TKO-06, PUR-08 and the Help assistant CHAT-02 with the proposed acceptors; program checks for addendum and duplicate detection, quote validity, double counts across packages and form fill review; supplier invitations and reminders sent by BidSuite once an estimator presses Send, with every sent message kept with its bid; and ease-of-use standards and learning aids, including a dark theme. Design choices (origin D): the check details, the attachment and reminder rules, the record fields and the interface details. Adds 7.8a, 7.9c, 8.3c, 10.6a, Phase 6c and blocks B78 to B83 (83 blocks), tests AT-E31 to AT-E40, AT-T28, AT-T29, AT-P29, AT-F3, AT-AI7 and AT-UI5 to AT-UI11, and updates 2.1, 4B, 7.8, 7.10, 8.0, 8.3a, 9.6, 10.2a, 11.2, 11.2a, 11.3, 11.4, 11.6 and 12.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |

**Source documents (all read in full):**
AI_Assisted_Construction_Estimating_Prompt_final.txt;
AI_Drawing_Takeoff_Prompt_final.txt;
Federal_Contract_Purchasing_and_Submittal_Master_Prompt_final.txt;
Construction_AI_Prompt_Suite_User_Guide_final.docx; the four Workflow
Design products, Estimating_Workflow_Product1_Process_Map.docx,
Estimating_Workflow_Product2_Routing_and_Operating.docx,
Estimating_Workflow_Product3_Takeoff_Estimate_Workbook.xlsx with
Estimating_Workflow_Product3_Templates_Word.docx, and
Estimating_Workflow_Product4_Workflow_Sample_Bids.docx (Appendix A); the
source company's website (Section 1A).

**How the request was read:**

1.  The Estimating prompt was run in Workflow Design mode first; its
    products are in the **Appendix A** (Products 1–4, listed there) and
    the estimating module (Section 7) is specified to code level from
    them.

2.  "Installed in one command" means one shell command on a barebones,
    current Ubuntu Server LTS install (defined in 4.2: minimized
    install, nothing added but updates) that installs every missing
    prerequisite and the container runtime, pulls signed application
    images and starts the service (Section 4).

3.  "Current and not deprecated" means every component is on a release
    line its maintainers still support, re-checked at every build and
    every update, with the install refusing a component past end of life
    (Section 4.3).

4.  Two sign-in roles, User and Administrator (Section 4A). The prompts'
    approval duties (Pricing Approver, Second Reviewer, Authorized
    Official and others) are designations an Administrator grants to
    Users, not extra login types.

5.  As many open items as possible become install-time settings or
    bid-start fields (Section 4B).

6.  All templates and reference documents ship in a read-only master
    library that users copy into a bid (Section 4C); every output is
    downloadable and any external document can be uploaded.

**In scope:** multi-user web use on a company network or VPN; PostgreSQL
database; uploads, generated documents and Excel exports; AI-assisted
extraction, comparison, drafting and checking through the connectors in
Section 10.

**Out of scope:** sending RFQs or any external message, submitting bids,
placing orders, signing, certifying, and web-searching restricted part
data; these remain human actions, as all three prompts require. Exposure
to the public internet is not a design goal; the server is meant to sit
inside the company network or CMMC enclave.

## 1A. Work types, company setup and example content (Generic Edition)

This Generic Edition describes the same program as the source design,
which was written for a group of two companies: a mechanical
construction contractor and a cleaning, testing and fabrication service
provider. Here those two companies become settings. Any company that
does one or both kinds of work installs its own instance, chooses the
work types it performs, and enters its own business units, locations,
rates and thresholds. Every function, flow, gate, template and
acceptance test of the source design is kept. The two kinds of work
price very differently, so the program has two estimating paths, a form
library matched to each, and takeoff assemblies built for mechanical
piping.

| Work type                                                                     | Example scope (from the source design's example companies)                                                                                                                                                                                                                                                                                                                                                                | Typical customers in the example                                                               | Design consequence                                                                                                                                                |
|-------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **Service quotes (a service provider)**                                       | Critical, oxygen and ultrasonic cleaning; passivation; mobile/field cleaning; additive-manufactured component cleaning; cryogenic/coldshock, pneumatic and hydrostatic (up to 30,000 psi in place) and bubble point testing; safety relief valve recertification (National Board VR); welding (ASME and AWS certified); abrasive blast and paint; fabrication and assembly; piping systems; packaged pump/equipment skids | Aerospace, defense, power generation, oil and gas, semiconductor and instrumentation customers | New service-quote path (7.11) for job-shop and field-service quotes; aerospace quality deliverables (9.6); forms SF 18 / SF 1449 and customer RFQ/PO forms (7.10) |
| **Construction bids (a construction contractor)**                             | Mechanical contracting: high-purity gas, process piping, cryogenic, HVAC and plumbing systems; equipment installation; design/build, GMP, FFP and T&M contracts; specialty construction (corrosion control, clean rooms, semiconductor)                                                                                                                                                                                   | Aerospace, industrial and business owners                                                      | Full Live Bid path (Sections 7.1–7.9); payment types already match the A2 pricing branches; mechanical takeoff assemblies (8.6); AIA forms for commercial work    |
| **Federal construction (a contractor or unit working on federal facilities)** | Projects on federal facilities                                                                                                                                                                                                                                                                                                                                                                                            | Federal facilities                                                                             | Federal construction forms SF 1442, SF 24/25/25A, SF 30, SF 1413, WH-347 (7.10); Davis-Bacon labor costing                                                        |

Not known until the company enters them at install or bid start, so
marked Unknown in the program: whether each unit bids as prime or
subcontractor on a given job, bonding capacity, specific cleaning and
test specifications quoted to, and dollar approval thresholds.

Generic Edition rules (requested 2026-11-25; origin U, see 2.1):

- **One install per company:** each adopting company runs its own
  instance with its own database, files, Administrators, company
  settings and backups; no bid data is shared between instances. A
  company that does both kinds of work enables both work types on one
  instance. Two related companies that each run an instance exchange a
  service quote as a supplier quote (8.6).

- **Work types:** the installer turns on construction bids, service
  quotes, or both (4B). A work type that is off hides its bid-start
  choice, its templates (for service quotes, T5-S and T12-S), its AI
  tasks and its forms; its tables still exist so it can be turned on
  later by an Administrator, with an audit entry. Test AT-G2.

- **Business units:** units, locations and Item ID prefixes come from
  company settings (4B, 4D.3). No unit code is built into the program;
  every business_unit column references the business_unit table. Test
  AT-G3.

- **Bid types:** every bid and service quote, of either work type, has
  one bid type: Commercial, State and local, Federal or Defense. It is
  derived from the routing answers and confirmed by the Contracts Lead
  (4D.4 A). The bid type decides which checks, screens, forms, templates
  and flowdown seeds apply; the bid pages show the rest under "Not
  applicable to this bid" (11.2a). Test AT-E28.

- **Security profile:** chosen at install (4B, 11.1). Enclave profile:
  the instance sits inside a CMMC Level 2 boundary, may store and
  process CUI and FCI, and enforces the 11.1 account controls; this is
  the source design's deployment, in a GCC High enclave. Standard
  profile: a commercial setup on which CUI and FCI are not allowed, with
  sign-in through any OpenID Connect provider or local accounts. Where
  this document mentions GCC High, an enclave, Entra ID or the CMMC
  boundary, that text applies to the Enclave profile; 11.1 gives the
  Standard-profile rules. Tests AT-G1 and AT-G5.

- **Example content pack:** the source design's company-specific content
  ships as an optional pack the installer may load or skip: the example
  service catalog and process list (7.11), the mechanical piping takeoff
  assemblies (8.6), the example business units, and the sample bids in
  Appendix A (WT-1 to WT-3). Loaded items are labelled EXAMPLE, and the
  company edits or replaces them. Test AT-G4.

- **Terms used in this edition:** "the contractor" is a company or unit
  doing construction bids, "the service provider" is one doing service
  quotes, and "the company" is the company that runs the instance.
  Decisions marked "decided by the design owner" were made for the
  source design; each adopting company confirms or changes them at
  install, and they stay Not verified for that company until it does.

- **Sources:** facts in the example pack and in the table above come
  from the source company's website, read on 2026-11-23. They describe
  the example companies, not any adopting company.

## 2. Source traceability

Every program feature traces to a prompt section; the build team must
not add behavior that contradicts these sources.

| Source (prompt § / guide §)                          | Requirement                                                                                                                                                  | Program component                                                                                            |
|------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------|
| Estimating §1, Guide §3                              | Workflow Design mode builds reusable process and templates; company context optional                                                                         | Install wizard and Administrator Company settings (4B)                                                       |
| Estimating §1, §5; Guide §4, §6                      | Live Bid for one opportunity; one prioritized missing-input list                                                                                             | Bid-start wizard, bid workspace and Missing Inputs panel                                                     |
| Estimating §2                                        | Four-question routing; pricing branches                                                                                                                      | Routing record + Pricing Strategy classes (Section 7.5)                                                      |
| Estimating §3 steps 1–10                             | Input, AI work, human role, output, acceptance test, failure action per step                                                                                 | Step Engine (Section 7.3)                                                                                    |
| Estimating §4                                        | Unknown / Not verified; never invent; never zero; independent pricing; ethics                                                                                | Rules Engine (Section 5)                                                                                     |
| Estimating §5                                        | HOLD, READY FOR AUTHORIZED SUBMISSION, SUBMITTED, AWARDED, NOT AWARDED, WITHDRAWN; material test                                                             | Bid status machine (Section 5.3)                                                                             |
| Takeoff §1                                           | One consolidated intake list with defaults                                                                                                                   | Takeoff Intake dialog                                                                                        |
| Takeoff §2                                           | Sheet register, vector vs raster, scale check, precedence                                                                                                    | PDF Analyzer + Sheet Register (Section 8)                                                                    |
| Takeoff §3                                           | Line fields, quantity types, assemblies, formulas, no double counting                                                                                        | Takeoff Detail grid + measurement tools                                                                      |
| Takeoff §4–§6                                        | QA checks; 7-sheet workbook; READY FOR QUOTING vs DRAFT                                                                                                      | QA runner + Takeoff Excel exporter                                                                           |
| Takeoff §7; Purchasing §2A, §3; Estimating §3 step 4 | Permanent Item IDs, -EST and -PUR suffixes, never renumber                                                                                                   | Item ID service (Section 6)                                                                                  |
| Purchasing §1                                        | Initial Build, Update and Source, staging, checkpoint                                                                                                        | Purchasing mode selector                                                                                     |
| Purchasing §5–§12                                    | 8 worksheets, control block, Search_Mode, 3 quote slots, submittals, flowdowns                                                                               | Purchasing module (Section 9)                                                                                |
| Purchasing §13                                       | Preserve user edits on reupload                                                                                                                              | Agent Baseline + edit-diff service                                                                           |
| Products 1–4 (Appendix A)                            | Workflow Design outputs: process map, routing and pricing branches, operating table and reopen rules, templates T1–T12 and T5-S, workflow tests WT-1 to WT-3 | Bid Map, bid_routing and pricing strategies, StepDefinition seed and reopen_rule, 7.4 schema, AT-E1 to AT-E4 |
| All three; Guide §2                                  | Data-approval check before upload; never classified; CUI search restriction                                                                                  | Data-Handling Gate (Section 5.5)                                                                             |
| Guide §8                                             | Human-only decisions                                                                                                                                         | Approval records with named official and evidence                                                            |
| Estimating §5; Purchasing §1                         | Checkpoint summary                                                                                                                                           | "Export checkpoint" report (no chat needed: state persists in the database)                                  |

### 2.1 Extensions register (R-15)

*This register lists every design element with no basis in the source
documents and its origin. Affected sections carry a "Basis:" line
pointing here.*

**Mechanism:**

- **Every design element not traceable to the eight source documents or
  the Product 3 Word set is listed in the register below with its origin
  class.**

- **Per-section tag.** The first paragraph of each such section gets one
  plain line: "**Basis:** Extension – \<origin\> (not in source
  documents)." Sections that are partly sourced get "**Basis:** Partly
  sourced – \<source\>; extension – \<part\>."

- **Origin classes:**

  - **U:** user-directed. The design records a user decision, for
    example "decided 2026-11-23".

  - **W:** company website (the source company's website).

  - **D:** design choice made by the author.

  - **P: proposed default, which the company accepts or changes.**

**Extensions register:**

| **Feature**                                                                                                                                                                                                                   | **Section**                              | **Origin**              | **Note**                                                                                                                                                            |
|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------|-------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Self-hosted web app, one-command install, offline bundle                                                                                                                                                                      | 1, 4.2                                   | U                       | The user's request as read in §1                                                                                                                                    |
| Dependency currency, end-of-life refusal, signed manifest                                                                                                                                                                     | 4.1, 4.3                                 | U                       | Version lines Not verified (C-13)                                                                                                                                   |
| GitHub hosting, direct pull from enclave                                                                                                                                                                                      | 4.5                                      | U                       | Decided 2026-11-23                                                                                                                                                  |
| Per-task dynamic prompt templates for all AI calls                                                                                                                                                                            | 10.2a                                    | U                       | Decided 2026-11-24                                                                                                                                                  |
| CFG-01 task; AI task start rule; AI budget rule; PUR-01 to PUR-04 split                                                                                                                                                       | 7.2, 7.8, 9.1, 10.5                      | U, requested 2026-11-25 | The 80% warning level was proposed here and accepted on 2026-11-26 (Appendix B, PD-16)                                                                              |
| Award and contract setup, gate G-14                                                                                                                                                                                           | 7.12                                     | U, accepted 2026-11-24  | Review finding F-01                                                                                                                                                 |
| Purchasing for every award; module renamed Purchasing                                                                                                                                                                         | 4A, 9.1                                  | U, accepted 2026-11-24  | F-02                                                                                                                                                                |
| Cost proposals and data-certification gate, gate G-16                                                                                                                                                                         | 7.5b                                     | U, accepted 2026-11-24  | F-05; requirement and thresholds via regulatory check                                                                                                               |
| State, local and commercial requirements; release check 18                                                                                                                                                                    | 7.4h                                     | U, accepted 2026-11-24  | F-09, F-18                                                                                                                                                          |
| Vendor and subcontractor qualification                                                                                                                                                                                        | 9.7                                      | U, accepted 2026-11-24  | F-04                                                                                                                                                                |
| Award record, PO/subcontract release checklist, approval authority, gate G-15                                                                                                                                                 | 9.8                                      | U, accepted 2026-11-24  | F-03, F-10, F-13, F-14, F-21                                                                                                                                        |
| After-release records and ERP boundary                                                                                                                                                                                        | 9.9                                      | U, accepted 2026-11-24  | F-15                                                                                                                                                                |
| Preliminary scope map; late-addendum escalation                                                                                                                                                                               | 7.3b, 7.3                                | U, accepted 2026-11-24  | F-06, F-07                                                                                                                                                          |
| Regulation baseline; thresholds before production                                                                                                                                                                             | 4D.4 D, 4D.3                             | U, accepted 2026-11-24  | F-08, F-20                                                                                                                                                          |
| Release check 17; T12-S; cyber-eligibility and supply-chain screens; subcontracting-plan report                                                                                                                               | 5.6, 7.11, 9.4                           | U, accepted 2026-11-24  | F-10, F-11, F-12, F-17, F-22                                                                                                                                        |
| ROM classes mapped to a recognized estimate classification                                                                                                                                                                    | 7.4g                                     | U, accepted 2026-11-24  | F-19                                                                                                                                                                |
| Bid labor rates start from the company rate card and may be changed per bid                                                                                                                                                   | 4D.3, 7.5                                | U, decided 2026-11-24   | User request, 2026-11-24                                                                                                                                            |
| Start a new bid from a past bid, with all progress reset                                                                                                                                                                      | 7.3c, 4D.2                               | U, decided 2026-11-24   | User request, 2026-11-24                                                                                                                                            |
| Bid Raw Data Excel export                                                                                                                                                                                                     | 7.9a                                     | U, decided 2026-11-24   | User request, 2026-11-24                                                                                                                                            |
| Two roles (User / Administrator) with designations                                                                                                                                                                            | 4A                                       | U; designations sourced | Designations from Product 2 §C and Guide §8                                                                                                                         |
| SSO with Entra ID GCC High, break-glass accounts                                                                                                                                                                              | 11.1                                     | U                       | —                                                                                                                                                                   |
| One instance per company, each in its own GCC High enclave                                                                                                                                                                    | 11.1                                     | U; partly sourced       | Product 4 WT-2 refers to "the GCC High enclave instance"                                                                                                            |
| Generic Edition: work types, business units from settings, security profile, example content pack                                                                                                                             | 1A, 4B, 11.1                             | U (2026-11-25)          | Not in source documents; generalizes the two-company deployment                                                                                                     |
| 48-block AI build plan                                                                                                                                                                                                        | 12                                       | D                       | —                                                                                                                                                                   |
| Service-quote path                                                                                                                                                                                                            | 7.11                                     | Partly sourced          | Products 1, 2, 3 (T5-S); cost-element structure is D                                                                                                                |
| Cleaning trials                                                                                                                                                                                                               | 7.11 step 5                              | W                       | the source company's website                                                                                                                                        |
| Mechanical piping takeoff assemblies                                                                                                                                                                                          | 8.6                                      | W + D                   | Product 3 T4 piping columns support the line fields only                                                                                                            |
| Hand takeoff in Excel round trip                                                                                                                                                                                              | 8.7                                      | Partly sourced          | Product 1 step 4, Product 2 step 4; mechanism D                                                                                                                     |
| Forms beyond sources: SF 25/25A/25B, SF 28, SF 33, OF 347, SF 1413, WH-347, DD 1423, WAWF/DD 250, AS9102                                                                                                                      | 7.10, 9.6                                | D / W                   | Sources name SF 1442, SF 24, SF 30, SF 1449, SF 18 and AIA forms; GSA form and WH-347 editions are read from the official files (7.10); other editions Not verified |
| Aerospace deliverables (CDRL, FAI, certificates)                                                                                                                                                                              | 9.6                                      | W + D                   | —                                                                                                                                                                   |
| Form mapper for customer PDFs                                                                                                                                                                                                 | 4C, 7.10                                 | D                       | —                                                                                                                                                                   |
| Form library package and register; original SAMPLE templates LT01 to LT20                                                                                                                                                     | 4C, 7.10                                 | U                       | —                                                                                                                                                                   |
| Bid team and management reports A1 to A7 and B1 to B8, report schedules and email                                                                                                                                             | 7.9b                                     | U / D                   | Restricted-bid rule, email attachment rule and record fields are design choices                                                                                     |
| Manual takeoff entry: line form, grid and dimension calculator                                                                                                                                                                | 8.7a                                     | U / D                   | Calculator syntax and grid save behaviour are design choices                                                                                                        |
| AI assist tasks EST-18 to EST-24, TKO-05, TKO-06, PUR-08 and the Help assistant CHAT-02                                                                                                                                       | 7.8, 8.3c, 9.6, 10.6a                    | U / D                   | Acceptors proposed and accepted by the design owner; the 1/2-inch distance in 8.3c is a design choice                                                               |
| Program checks: addendum and duplicate detection, quote validity, double counts across packages, form fill review                                                                                                             | 7.8a, 8.3a, 7.10                         | U / D                   | Check details are design choices                                                                                                                                    |
| Supplier invitations and reminders sent by BidSuite, with every sent message kept with its bid                                                                                                                                | 7.9c                                     | U / D                   | Attachment rule, reminder rules and record fields are design choices                                                                                                |
| Ease of use and learning: search, what changed, hold help, grid views, autosave and undo, split view, layout, visual system, light and dark themes, notification digest, practice bids, tips, walkthroughs, usability measure | 11.2, 11.2a, 11.6                        | U / D                   | Interface details are design choices                                                                                                                                |
| ERP export (Acumatica or CSV)                                                                                                                                                                                                 | 4B, 11.1                                 | U                       | —                                                                                                                                                                   |
| Competitor-name flag in leveling notes                                                                                                                                                                                        | 5.6                                      | D                       | Supports Estimating §4 ethics rule, but the mechanism is not in sources                                                                                             |
| Candidates for a CUI/ITAR-marked connector (Azure Government, OpenAI FedRAMP, local server)                                                                                                                                   | 10.0                                     | D                       | Not verified (C-13)                                                                                                                                                 |
| uuid bid keys + bid_no                                                                                                                                                                                                        | 6.2, 7.4                                 | D                       | C-4 fix                                                                                                                                                             |
| Data-approval precedence (most restrictive wins)                                                                                                                                                                              | 5.5                                      | D                       | I-9                                                                                                                                                                 |
| Raster confidence cap                                                                                                                                                                                                         | 8.2                                      | D                       | C-12                                                                                                                                                                |
| AT-S6 allowed difference categories                                                                                                                                                                                           | 7.3                                      | D                       | Needs user confirmation (A-3)                                                                                                                                       |
| NFR targets (RPO/RTO, performance, WCAG 2.2 AA, notification intervals, concurrency)                                                                                                                                          | 11.6                                     | P                       | —                                                                                                                                                                   |
| Threshold-override approval by Bid Manager                                                                                                                                                                                    | 4D.2                                     | P                       | —                                                                                                                                                                   |
| T9/T11/T12 version_id, T11 is_price_item, checked-by ≠ prepared-by, T12 na_reason, T2 marking NOT NULL                                                                                                                        | 7.4, 6.1                                 | P                       | 7.4c                                                                                                                                                                |
| Step start gate on the scope map (7.3b)                                                                                                                                                                                       | 7.3                                      | D                       | Reconciles Products 1 and 2                                                                                                                                         |
| Historical-cost benchmark tolerance                                                                                                                                                                                           | 7.4e                                     | P                       | —                                                                                                                                                                   |
| ROM classes R1–R3, accuracy bands, quote-vs-ROM flags, plug rules, release check 16                                                                                                                                           | 7.4g                                     | P                       | No ROM, plug or estimate-class concept in the sources; built on Estimating §3.5, §3.7, §4 and Purchasing §9                                                         |
| Scope assignment performers, gate G-12, release check 15                                                                                                                                                                      | 7.4f                                     | P                       | Built on Estimating §3.4, §3.5, §3.8 and Purchasing §2A, §3                                                                                                         |
| AI connectors of ten connector types; CUI/ITAR mark; local LM Studio and Ollama servers                                                                                                                                       | 10.0, 5.5                                | U, decided 2026-11-26   | User request, 2026-11-26; request shapes Not verified until Test connection                                                                                         |
| Takeoff functions of the standalone BidSuite Takeoff V1 app (intake defaults, waste factors, metric units, takeoff aids, expanded QA, AI result checks)                                                                       | 8.0 to 8.4b                              | U, decided 2026-11-26   | Built and tested in the standalone app, 2026-11-25 and 2026-11-26                                                                                                   |
| Ask AI chat (CHAT-01) and AI evaluation kit                                                                                                                                                                                   | 10.6, 10.7                               | U, decided 2026-11-26   | User requests for the standalone app, 2026-11-25                                                                                                                    |
| Cross-bid import of a standalone-app workbook                                                                                                                                                                                 | 8.7                                      | P                       | Proposed; needs user confirmation                                                                                                                                   |
| Size status by NAICS, certifications, set-aside eligibility, subcontracting plan at bid; gate G-17; checks 19 and 20                                                                                                          | 4D.3, 4D.4 A, 4D.5                       | U, decided 2026-11-26   | Design review of v9, DR-01                                                                                                                                          |
| Limitations-on-subcontracting calculator; gate G-18; 9.8 check 13                                                                                                                                                             | 7.4f, 9.8                                | U, decided 2026-11-26   | Design review of v9, DR-02                                                                                                                                          |
| Consent to subcontract, package and payment terms, FASCSA screen; 9.8 checks 12, 14 and 15; check 21                                                                                                                          | 9.4, 9.8, 9.8a                           | U, decided 2026-11-26   | Design review of v9, DR-03, DR-08, DR-11, DR-12                                                                                                                     |
| Contract changes after award and prime closeout                                                                                                                                                                               | 7.12a, 7.13                              | U, decided 2026-11-26   | Design review of v9, DR-04, DR-20                                                                                                                                   |
| Retention clock from final payment; legal hold                                                                                                                                                                                | 11.6                                     | U, decided 2026-11-26   | Design review of v9, DR-05; FAR 4.703                                                                                                                               |
| Threshold table by baseline and award date; form citations by baseline                                                                                                                                                        | 4D.4 D, 7.10                             | U, decided 2026-11-26   | Design review of v9, DR-06                                                                                                                                          |
| CMMC level type, UIDs and affirmation dates                                                                                                                                                                                   | 4D.4 E                                   | U, decided 2026-11-26   | Design review of v9, DR-07                                                                                                                                          |
| Supplier quality, NCR, quarantine, supplier rating; Quality Reviewer designation                                                                                                                                              | 9.10, 4A                                 | U, decided 2026-11-26   | Design review of v9, DR-09                                                                                                                                          |
| Purchasing-system criteria map and report pack                                                                                                                                                                                | 9.11                                     | U, decided 2026-11-26   | Design review of v9, DR-10                                                                                                                                          |
| Past performance, proposal review stages, discussion log, teaming records                                                                                                                                                     | 7.14                                     | U, decided 2026-11-26   | Design review of v9, DR-13, DR-15                                                                                                                                   |
| CAS, accounting-system and data-threshold checks on cost proposals                                                                                                                                                            | 7.5b                                     | U, decided 2026-11-26   | Design review of v9, DR-14                                                                                                                                          |
| Bid-guarantee rule computed from the solicitation; certified payroll review; Ethics concern in Purchasing; required SAM.gov re-check setting; at-risk purchases                                                               | Appendix A, 9.9, 5.6, 4D.3, 9.1          | U, decided 2026-11-26   | Design review of v9, DR-16 to DR-19, DR-21                                                                                                                          |
| Accepted defaults register and Defaults page                                                                                                                                                                                  | Appendix B, 4D.3, 7.9a                   | U, decided 2026-11-26   | Open Questions and Assumptions questionnaire, sections 2 and 3                                                                                                      |
| Bid type (Commercial, State and local, Federal, Defense) and its derivation                                                                                                                                                   | 1A, 4D.4 A, 7.3, 7.11, 9.1               | U, decided 2026-11-26   | Flow validation of the four bid types                                                                                                                               |
| Release check 6 on every bid whose solicitation requires a bid guarantee (Q22 changed)                                                                                                                                        | 7.4c T12, 7.3a.4, Appendix A, Appendix B | U, decided 2026-11-26   | Flow validation of the four bid types                                                                                                                               |
| Interface standards (plain labels, status in words, one next action, Not applicable group)                                                                                                                                    | 11.2a                                    | U, decided 2026-11-26   | Flow validation of the four bid types                                                                                                                               |

**Placement:** a tag line in each listed section. The register is the
single list. Each tag points to it rather than repeating the note.

## 3. Architecture

<img src="media/image1.png" style="width:6in;height:3.5in"
alt="BidSuite Web runtime · 5 containers on one Ubuntu host" />

BidSuite Web runtime · 5 containers on one Ubuntu host

Every request enters through the Caddy proxy; the web and worker
containers share the same rules engine and database, so the Estimating,
Takeoff and Purchasing modules run on one record. Only the worker calls
an AI service, and only for bids whose data-approval record allows it.

## 4. Platform, one-command install and dependency currency

Basis: Extension – user-directed (not in source documents); see 2.1.

BidSuite Web runs as five containers on one Ubuntu Server LTS host,
installed on a barebones install (4.2) by one command that adds every
missing prerequisite and Docker from Docker's own repository, pulls
signed images whose every component is on a maintained release line, and
walks the installer through the settings in Section 4B. Version lines
below were checked on 2026-11-23 (design author; not in the source
documents; re-verify at build start); exact patch versions are fixed per
release in a signed manifest, never typed by hand.

### 4.1 Components and version lines

| Component                                                          | Version line (checked 2026-11-23)                                                                                                                             | Support status / source                                                                                                                                                                                             | Role                                                  |
|--------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------|
| Host OS                                                            | Ubuntu Server 26.04 LTS (24.04 LTS also accepted); barebones minimized install with nothing else installed first (4.2)                                        | Released 23 April 2026, supported to April 2031 ([Ubuntu](https://documentation.ubuntu.com/release-notes/26.04/))                                                                                                   | Base server                                           |
| Container runtime                                                  | Docker Engine + Compose plugin, latest stable from Docker's apt repository                                                                                    | Docker lists Ubuntu 26.04 and 24.04 as supported; its convenience script is for testing only, so it is not used ([Docker docs](https://docs.docker.com/engine/install/ubuntu/))                                     | Runs all services                                     |
| Reverse proxy and TLS                                              | Caddy 2.11 line                                                                                                                                               | Current 2.x line ([Caddy](https://caddyserver.com/docs/))                                                                                                                                                           | HTTPS, certificates, security headers                 |
| Language runtime                                                   | Python 3.14                                                                                                                                                   | Bugfix releases scheduled into late 2027 ([PEP 745](https://peps.python.org/745))                                                                                                                                   | Application code                                      |
| Web framework                                                      | Django 6.1                                                                                                                                                    | Released 5 Aug 2026; supports Python 3.12–3.14; mainstream support to April 2027, security to December 2027 ([Django](https://www.djangoproject.com/weblog/2026/aug/05/django-61-released/))                        | Pages, accounts, admin, ORM                           |
| Background jobs                                                    | Django Tasks framework with a database-backed worker                                                                                                          | Django's built-in backends are for development and testing only, so a production database backend is required ([Django docs](https://docs.djangoproject.com/en/dev/topics/tasks/)); package choice **Not verified** | AI calls, document generation, OCR                    |
| Application server                                                 | Gunicorn 27 line                                                                                                                                              | 27.0.0 released 10 Nov 2026 ([Gunicorn](https://gunicorn.org/news/))                                                                                                                                                | Serves Django                                         |
| Database                                                           | PostgreSQL 18 at the latest minor (18.6 or later)                                                                                                             | Releases 18.4–18.6 carried security fixes ([PostgreSQL](https://www.postgresql.org/about/news/postgresql-186-1711-1615-1519-1424-and-19-beta-3-released-3365/))                                                     | All records                                           |
| AI clients                                                         | Official openai Python library, current major, Responses API (OpenAI); plain HTTPS through requests for Anthropic, Gemini and every OpenAI-compatible service | ([OpenAI](https://pypi.org/project/openai/))                                                                                                                                                                        | AI gateway connectors (Section 10)                    |
| Excel                                                              | openpyxl 3.1.5                                                                                                                                                | Current stable, MIT ([openpyxl list](https://groups.google.com/g/openpyxl-users/c/4umbO65FB3I))                                                                                                                     | Workbook import and export                            |
| PDF text and rendering                                             | pypdfium2 5.x                                                                                                                                                 | Apache-2.0 or BSD-3-Clause ([PyPI](https://pypi.org/project/pypdfium2/))                                                                                                                                            | Sheet register, page images, form fill                |
| Dependency lock                                                    | uv with hashed uv.lock                                                                                                                                        | ([uv docs](https://docs.astral.sh/uv/concepts/projects/sync/))                                                                                                                                                      | Reproducible, current Python packages                 |
| Browser PDF viewer, OCR, upload malware scan, MFA and SSO packages | PDF.js, Tesseract, ClamAV, Django MFA/OIDC add-ons                                                                                                            | **Not verified**; selected and locked at build start under the same rules                                                                                                                                           | Takeoff viewer, raster sheets, upload safety, sign-in |

### 4.2 The one command

Barebones install (decided by the design owner on 2026-11-26): the final
application must install on a barebones, current Ubuntu Server LTS
install. Barebones means a fresh install of Ubuntu Server 26.04 LTS (or
24.04 LTS, accepted) made with the smallest base the Ubuntu Server
installer offers (its minimized option), with no featured server snaps
and no extra packages chosen, and nothing added afterwards except
Ubuntu's own updates; the OpenSSH server may be selected. Current means
a supported LTS release with all updates applied, which the installer
does itself (step 2). The installer assumes nothing beyond that base: it
checks for and installs every package it needs that is missing (for
example CA certificates, curl and the time-zone database) before Docker
Engine and the Compose plugin, and it never calls wget, which Ubuntu
Server no longer installs by default from release 25.10. The exact
package list of the minimized install is Not verified in this design;
the build team records it at build start, and AT-I1 and AT-I3 run on
that install. Ubuntu 26.04's minimal cloud images were for a time
released without curl (Canonical later added it back), so the command
below is not assumed to find curl:

curl -fsSL
https://github.com/\<org\>/bidsuite/releases/latest/download/install.sh
\| sudo bash

If curl is missing, the same install is one line: sudo apt-get update &&
sudo apt-get install -y curl && curl -fsSL
https://github.com/\<org\>/bidsuite/releases/latest/download/install.sh
\| sudo bash

For a server with no internet access (for example inside the CMMC
enclave), the same installer ships as one signed offline bundle: sudo
bash bidsuite-offline-\<version\>.run. It needs only the barebones base
system. The bundle carries every Ubuntu package the installer needs that
a barebones install lacks, the Docker packages, all images and the
master library. Steps the installer performs:

1.  **Preflight:** confirms a supported Ubuntu Server 26.04 or 24.04 LTS
    on amd64 or arm64, lists which needed base packages are missing,
    root, free ports 80/443, time sync, disk and memory (minimum sizes
    **Unknown** until load-tested).

2.  **Host packages:** applies Ubuntu security updates, enables
    unattended security upgrades, installs the missing base packages
    from step 1 (from the Ubuntu archive, or from the bundle when
    offline), removes conflicting unofficial Docker packages, installs
    Docker Engine and the Compose plugin from Docker's apt repository.

3.  **Release check:** downloads the release manifest, verifies its
    signature, checks every component's supported-until date, and stops
    if any is past end of life.

4.  **Images:** pulls images by digest and verifies their signatures.

5.  **Configuration wizard:** asks the install-time questions in Section
    4B (or reads --answers answers.yaml for unattended installs).

6.  **Secrets:** generates the Django secret key and database password
    from the OS random source into root-only files; stores each AI
    connector key encrypted (Section 10).

7.  **Start and seed:** starts the stack, runs database migrations,
    installs the master library and form library (4C), loads the A3 step
    definitions, creates the first Administrator.

8.  **Finish:** runs a health check, installs a bidsuite systemd service
    and the bidsuite command (status, update, backup, restore, versions,
    rotate-ai-key), and prints the sign-in address.

### 4.3 Keeping every dependency current

- **Release manifest:** each BidSuite release lists every component, its
  exact version, image digest and supported-until date, and is signed.

- **Build pipeline** (weekly and on any security advisory): uv lock
  --upgrade within the allowed major lines, rebuild images on current
  base images, full test suite, vulnerability scan of OS and Python
  packages, SBOM, sign and publish.

- **Refusal rules:** install and bidsuite update refuse a component past
  its supported-until date or a lockfile that is out of date (uv lock
  --check).

- **Major upgrades** (for example Django 7 or PostgreSQL 19) are planned
  releases: bidsuite update takes a backup first, then migrates.

- **Admin view:** the System page lists each component's running
  version, newest available, support end date and whether an update is
  waiting.

### 4.4 Runtime layout

| Container               | Purpose                                                         | Persistent data  |
|-------------------------|-----------------------------------------------------------------|------------------|
| proxy (Caddy)           | HTTPS on 443, redirects 80, security headers, upload size limit | Certificates     |
| web (Django + Gunicorn) | Pages, API, file downloads (permission-checked)                 | None             |
| worker (same image)     | AI tasks, OCR, workbook and form generation, scheduled backups  | None             |
| db (PostgreSQL 18)      | All records and the task queue                                  | /srv/bidsuite/db |
| scan (ClamAV)           | Scans every upload before it is accepted                        | Signatures       |

Files live under /srv/bidsuite/files (uploads, outputs, master library),
never inside a container. Backups (database dump plus files, encrypted)
go to /srv/bidsuite/backups and optionally to a second location set at
install.

### 4.5 Release hosting on GitHub (decided 2026-11-23)

Basis: Extension – user-directed, decided 2026-11-23 (not in source
documents); see 2.1.

Source code, the build pipeline and releases live on GitHub; the running
server and all bid data stay inside the company's network (Enclave
profile: inside its CMMC boundary).

- **Repository:** private GitHub repository owned by the company. It
  holds source, templates, the master library and the build pipeline
  only; no bid data, customer documents, CUI or API keys ever go into it
  (enforced by secret scanning and a pre-commit check).

- **Pipeline:** GitHub Actions runs the 4.3 build weekly and on
  advisories: lockfile refresh, image build, tests, vulnerability scan,
  SBOM, signing.

- **Artifacts:** images published to GitHub Container Registry
  (ghcr.io/\<org\>/bidsuite-\*) by digest; install.sh, the signed
  release manifest and the offline bundle attached to each GitHub
  Release.

- **Signing:** images and manifest are signed in the pipeline and
  verified by the installer before anything runs. Method (decided by the
  design owner, 2026-11-25): Sigstore cosign keyless signing in GitHub
  Actions, using the workflow's GitHub OIDC identity; no signing key is
  stored. Verification: the installer runs cosign verify offline, pinned
  to the release workflow's certificate identity
  (https://github.com/\<org\>/\<repo\>/.github/workflows/\<release
  workflow\>@\<ref\>) and the issuer
  https://token.actions.githubusercontent.com, against a copy of
  Sigstore's trusted root file shipped with every release and in the
  offline bundle; any failure stops the install. The enclave firewall
  allow-list therefore stays GitHub and GitHub Container Registry only.
  Each signature is recorded in Sigstore's public transparency log,
  which shows the repository and workflow identity; acceptance of that
  for the CMMC boundary is **Not verified** until the Compliance Officer
  confirms it (11.5 item 1).

- **Direct pull (decided 2026-11-23):** each server inside the CMMC
  boundary reaches GitHub and GitHub Container Registry directly over
  HTTPS for install and bidsuite update. The enclave firewall allows
  outbound HTTPS only to GitHub's release-download and
  container-registry hostnames, Docker's apt repository and the Ubuntu
  archives; the exact GitHub hostname list is taken from GitHub's
  published list at build time (**Not verified** here). Nothing flows
  from the server to GitHub. The offline bundle stays available as a
  fallback if that egress is ever closed.

- **Access:** repository and package access limited to named maintainers
  with MFA; release tags protected; at least one reviewer on every
  change to the installer.

## 4A. Users, administrators and access

Everyone signs in through the browser with one of two roles; what a User
may approve is set by designations an Administrator grants, so the
prompts' human-only decisions stay with named people.

|           | **User**                                                                                                                                                                                                                               | **Administrator**                                                                                                                                                                                                                                        |
|-----------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Purpose   | Estimators, coordinators, purchasing and project staff                                                                                                                                                                                 | IT or the system owner                                                                                                                                                                                                                                   |
| Bids      | Start a new bid or service quote (bid-start wizard, 4B); open bids they created or are on the team of; work every step; upload documents; run AI tasks; download outputs; request approvals; close the bid (result, closeout, archive) | View any bid read-only for support (every view logged); reassign a bid's owner; reopen an archived bid on request                                                                                                                                        |
| Approvals | Only with a designation: Bid Manager, Pricing Approver, Second Reviewer, Authorized Official, Contracts Lead, Ethics Reviewer, Compliance Officer (data approval), Quality Reviewer (NCR dispositions)                                 | Cannot approve bid items unless also granted a designation on a User account                                                                                                                                                                             |
| System    | None                                                                                                                                                                                                                                   | Manage users (create, disable, reset password and MFA, grant designations); company settings (4B); AI settings and key rotation; master and form library (4C); backups and restore; audit log; versions and updates; email settings; retention and purge |

**Sign-in security:** passwords hashed with a current algorithm;
multi-factor sign-in (authenticator app) required for Administrators
and, by install-time choice, for Users; lockout after repeated failures;
idle session timeout; optional single sign-on with Microsoft Entra ID,
mapping department groups (Estimating, Purchasing, Quality, Project
Management, Officers) to designations. The first Administrator is
created by the installer; Administrators cannot delete audit records.

Reports: a User holding the Bid Manager designation also opens the
management reports and report schedules in 7.9b, read-only, across all
bids except CUI and export-controlled bids whose team they are not on.

**Closing a bid:** a User moves a bid to AWARDED or NOT AWARDED only
with the evidence file the rules engine requires (5.3); WITHDRAWN
additionally requires an approval record from a User holding the
Authorized Official designation on that bid, with the withdrawal
evidence attached (User Guide §6). The User then completes step 10
(lessons, deadlines) and archives it. Archived bids are read-only, keep
every document, and feed historical cost data. Every awarded bid
(federal, state, commercial or service quote) offers a one-click start
of the Purchasing workbook once its award setup (7.12) is accepted.

*The Quality Reviewer designation approves NCR dispositions and supplier
corrective actions (9.10). Entra ID group mapping may map the Quality
department group to it.*

## 4B. Install-time and bid-start configuration

Values that only the company knows are questions the installer asks once
or fields the bid-start wizard requires, so they are answered by the
person who knows them. Every install-time answer can be changed later by
an Administrator; every change is logged.

| Setting                                                                                                                                                                                                                                                                                                                                              | Asked when                            | Default if skipped                                                                                                                            |
|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|
| Site address, TLS mode (public certificate, internal CA, or uploaded certificate)                                                                                                                                                                                                                                                                    | Install                               | Self-signed, flagged on the admin dashboard                                                                                                   |
| First Administrator name, email, password, MFA enrolment                                                                                                                                                                                                                                                                                             | Install                               | None (required)                                                                                                                               |
| AI connectors (10.0): one or more of OpenAI, Azure OpenAI, Anthropic Claude, Google Gemini, Groq, Meta, Hugging Face, LM Studio, Ollama or another OpenAI-compatible service, each with model, key, structured-output mode and, on the Enclave profile, the optional CUI/ITAR mark; the default connector; monthly token budget; **Test connection** | Install                               | AI disabled until set                                                                                                                         |
| Data-handling approval: approver name, role, date; may AI receive FCI or CUI on this server (yes/no)                                                                                                                                                                                                                                                 | Install                               | AI blocked for FCI and CUI projects                                                                                                           |
| Security profile: Enclave (inside a CMMC Level 2 boundary; CUI and FCI allowed; 11.1 account controls enforced) or Standard (CUI and FCI not allowed) (Generic Edition, 1A)                                                                                                                                                                          | Install                               | None (required)                                                                                                                               |
| Work types performed: construction bids, service quotes, or both; load or skip the example content pack (Generic Edition, 1A)                                                                                                                                                                                                                        | Install, or later by an Administrator | Both work types on; example pack skipped (proposed default)                                                                                   |
| Business units, locations and Item ID prefixes (entered by the company; SVC- for service quotes); cost-code system (CSI MasterFormat or company list upload)                                                                                                                                                                                         | Install                               | None; the example content pack offers the example units (1A); CSI divisions                                                                   |
| Dollar thresholds that define "material" and the approver at each level                                                                                                                                                                                                                                                                              | Install                               | Unknown; every bid shows a warning until set                                                                                                  |
| Labor rates by classification and service process rates (upload sheet or enter)                                                                                                                                                                                                                                                                      | Install or later by Administrator     | Blank; estimate lines show Unknown                                                                                                            |
| Bonding capacity (single and aggregate) and surety contact                                                                                                                                                                                                                                                                                           | Install                               | Unknown                                                                                                                                       |
| ERP export format: Acumatica import template uploaded, or generic CSV                                                                                                                                                                                                                                                                                | Install                               | Generic CSV                                                                                                                                   |
| SSO (OpenID Connect provider: Entra ID in GCC High or commercial, or another provider; tenant or issuer, client ID, group mapping), MFA policy for Users                                                                                                                                                                                             | Install                               | Local accounts; MFA for Administrators only. CUI instances (Enclave profile): SSO with MFA for everyone, plus two break-glass accounts (11.1) |
| SMTP server for notifications and supplier messages (7.9c); backup location and schedule; retention period                                                                                                                                                                                                                                           | Install                               | No email; nightly local backup; records kept 25 years (11.6)                                                                                  |
| Bid basics: name, location, owner/agency, business unit, prime/subcontractor/JV; for a subcontract bid, each prime and the scope offered to it (bid_prime); for a JV, each partner, share, managing and signing partner, JV legal name and registration, work and risk split (jv_detail).                                                            | Bid start                             | Required                                                                                                                                      |
| Routing Q1–Q4 and the bid type derived from them (4D.4 A), procurement phase, due date, time and time zone                                                                                                                                                                                                                                           | Bid start                             | Required                                                                                                                                      |
| Information categories on the files (proprietary, FCI, CUI, export-controlled) and confirmation that data approval covers them                                                                                                                                                                                                                       | Bid start                             | Required; AI blocked until answered                                                                                                           |
| Bid team and designations for this bid (who is Second Reviewer, Pricing Approver, Authorized Official)                                                                                                                                                                                                                                               | Bid start                             | Required; Second Reviewer must differ from the preparer                                                                                       |
| Forms required (pre-selected from the form library by routing and bid type; user confirms)                                                                                                                                                                                                                                                           | Bid start                             | Suggested set                                                                                                                                 |
| Templates to copy into the bid (pre-selected by bid type)                                                                                                                                                                                                                                                                                            | Bid start                             | Standard set for the bid type                                                                                                                 |

What cannot be answered at install or bid start stays in Section 11.5:
library licences and package choices (build team) and which aerospace
customer forms deserve a dedicated field map (handled in the admin form
mapper, 4C).

***Values that 4B leaves Unknown are captured in Section 4D:** company
settings (thresholds and approvers, rate cards, cost codes, role
defaults, bonding, licenses, registration) in 4D.3; bid-start fields in
4D.4 A; the gates that hold a bid while a value is missing in 4D.5.*

## 4C. Master library, uploads and downloads

All templates and reference documents are installed into a read-only
**Master Library**; users copy what they need into a bid, so the masters
never change by accident and every bid records which template version it
started from.

**Installed in the Master Library:**

| Folder                              | Contents                                                                                                                                                                                                                                                                                                                                                                                           | Format                              |
|-------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------|
| Estimating templates                | T1–T12 and T5-S from Appendix A A4 (Product 3): T1 compliance matrix, T2 document register, T3 bid calendar, T4 takeoff detail, T5 estimate, T5-S service quote, T6 indirects and markups, T7 quote leveling, T8 RFI log, T9 risk log, T10 bid-form reconciliation, T11 package index, T12 release checklist.                                                                                      | .xlsx with live formulas, plus .csv |
| Takeoff                             | Seven-sheet takeoff workbook; Mechanical piping assembly templates (8.6); the ten SAMPLE drawings and answer keys of the AI evaluation kit (10.7)                                                                                                                                                                                                                                                  | .xlsx                               |
| Purchasing                          | Eight-sheet purchasing workbook with Search_Mode list in Vendors!B2                                                                                                                                                                                                                                                                                                                                | .xlsx                               |
| Service quotes                      | Service catalog, quote letter template                                                                                                                                                                                                                                                                                                                                                             | .xlsx, .docx                        |
| Federal forms                       | GSA standard and optional forms (SF 1442, SF 24, SF 25, SF 25A, SF 25B, SF 28, SF 30, SF 33, SF 18, SF 1449, SF 1413, OF 347 and others), DOL WH-347 and IRS W-9 from the form library package, each with the edition printed in the file, its source and its hash (7.10); DD 1423 and other DoD forms are link-only entries                                                                       | Fillable PDF                        |
| State, industry and statutory forms | State bond, bid and contract forms, National Board VR documents and links to statutory forms and prevailing-wage sources, from the form library register (7.10)                                                                                                                                                                                                                                    | PDF, .docx, .xlsx as issued         |
| Form templates                      | Original SAMPLE templates LT01 to LT20: bid/no-bid record, RFI, submittal and letter transmittals, subcontractor RFQ, commercial proposal and service quote letters, certificate of conformance, cleaning, pressure test, bubble point and passivation records, change order request, daily and receiving reports, NCR, supplier and subcontractor questionnaires, and generic lien waivers (7.10) | .docx                               |
| Licensed forms (empty at install)   | Slot for the company's licensed AIA A310, A312, G702, G703 copies, uploaded by an Administrator                                                                                                                                                                                                                                                                                                    | As uploaded                         |
| Reference                           | The three source prompts, the user guide, and Appendix A Products 1–4 (process map, routing and operating tables, Product 3 workbook and Word templates, workflow tests)                                                                                                                                                                                                                           | .txt, .docx, .pdf                   |

**Copy to bid:** the bid-start wizard and a **Copy into this bid**
button create a working copy in the bid's folder, stamped with the bid
ID and template version. Administrators publish new template versions;
existing bids keep the version they copied, and a notice offers the
newer one.

**Uploads:** drag-and-drop on any bid page (solicitations, drawings,
addenda, quotes, wage decisions, evidence files, re-edited workbooks).
Each file is malware-scanned, hashed, tagged with an information
category, registered in the document register (T2) and kept unchanged;
re-uploads create a new revision, never an overwrite. Classified
material cannot be uploaded (user attestation on every upload).

**Downloads:** every output (workbooks, filled forms, basis of estimate,
release decision record, scope letters, checkpoint reports) is generated
as a file, listed on the bid's **Documents** page with version and date,
and downloadable singly or as one zip. Downloads are permission-checked
and logged; CUI-tagged files show a marking banner.

**Form mapper (Administrator):** upload a customer's fillable PDF, map
its fields to bid data once, and publish it to the form library; this is
how recurring aerospace RFQ and PO forms are added without a software
release.

## 4D. Bid-time and company capture

**This section turns Unknown values and open items into values the
program asks for at the right moment: once per company, at bid start, or
when a step needs them. Until a value arrives it stays Unknown or Not
verified, and the step that needs it is blocked. This follows the source
rules:**

- Estimating prompt §1: complete the supported work and give one
  prioritized request for what remains.

- Estimating prompt §5 and User Guide §3: if no threshold is given, mark
  it Unknown and ask.

- Takeoff prompt §1: one consolidated intake list with stated defaults.

- Purchasing prompt §15: ask only questions that block progress and
  record the rest.

### 4D.1 Classification of open items

| **Open item or assumption**                                                                                                                                                                                                                                                                                         | **Class**                          | **Captured where**                                                                           |
|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------|----------------------------------------------------------------------------------------------|
| Dollar approval thresholds and approver per level                                                                                                                                                                                                                                                                   | \(b\) Company, overridable per bid | Company settings → Approval thresholds; bid override at bid start                            |
| Service labor rates by process; labor rates by classification                                                                                                                                                                                                                                                       | \(b\)                              | Company settings → Rate cards; bid may select a different card or enter quote-specific rates |
| Cost-code system (CSI assumed)                                                                                                                                                                                                                                                                                      | \(b\)                              | Company settings → Cost codes; bid may choose another system at takeoff intake               |
| Contracts Lead, Ethics Reviewer, Bid Coordinator group, Second Reviewer pool                                                                                                                                                                                                                                        | \(b\)                              | Company settings → Role defaults; bid start assigns named people                             |
| Bonding capacity, surety contact                                                                                                                                                                                                                                                                                    | \(b\)                              | Company settings (already in 4B); checked per bid at step 1                                  |
| Licenses (for example state plumbing and mechanical licenses) and eligibility                                                                                                                                                                                                                                       | \(b\)                              | Company settings → Licenses; matched per bid at step 1                                       |
| Company SAM.gov identity (legal name, UEI, registration expiry)                                                                                                                                                                                                                                                     | \(b\)                              | Company settings → Registration; re-checked per bid at release                               |
| Retention period; notification intervals                                                                                                                                                                                                                                                                            | \(b\)                              | Administrator settings (install-time)                                                        |
| Procurement phase including qualifications-only                                                                                                                                                                                                                                                                     | \(a\) Bid time                     | Bid start                                                                                    |
| Responsiveness criteria; evaluated-price rule; overseas host-country requirements                                                                                                                                                                                                                                   | \(a\)                              | Bid start, completed at step 2                                                               |
| Pricing-branch inputs (JOC book and coefficients, T&M ceilings, EPA and incentive formulas, escalation bearer, allowances, design basis, GMP components)                                                                                                                                                            | \(a\)                              | Step 6 pricing inputs, per bid version                                                       |
| Wage decision (identifier, modification, locality, construction type, classifications)                                                                                                                                                                                                                              | \(a\)                              | Step 3                                                                                       |
| Regulatory clause, threshold and form-edition applicability (C-13 items)                                                                                                                                                                                                                                            | \(a\)                              | Step 3 and step 8 verification records                                                       |
| Bid security, bid validity, delivery method, CMMC level, reps and certs                                                                                                                                                                                                                                             | \(a\)                              | Step 8 / step 9 release inputs                                                               |
| Protest, mistake-claim and withdrawal deadlines; validity extensions                                                                                                                                                                                                                                                | \(a\)                              | Step 10                                                                                      |
| Redaction authorization                                                                                                                                                                                                                                                                                             | \(a\)                              | Step 0 data gate                                                                             |
| Service customer specification, cleanliness, test pressure and medium                                                                                                                                                                                                                                               | \(a\)                              | Service-quote intake (7.11)                                                                  |
| Vendor Use, scope, Search_Mode, SAM.gov checks                                                                                                                                                                                                                                                                      | \(a\) post-award                   | Purchasing (9.2a). Gating only                                                               |
| Product 3 template numbering; reopen-rule reconciliation; allowed AT-S6 difference categories; Products 1–4 as Appendix A; takeoff schema union; uuid keys; data-approval precedence; raster cap; parallelism (Product 1 vs. Product 2); NFR targets (performance, WCAG level, RPO/RTO); dropdown-to-column mapping | \(c\) Design decision              | Settled in this design (Appendix B and the sections concerned)                               |

Software version lines and AI connector authorizations are verified at
**build and install** time. They are not bid-time items, and they stay
in 4.1 and 10 as Not verified.

### 4D.2 Capture model

1.  **Three capture points.**

    - **Company settings**: install wizard and Administrator pages (4B).

    - **Bid start**: the wizard.

    - **Step-time requests**: raised when a step needs the value.

Every field is defined once in a seeded capture_field registry. The
registry says where the field is captured, which step needs it, and what
happens when it is missing. Administrators may add fields but cannot
weaken a gate the sources require.

2.  **Resolution order** for a value used on a bid version: bid-version
    value → bid value → company default snapshot → Unknown. A company
    default is **copied into the bid at bid start** with provenance
    CompanyDefault, so a later change to company settings never alters a
    bid that is under way. The Bid Manager can choose "refresh from
    company settings"; that is logged and re-opens affected approvals
    per 7.3.

3.  **Overrides.** Overriding a company default needs a reason.
    Overriding a dollar threshold or an approver also needs an approval
    record from the Bid Manager. A bid can never be set to approve at a
    lower level than the company table requires.

4.  **Every captured value is Tracked (5.1):** value, marker, source
    reference, as-of date and provenance. Provenance is one of
    CompanyDefault, UserEntered, DocumentExtracted, AIProposedAccepted
    or CopiedFromBid. Nothing missing is ever stored as zero.

*CopiedFromBid is used when a new bid is started from a past bid (7.3c).
A CopiedFromBid value is Not verified until a person confirms it.*

5.  **Missing Inputs panel (Estimating §1 "one prioritized request").**
    Every capture field that is required and still Unknown or Not
    verified is listed for the bid, ordered by:

    - whether it blocks the current or next step;

    - due date from the T3 calendar;

    - materiality.

Each entry shows the owner designation, the step blocked, why the value
is needed (with a source cite) and the default if one exists. Unaffected
work continues, and non-blocking gaps are recorded, not asked
(Purchasing §15).

### 4D.3 Company settings screen (Administrator → Company)

| **Field**                                                                                                                                                                    | **Type**                          | **Required**                                              | **Default if skipped**                                                      | **Validation**                                                                           | **Needed by**                            | **Source**                                                                |
|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------|-----------------------------------------------------------|-----------------------------------------------------------------------------|------------------------------------------------------------------------------------------|------------------------------------------|---------------------------------------------------------------------------|
| Approval threshold tiers: lower bound, upper bound, approver designation, per business unit                                                                                  | Tracked money ranges, designation | Required before any bid can leave HOLD on a material test | Unknown; every bid shows "materiality Unknown" and asks                     | Ranges contiguous and non-overlapping per BU; the approver designation must exist        | 5.4 material test, step 7 price approval | Estimating §5; User Guide §3, §8; Products 1, 2, 4 ("thresholds Unknown") |
| Rate card: labor classifications (base, fringe, burden %), effective dates                                                                                                   | Tracked numbers, date range       | Optional                                                  | Blank, so estimate lines read Unknown                                       | Effective dates must not overlap; burden is a fraction                                   | Step 6 (T5)                              | Estimating §3.6; 4B row 7                                                 |
| Service process rate card: process (Lists J), test type (Lists K), rate, unit                                                                                                | Tracked                           | Optional                                                  | Unknown                                                                     | Process and test values from the Product 3 Lists                                         | T5-S                                     | Product 3 Read Me "Still Unknown: service labor rates by process"         |
| Cost-code system: CSI MasterFormat or an uploaded list                                                                                                                       | list / file                       | Required before takeoff intake                            | CSI divisions, marked "assumed"                                             | Unique codes                                                                             | Takeoff intake, T4/T5                    | Product 3 Read Me; Product 3 Word "Unknown"                               |
| Role defaults: Contracts Lead, Ethics Reviewer, Bid Coordinator group, Second Reviewer pool, Authorized Officials                                                            | user/group                        | Required: Authorized Official; others optional            | Unassigned = Unknown; steps needing them block                              | Second Reviewer pool excludes nobody, but per-bid assignment enforces "not the preparer" | 4A designations; steps 2, 3, 7, 9        | Product 2 "Roles to confirm"; Product 4 "Unknown" list                    |
| Bonding: single and aggregate capacity, surety contact                                                                                                                       | Tracked money                     | Optional                                                  | Unknown                                                                     | —                                                                                        | Step 1 bid/no-bid                        | Estimating §1, §3.1; 4B                                                   |
| Licenses: state, type, number, holder entity, expiry                                                                                                                         | records                           | Optional                                                  | None recorded = Unknown eligibility                                         | An expired license is flagged                                                            | Step 1                                   | Product 2 step 1 (state plumbing and mechanical licenses)                 |
| Registration: legal name, UEI, CAGE, SAM.gov expiry, last checked date                                                                                                       | text, date                        | Optional                                                  | Unknown                                                                     | Last checked date older than the bid date requires a re-check                            | T12 checks 7–8                           | Product 3 Word T12 checks 7–8                                             |
| Standard markup bases: overhead, fee, insurance, by BU                                                                                                                       | T6 basis + rate                   | Optional                                                  | Unknown                                                                     | Basis from Lists M                                                                       | Step 6 (T6)                              | Estimating §3.6 ("on their documented bases")                             |
| Notification intervals; retention period                                                                                                                                     | durations                         | Retention required before the first purge                 | Lead days, 24 h, 1 h; records kept 25 years (Appendix B, 11.6)              | —                                                                                        | 11.6                                     | Estimating §3.9; 11.6                                                     |
| ROM settings: default accuracy band per ROM class; sub overhead and profit allowance by trade; ROM required for all non-self-performed packages or only above a dollar value | Tracked % / money; choice         | Optional                                                  | Unknown (no band applied; OH&P line Unknown); ROM required for all packages | Bands: low ≤ 0 ≤ high                                                                    | 7.4g                                     | Not in sources (Appendix B default)                                       |
| Make-or-buy approver                                                                                                                                                         | designation                       | Optional                                                  | Bid Manager                                                                 | Designation must exist                                                                   | 7.4f trade_package                       | Estimating §3.5; User Guide §6                                            |

All company settings are versioned (effective_from) and every change is
logged (4B).

*Before an instance is switched to production mode, approval threshold
tiers must exist for every business unit. Until then the installer and
the Administrator dashboard show a blocking setup task. A test instance
may run without them; its bids stay "materiality Unknown" (G-1). Test
AT-C13.*

*Bid labor rates (decided by the design owner, 2026-11-24). The company
rate card sets the starting labor rates, and each bid may change them.
When a bid starts, it gets its own bid rate table, copied from the
company rate card rows in effect that day: one row per labor
classification with base rate, fringe and burden %, each marked source
"Company rate card" with the card name and as-of date. A User with edit
rights on step 6 may change any rate on the bid. Each change records the
new value, who changed it, the date, and a reason or source (for example
the governing wage decision, a project labor agreement or a negotiated
crew rate); the company value stays visible beside it, and the row's
source becomes "Bid rate". A change on a bid never alters the company
rate card or any other bid. Refresh (G-10) updates only rows that still
carry the company value; changed rows keep the bid value unless a user
resets them to the company value, and refresh clears the affected
approvals as before. Changed rates are listed for the second review
(7.3b) and in the price-approval summary. Where a wage decision governs,
a bid base rate or fringe below that decision's rate for the
classification is flagged on the line and must be corrected or explained
before step 6 is accepted (accepted default, Appendix B PD-10; the
company may change it on the Defaults page). Service process rates are
not affected by this change. Test AT-C14.*

*Company settings also hold four groups. (1) Size status by NAICS code:
one row per NAICS code the company bids under, with the size standard as
the SBA table states it (a regulatory_check), the company's status
(Small, Other than small or Unknown), the as-of date and the SAM.gov
representation it comes from as evidence. (2) Socioeconomic
certifications: type (8(a), HUBZone, SDVOSB, WOSB, EDWOSB, a state or
local certification such as DBE, MBE or WBE, or other), certifying body,
number, issue and expiry dates and an evidence file; an expired
certification fails. (3) CMMC detail per business unit (4D.4 E). (4) Two
settings required before their first use: the SAM.gov re-check window in
days, required before the first PO or subcontract release (9.8 check 3),
and the company retention period, required before the first purge (11.6;
25 years by default, Appendix B). A required setting with no value shows
in the Missing Inputs panel from install until set. Test AT-SB1,
AT-P26.*

***Company settings include a Defaults page listing every default in
Appendix B with its kind (Setting, Protected setting or Build rule),
current value, the questionnaire value (the reset value), who may change
it and the change history. Stored as default_setting (key, kind, value,
reset_value, source_ref such as Q37, changeable_by designation,
effective_from, changed_by, changed_at, reason, approved_by,
approved_at). Settings and protected settings are changed on this page;
a protected setting changes only after a second person approves
(Appendix B). A change applies to new bids; started bids keep their
value until refreshed (Q3, gate G-10). Build rules are shown read-only
with the design section that owns them. Test AT-C16.***

### 4D.4 Bid-time field specifications

"Step" is the step that **needs** the value, which is not always where
it is asked. "Gate" is what happens while the value is missing.

#### A. Bid start (extends the 4B bid-start rows)

| **Field**                               | **Type**                                                                                                  | **Required**                               | **Default**                                             | **Validation**                                      | **Step / gate**                                                                                                                               | **Source**                                                                                                |
|-----------------------------------------|-----------------------------------------------------------------------------------------------------------|--------------------------------------------|---------------------------------------------------------|-----------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------|
| procurement_phase                       | enum: Prequalification, QualificationsOnly, RFQ, RFP, SealedBid, BAFO, Phase1, Phase2, NegotiatedRevision | Required                                   | none                                                    | —                                                   | Bid start; drives deliverables                                                                                                                | Estimating §1; User Guide §4                                                                              |
| price_required_this_phase               | boolean (derived; user may confirm)                                                                       | Required                                   | false for QualificationsOnly and Phase1, true otherwise | Must be confirmed against the solicitation (step 2) | Steps 5–7 are carried forward but not required for release when false                                                                         | Estimating §1 ("deliver the requested qualifications and carry the pricing work forward"); Product 4 WT-2 |
| funding_source                          | enum: DirectFederal, FederalSubcontract, FederallyAssisted, StateLocal, Private                           | Required                                   | none                                                    | —                                                   | Step 3 screens                                                                                                                                | Estimating §1, §2 Q1                                                                                      |
| bid_type                                | enum: Commercial, StateLocal, Federal, Defense (shown as Commercial, State and local, Federal, Defense)   | Required                                   | Derived from the routing (rule below)                   | A change from the derived value needs a reason      | Proposed at bid start; confirmed by the Contracts Lead before step 1 is accepted; chooses the checks, screens, forms and templates that apply | Extension, decided 2026-11-26 (2.1)                                                                       |
| host_country, host_country_verifier     | text, person                                                                                              | Required if the location is outside the US | Unknown                                                 | —                                                   | Step 3; blocks step 3 acceptance                                                                                                              | Estimating §2 Q1                                                                                          |
| evaluated_price_rule                    | text with source ref                                                                                      | Required before step 6                     | Unknown                                                 | Must cite a solicitation location                   | Step 6 (AT-S6)                                                                                                                                | Estimating §2 Q2; Product 2 §A                                                                            |
| responsiveness_criteria                 | list of {criterion, source ref}                                                                           | Required before step 8                     | Unknown                                                 | Each row has a source                               | Step 8; becomes T1 rows                                                                                                                       | Estimating §2 Q2                                                                                          |
| material_threshold_override             | threshold tiers                                                                                           | Optional                                   | Company snapshot                                        | Never below the company table                       | 5.4                                                                                                                                           | Estimating §5                                                                                             |
| bid team designations (existing 4B row) | users                                                                                                     | Required                                   | Role defaults                                           | Second Reviewer ≠ preparer                          | 4A                                                                                                                                            | Product 2 §C                                                                                              |

*Bid start and routing also record: naics_code; size_standard (copied
from the company row for that NAICS, with its regulatory_check);
set_aside_type (None, Total small business, Partial small business,
8(a), HUBZone, SDVOSB, WOSB, EDWOSB, Other or Unknown); and
subcontracting_plan_required (Yes, No or Not verified). AI task EST-04
Route proposes all four with page citations; the Contracts Lead accepts
them. A set-aside bid cannot reach READY FOR AUTHORIZED SUBMISSION until
the company's status for that NAICS and any certification the set-aside
needs are recorded and current (gate G-17, release check 19). When a
plan is required it becomes a T11 deliverable (release check 20) and, at
award, its goals are copied into the subcontracting-plan report (9.4).
Tests AT-SB1, AT-SB2.*

*Bid type (extension; see 2.1). Each bid and service quote has one
bid_type, derived from its routing: Defense when the buyer, or the
prime's customer on a subcontract, is the Department of Defense or a
defense agency, or the solicitation or prime contract incorporates DFARS
clauses; otherwise Federal when funding_source is DirectFederal or
FederalSubcontract; State and local when funding_source is StateLocal or
FederallyAssisted; Commercial when funding_source is Private. A
federally assisted state or local job is State and local, and the
federal requirements its funding brings (for example federal labor
standards) are still screened at step 3 from funding_source and the
contract clauses. AI task EST-04 Route proposes the bid type with its
citations; the Contracts Lead confirms it at step 1, and a change from
the derived value needs a reason. The bid type chooses which T12 checks,
step 3 screens, forms, templates and purchasing flowdown seeds apply and
which items the pages show under "Not applicable to this bid" (11.2a).
It never removes a requirement the solicitation states: a requirement
recorded in T1 applies whatever the bid type. A change of bid type
reopens step 3 and re-evaluates the release checks (7.3). Where this
document says federal, defense, state and local, or commercial bids, it
means bids of that bid type; "non-federal" work means bid types State
and local and Commercial. Test AT-E28.*

#### B. Pricing inputs by payment type (per bid version; asked at step 6, required before step 7)

| **Payment type (Q4)** | **Fields (type: Tracked unless stated)**                                                                    | **Source**                      |
|-----------------------|-------------------------------------------------------------------------------------------------------------|---------------------------------|
| Lump sum / FFP        | escalation.bearer (enum Company/Owner/Shared/Unknown), escalation basis                                     | Product 2 §B; Estimating §2     |
| Unit price            | owner quantities per bid line (from the bid form), buyer rounding rule (text + ref)                         | Product 2 §B; Product 4 WT-1    |
| GMP                   | gmp_component ×5, contingency_owner, allowance rows, exclusion rows, design_basis (set, revision, maturity) | Product 2 §B; Product 4 WT-3    |
| Design-build (any Q4) | design_fee, delegated_design, design_contingency, unresolved_scope owner and treatment                      | Estimating §3.4; Product 4 WT-2 |
| T&M / labor-hour      | loaded rate schedule (per classification), material handling %, ceiling amount                              | Product 2 §B                    |
| FP with EPA           | base price, index reference, formula_text, formula source ref (stored, never applied)                       | Product 2 §B; 7.5               |
| JOC                   | unit-price book edition, edition verified date, coefficients, non-prepriced rule                            | Estimating §2 Q3; Product 2 §B  |
| IDIQ / task order     | master vs. order terms ref, ceiling, minimum/maximum, ordering period                                       | Estimating §2 Q3                |
| Cost-plus / incentive | reimbursable categories, fee basis, target cost, target fee, share ratio, formula text; cpppc_flag          | Product 2 §B; Estimating §2     |

#### C. Wage decision (step 3; needed by step 6)

| **Field**                                          | **Type**                                                               | **Required**                                                         | **Validation**                                                                                | **Source**                       |
|----------------------------------------------------|------------------------------------------------------------------------|----------------------------------------------------------------------|-----------------------------------------------------------------------------------------------|----------------------------------|
| wd_identifier, modification_no                     | text                                                                   | Required when funding or clauses trigger Davis-Bacon or related acts | Format as published on SAM.gov; marked Not verified until checked_by and checked_date are set | Estimating §3.6; Product 4 WT-1  |
| locality, construction_type                        | text, enum (Building, Heavy, Highway, Residential, other as published) | Required                                                             | —                                                                                             | Estimating §3.6                  |
| classifications: classification, base rate, fringe | Tracked                                                                | Required for every classification used on a T5 line                  | Every T5 wage_class must map to a row                                                         | Estimating §3.6; Product 3 T5    |
| governs_bid determination                          | determination with authority and date                                  | Required before price approval                                       | Contracts Lead approval record                                                                | Product 4 WT-1; Product 2 step 3 |

#### D. Regulatory and edition verification records (steps 3 and 8)

Each clause, threshold, day count or form edition that the design or the
solicitation names gets a regulatory_check row:

| **Field**                                    | **Type**                                                                | **Required**                   | **Validation**                                                                                                         | **Source**                                                         |
|----------------------------------------------|-------------------------------------------------------------------------|--------------------------------|------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------|
| subject_type                                 | enum: Clause, Threshold, DayCount, FormEdition, WageDecision, CMMCLevel | Required                       | —                                                                                                                      | Estimating §4; Purchasing §0                                       |
| citation                                     | text (e.g. "FAR 52.xxx", "SF 24 Rev. ...")                              | Required                       | —                                                                                                                      | —                                                                  |
| official_source, section, url                | text                                                                    | Required to clear Not verified | URL host must be on the Acquisition.gov / SAM.gov / eCFR / agency list, or the user records an alternate with a reason | Estimating §5 "Official federal starting points"                   |
| verified_value / applies (Y/N) and rationale | Tracked / enum                                                          | Required                       | —                                                                                                                      | Estimating §3.2; Purchasing §0                                     |
| checked_by, checked_date                     | person, date                                                            | Required                       | checked_date ≥ bid issue date and ≤ release date                                                                       | Estimating §5 ("record the specific sections, dates ... verified") |
| linked records                               | req_id, package_item_id, form id                                        | Optional                       | —                                                                                                                      | Product 3 Word T1, T11                                             |

The design's own examples (the 7.10 editions, the 11.1 DFARS reading)
are seeded as **suggested** checks, marked Not verified. They are never
treated as verified.

*Regulation baseline. Each bid version records regulation_baseline: the
text the solicitation incorporates, either the codified FAR and DFARS or
a named agency class deviation (for example a Revolutionary FAR Overhaul
deviation) with its date, plus the clause dates the solicitation lists.
Every regulatory_check records the baseline it was checked against; a
check with no baseline stays Not verified. Regulatory checks are seeded
from the solicitation's own clause list (EST-05), not from the design's
examples. Test AT-C12.*

*Threshold table. Dollar thresholds are kept in a table, not as single
values. A regulatory_threshold row holds the threshold key (for example
certified cost or pricing data, simplified acquisition, subcontracting
plan, performance and payment bonds), the amount, the
regulation_baseline it belongs to, the date rule (applies to
solicitations issued, or contracts awarded, on or after a date), the
citation, the source URL, and who checked it and when. A bid picks each
threshold by its own regulation_baseline and its expected award date
(for a modification, the contract's date rule). Rows are seeded as
suggested and Not verified. The design review checked these on
2026-11-26 as examples to re-check on each bid: the FAR thresholds
adjusted on 1 October 2025 (simplified acquisition \$350,000;
micro-purchase \$15,000; subcontracting plan \$900,000, or \$2 million
for construction); performance and payment bonds, which are exempt from
inflation adjustment and stay at contracts over \$150,000 (FAR
28.102-1); and the certified cost or pricing data threshold under 10
U.S.C. 3702, raised to \$10 million for contracts after 30 June 2026 by
section 1804(c) of the FY2026 NDAA. The CMMC requirement is taken from
each solicitation's clause, never from the phase calendar: the
Department of War suspended CMMC Phase 2 on 13 July 2026. Test AT-C15.*

#### E. Release inputs (steps 8–9)

| **Field**                                                  | **Type**                | **Required**                                   | **Validation**                                   | **Source**                                    |
|------------------------------------------------------------|-------------------------|------------------------------------------------|--------------------------------------------------|-----------------------------------------------|
| bid_security_type, penal_sum (amount or %), surety         | enum, Tracked           | Required if the solicitation requires security | Penal sum vs. final offer (AT-F2)                | Estimating §3.9; Product 3 Word T12 check 6   |
| bid_validity_days                                          | Tracked integer         | Required                                       | Not verified until cited                         | Estimating §3.8                               |
| delivery_method, address/portal, deadline, time zone       | enum, text, timestamptz | Required                                       | Time zone mandatory                              | Product 3 Word T12 check 12; User Guide §4    |
| form_edition_required / form_edition_used per package item | text                    | Required for each form                         | Must be equal or explained                       | Product 3 Word T11, T12 check 10              |
| reps_certs_current (SAM.gov), checked_date                 | boolean, date           | Required on federal bids                       | Checked on or after the release-minus-1-day date | Product 3 Word T12 checks 7–8; Product 4 WT-1 |
| cmmc_required (see below), flowdowns confirmed             | enum/text               | Required on DFARS bids                         | Not verified until a regulatory_check exists     | Product 3 Word T12 check 9; Product 4 WT-2    |

*CMMC release inputs come from two places. From the solicitation
(EST-05, accepted by the Contracts Lead): cmmc_required, one of None,
Level 1 (Self), Level 2 (Self), Level 2 (C3PAO), Level 3 (DIBCAC) or Not
verified. For each business unit (4D.3): status type (Conditional or
Final, with level and assessor type), the CMMC unique identifier of each
covered information system, status date, expiry date, the date of the
last affirmation, and for a conditional status the date its open items
must be closed. The affirmation interval is a regulatory_check. Release
check 9 fails when the recorded type does not meet the required one
(Level 1 Self, then Level 2 Self, then Level 2 C3PAO, then Level 3),
when a status or affirmation has lapsed, or when any of these is Unknown
on a bid that requires CMMC. The same fields are kept for each
subcontractor that will receive FCI or CUI (9.7, 9.8 check 6). Test
AT-CY1.*

#### F. Closeout (step 10)

| **Field**                                                                                                        | **Type**                          | **Required**                         | **Validation**                                                 | **Source**                      |
|------------------------------------------------------------------------------------------------------------------|-----------------------------------|--------------------------------------|----------------------------------------------------------------|---------------------------------|
| protest, mistake-claim, withdrawal deadlines                                                                     | timestamptz with regulatory_check | Required when the result is recorded | The day count is Not verified unless it has a regulatory_check | Estimating §3.10; User Guide §6 |
| validity_extension requests: requested date, new expiry, approver, bid-security and quote-validity aligned (Y/N) | records                           | When requested                       | Approver = authorized designation                              | Estimating §3.10                |
| debrief requested / held, lessons with owner                                                                     | records                           | Optional / owner required per lesson | —                                                              | Estimating §3.10                |

#### G. Data handling and service-quote intake

| **Field**                                                          | **Type**              | **Required**                                  | **Step / gate**                  | **Source**                   |
|--------------------------------------------------------------------|-----------------------|-----------------------------------------------|----------------------------------|------------------------------|
| redaction_authorized, authorizer, scope                            | boolean, person, text | Required before a redacted file is sent to AI | Step 0 gate                      | Estimating §4; User Guide §2 |
| customer_spec, cleanliness_requirement, test_pressure, test_medium | text / Tracked        | Required per T5-S line                        | Blocks the Service-quote release | Product 3 T5-S; 7.11         |

### 4D.5 Gating rules

| **Gate**                                                                              | **Blocks**                                                                                                                                                                                                                                                                                                 | **While missing**                                                | **Acceptance test**                                                                                                 |
|---------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| G-1 Thresholds absent (company and bid)                                               | The material test returns Unknown; the bid cannot leave HOLD for any item whose materiality depends on dollars                                                                                                                                                                                             | Unknown; Missing Inputs entry to the Administrator / Bid Manager | AT-C1: with no thresholds, a cost change produces "materiality Unknown" and the bid stays HOLD                      |
| G-2 Role not assigned                                                                 | Acceptance of any step whose designation is unassigned                                                                                                                                                                                                                                                     | Unknown owner                                                    | AT-C2: step 3 cannot be accepted with no Contracts Lead                                                             |
| G-3 Procurement phase = QualificationsOnly or Phase1                                  | Price items cannot be added to the package index; steps 5–7 are not required for READY                                                                                                                                                                                                                     | —                                                                | AT-C3: a qualifications-only bid reaches READY with no price; adding a price item fails                             |
| G-4 Pricing inputs for the Q4 branch incomplete                                       | Step 6 acceptance and step 7 price approval                                                                                                                                                                                                                                                                | Unknown components; PricingStrategy.validate returns HOLD        | AT-C4: one test per payment type with one required input removed                                                    |
| G-5 Wage decision missing or not verified where triggered                             | Step 3 acceptance; T5 lines using an unmapped classification show labor cost Unknown                                                                                                                                                                                                                       | Not verified                                                     | AT-C5: an unmapped classification makes labor cost Unknown and step 6 fails                                         |
| G-6 Material regulatory_check not verified                                            | READY FOR AUTHORIZED SUBMISSION (T12 check 3)                                                                                                                                                                                                                                                              | Not verified with the section to check                           | AT-C6: one material Not verified T1 row blocks READY                                                                |
| G-7 Release inputs missing (security, validity, delivery, editions, reps/certs, CMMC) | READY FOR AUTHORIZED SUBMISSION                                                                                                                                                                                                                                                                            | Unknown / Not verified                                           | AT-C7: each T12 pre-loaded check fails when its input is missing                                                    |
| G-8 Closeout deadlines unverified                                                     | Nothing is blocked; the owner and Contracts Lead are notified                                                                                                                                                                                                                                              | Not verified                                                     | AT-C8: an unverified day count shows Not verified and notifies                                                      |
| G-9 Redaction not authorized                                                          | AI calls carrying redacted files                                                                                                                                                                                                                                                                           | —                                                                | AT-C9: a redacted upload without authorization is refused by the AI gateway                                         |
| G-10 Company default changed mid-bid                                                  | No silent change; affected approvals re-open only after "refresh"                                                                                                                                                                                                                                          | —                                                                | AT-C10: changing the rate card does not change an open bid until refresh, and refresh clears the affected approvals |
| G-11 New bid version created                                                          | Version-scoped values are copied forward with provenance; approvals are not copied                                                                                                                                                                                                                         | —                                                                | AT-C11: a new version inherits pricing inputs but requires a new price approval                                     |
| G-12 Scope coverage                                                                   | Step 6 acceptance and READY until every item has one performer, every bid item is priced or excluded, sub exclusions are reassigned and nothing is priced twice (7.4f)                                                                                                                                     | Unknown performer; flagged items                                 | AT-SC1 to AT-SC3                                                                                                    |
| G-13 Plug approval                                                                    | Price approval (step 7) and release check 16 while any plug lacks a Pricing Approver record, a risk-log row or an open item (7.4g)                                                                                                                                                                         | Plug shown Not verified                                          | AT-ROM5, AT-ROM9                                                                                                    |
| G-14 Award setup                                                                      | Purchasing Initial Build until the award setup (7.12) is accepted, except an approved at-risk package (9.1)                                                                                                                                                                                                | Award setup open, differences listed                             | AT-A1                                                                                                               |
| G-15 PO or subcontract release checklist                                              | READY FOR AUTHORIZED RELEASE for a package while any release check (9.8) fails                                                                                                                                                                                                                             | Failed checks listed on the package                              | AT-P13                                                                                                              |
| G-16 Cost-proposal inputs                                                             | Step 6 acceptance and price approval on a cost proposal while a cost element, rate source, data-currency date or certification decision is missing (7.5b)                                                                                                                                                  | Unknown elements                                                 | AT-CP1, AT-CP2                                                                                                      |
| G-17 Set-aside and size eligibility                                                   | READY FOR AUTHORIZED SUBMISSION while the bid has a set-aside type other than None and the company's size status for the bid's NAICS code, or a certification the set-aside needs, is Unknown, Not verified or expired (4D.4 A)                                                                            | Not verified, naming the representation or certificate to check  | AT-SB1                                                                                                              |
| G-18 Limitations on subcontracting                                                    | Step 6 acceptance and READY while the share paid to subcontractors that are not similarly situated exceeds the cap the solicitation's clause sets, or the cap or any performer's status is Unknown; and the release of a PO or subcontract that would take the committed share over the cap (9.8 check 13) | Unknown share; cap Not verified                                  | AT-LOS1, AT-LOS2                                                                                                    |

Gates are evaluated by StepEngine.try_accept and compute_status (7.3).
Each gate is one AcceptanceTest class, so a gate cannot be bypassed from
the UI or the API.

### 4D.6 Data model

-- Registry: which field, where captured, which step needs it, what a
gap does.  
CREATE TABLE capture_field (field_key text PRIMARY KEY, label text NOT
NULL,  
scope text NOT NULL CHECK (scope IN ('Company','Bid','BidVersion')),  
storage text NOT NULL, -- table.column the value lives in  
data_type text NOT NULL, required_rule text, default_rule text,
validation_rule text,  
asked_at text NOT NULL CHECK (asked_at IN
('Install','CompanySettings','BidStart','Step')),  
needed_by_step integer, gate text CHECK (gate IN
('Blocks','Warns','None')),  
owner_designation text, ai_extractable boolean NOT NULL DEFAULT false,
ai_task_id text,  
source_cite text NOT NULL); -- e.g. 'Estimating §5; User Guide §3'  
  
-- Company configuration (versioned by effective date)  
CREATE TABLE company_threshold_tier (tier_id uuid PRIMARY KEY,
business_unit text,  
lower_amount numeric(18,4), upper_amount numeric(18,4),
approver_designation text NOT NULL,  
effective_from date NOT NULL, effective_to date);  
CREATE TABLE rate_card (rate_card_id uuid PRIMARY KEY, business_unit
text, kind text CHECK (kind IN
('Labor','ServiceProcess','Equipment')),  
name text, effective_from date NOT NULL, effective_to date, source_ref
text);  
CREATE TABLE rate_card_line (rate_card_id uuid REFERENCES rate_card, key
text, unit text,  
base_rate numeric(18,4), base_rate_m text, fringe numeric(18,4),
fringe_m text,  
burden_pct numeric(18,4), burden_pct_m text, as_of date, PRIMARY KEY
(rate_card_id, key));  
CREATE TABLE role_default (designation text, business_unit text,
user_or_group text, PRIMARY KEY (designation, business_unit));  
CREATE TABLE company_license (license_id uuid PRIMARY KEY, state text,
license_type text, number text, holder text, expires date);  
CREATE TABLE company_registration (business_unit text PRIMARY KEY,
legal_name text, uei text, cage text, sam_expires date, last_checked
date);  
  
-- Per bid / per version values that have no typed home  
CREATE TABLE bid_capture_value (bid_id uuid REFERENCES bid, version_id
uuid REFERENCES bid_version,  
field_key text REFERENCES capture_field, value_json jsonb, marker
text,  
provenance text NOT NULL CHECK (provenance IN
('CompanyDefault','UserEntered','DocumentExtracted','AIProposedAccepted','CopiedFromBid')),  
source_ref text, as_of date, override_reason text, approval_id text
REFERENCES approval_record,  
entered_by integer, entered_at timestamptz, PRIMARY KEY (bid_id,
version_id, field_key));  
  
-- Typed bid-time records  
CREATE TABLE bid_threshold_tier (bid_id uuid, version_id uuid REFERENCES
bid_version, tier_no integer,  
lower_amount numeric(18,4), upper_amount numeric(18,4),
approver_designation text,  
provenance text, PRIMARY KEY (bid_id, version_id, tier_no));  
CREATE TABLE pricing_terms (bid_id uuid, version_id uuid REFERENCES
bid_version, payment_type text,  
field_key text, value numeric(18,4), value_m text, text_value text,
source_ref text,  
PRIMARY KEY (bid_id, version_id, payment_type, field_key)); -- JOC, T&M,
EPA, incentive, IDIQ inputs  
CREATE TABLE wage_decision (wd_id uuid PRIMARY KEY, bid_id uuid
REFERENCES bid, version_id uuid REFERENCES bid_version,  
identifier text, modification_no text, locality text, construction_type
text,  
source_url text, checked_by text, checked_date date,
governs_determination_id uuid);  
CREATE TABLE wage_rate (wd_id uuid REFERENCES wage_decision,
classification text,  
base_rate numeric(18,4), base_rate_m text, fringe numeric(18,4),
fringe_m text, PRIMARY KEY (wd_id, classification));  
CREATE TABLE regulatory_check (check_id uuid PRIMARY KEY, bid_id uuid
REFERENCES bid, version_id uuid REFERENCES bid_version,  
subject_type text, citation text NOT NULL, official_source text, section
text, url text,  
applies text CHECK (applies IN ('Yes','No','Not verified')),
verified_value text, rationale text,  
checked_by text, checked_date date, req_id text, package_item_id text,
material text CHECK (material IN ('Y','N','Unknown')));  
CREATE TABLE release_terms (bid_id uuid, version_id uuid REFERENCES
bid_version,  
bid_security_type text, penal_sum numeric(18,4), penal_sum_m text,
penal_pct numeric(9,6), surety text,  
bid_validity_days integer, validity_m text, delivery_method text,
delivery_address text,  
deadline timestamptz, deadline_tz text, reps_certs_checked_date date,
cmmc_required text,  
PRIMARY KEY (bid_id, version_id));  
CREATE TABLE closeout_deadline (deadline_id uuid PRIMARY KEY, bid_id
uuid REFERENCES bid, kind text CHECK (kind IN
('Protest','MistakeClaim','Withdrawal','Validity')),  
due timestamptz, due_m text, regulatory_check_id uuid REFERENCES
regulatory_check, owner text);  
CREATE TABLE redaction_authorization (auth_id uuid PRIMARY KEY, bid_id
uuid REFERENCES bid, scope text,  
authorized_by text NOT NULL, authorized_at timestamptz NOT NULL,
approval_id text REFERENCES approval_record);

**Versioning rule.** Rows with version_id are copied forward when a
bid_version is created. Their provenance is preserved and approvals are
never copied (gate G-11). Company tables are never referenced live by a
bid after bid start, only through the snapshot rows above.

### 4D.7 AI prompt handling of missing inputs

1.  **Every AI task schema gains a missing_inputs array** of {field_key,
    why_needed, step, document_hint}. The model fills it instead of
    guessing. The shared task-prompt footer (10.2) adds: "If a value you
    need is not in the supplied documents or the supplied inputs, return
    it in missing_inputs with the reason. Do not assume, estimate or use
    a typical value. Return Unknown for missing information and Not
    verified for an unconfirmed claim, and name the section to check."
    This is the rule of Estimating §4, Takeoff §3 and Purchasing §0.

2.  **Inputs passed to the model carry their markers.** An Unknown field
    is sent as {"value": null, "marker": "Unknown"}, never left out and
    never sent as 0. If a capture field with gate = Blocks is Unknown,
    the gateway does not run the task. It shows the Missing Inputs entry
    instead, except for tasks whose purpose is to find that value.

3.  **Document extraction proposals.** Where
    capture_field.ai_extractable is true, an AI task may propose a value
    with a citation, for example:

    - evaluated-price rule and responsiveness criteria (EST-04, EST-05);

    - wage-decision identifier and modification (EST-06);

    - form edition required (EST-12);

    - bid validity period and bid-security requirement (EST-05).

The proposal lands as Not verified with provenance DocumentExtracted. It
becomes usable only when a person accepts it in the Review panel (10.4).
Regulatory values from the model's own knowledge are never accepted as
verified, and no web-search result clears a regulatory_check without the
user recording the check.

4.  **EST-02 becomes the Missing Inputs task.** It merges three things
    into one prioritized list (Estimating §1 "one prioritized request";
    Takeoff §1 numbered list with defaults):

    - the registry gaps;

    - the AI tasks' missing_inputs;

    - the solicitation's requirements.

Each entry states the default the program will use if the input stays
unanswered and the input is not a gate (as the Takeoff intake does). The
list is what the user sees. AI never contacts the buyer, a prime or a
supplier for the value. Questions to outside parties are drafted as RFIs
(T8) for authorized release (Estimating §3.2, §4).

5.  **The checkpoint report (EST-14)** includes the open Missing Inputs
    with owners and blocked steps, which replaces the prompts' chat
    checkpoint (Estimating §5; Purchasing §1).

6.  **Company setup via "Generate with AI" (7.2)** follows the Workflow
    Design rule. Any company field left blank is listed as an assumption
    and stays Unknown. AI-proposed company values are proposals the
    Administrator accepts or rejects (Estimating §1).

## 5. Cross-cutting rules engine

The rules the three prompts repeat are enforced once, in a shared
bidsuite.rules Python package used by the web pages, the API and the
background worker alike, so no module and no AI response can bypass
them.

### 5.1 Values that can be Unknown

Every quantity, price, date and duration is stored as a Tracked value,
never a bare number:

from dataclasses import dataclass  
from datetime import date  
from decimal import Decimal  
from enum import StrEnum  
from typing import Callable  
  
class Marker(StrEnum):  
NONE = ""  
UNKNOWN = "Unknown"  
NOT_VERIFIED = "Not verified"  
NOT_APPLICABLE = "Not applicable"  
KNOWN_ZERO = "Known zero"  
  
@dataclass(frozen=True)  
class Tracked:  
value: Decimal \| None  
marker: Marker  
source_ref: str \| None = None  
as_of: date \| None = None  
reason: str \| None = None  
  
@property  
def usable(self) -\> bool:  
return self.value is not None and self.marker in (Marker.NONE,
Marker.KNOWN_ZERO)  
  
@classmethod  
def unknown(cls, reason: str) -\> "Tracked":  
return cls(None, Marker.UNKNOWN, reason=reason)  
  
\# Not applicable (with a reason) is the identity for + and -;  
\# it is never silently used as a factor. Division by zero or Unknown
gives Unknown.  
def \_check(self) -\> None:  
if self.marker in (Marker.NOT_APPLICABLE, Marker.KNOWN_ZERO) and not
self.reason:  
raise ValueError(f"{self.marker} requires a reason")  
  
def \_weakest(self, other: "Tracked") -\> Marker:  
return (Marker.NOT_VERIFIED if Marker.NOT_VERIFIED in (self.marker,
other.marker)  
else Marker.NONE)  
  
def \_additive(self, other: "Tracked", op: Callable\[\[Decimal,
Decimal\], Decimal\]) -\> "Tracked":  
self.\_check(); other.\_check()  
na = Marker.NOT_APPLICABLE  
if self.marker == na and other.marker == na:  
return Tracked(None, na, reason="all components not applicable")  
if other.marker == na:  
return self  
if self.marker == na:  
return other if op(Decimal(0), Decimal(1)) \> 0 else other.negate()  
if self.value is None or other.value is None:  
return Tracked.unknown("an operand is Unknown") \# never zero  
return Tracked(op(self.value, other.value), self.\_weakest(other),
source_ref="calculated")  
  
def \_multiplicative(self, other: "Tracked", op) -\> "Tracked":  
self.\_check(); other.\_check()  
if Marker.NOT_APPLICABLE in (self.marker, other.marker):  
raise NotApplicableFactor("a Not applicable value cannot be a factor")  
if self.value is None or other.value is None:  
return Tracked.unknown("an operand is Unknown")  
return Tracked(op(self.value, other.value), self.\_weakest(other),
source_ref="calculated")  
  
def negate(self) -\> "Tracked":  
return self if self.value is None else Tracked(-self.value, self.marker,
self.source_ref,  
self.as_of, self.reason)  
  
def \_\_add\_\_(self, o): return self.\_additive(o, lambda a, b: a +
b)  
def \_\_sub\_\_(self, o): return self.\_additive(o, lambda a, b: a -
b)  
def \_\_mul\_\_(self, o): return self.\_multiplicative(o, lambda a, b: a
\* b)  
def \_\_truediv\_\_(self, o):  
if o.value == 0 and o.marker != Marker.NOT_APPLICABLE:  
return Tracked.unknown("division by zero") \# matches Product 3 T5 labor
hours  
return self.\_multiplicative(o, lambda a, b: a / b)

In the database each tracked value is a column pair stored by a custom
Django field (qty numeric(18,4), qty_marker text, plus source and as-of
columns), with a check constraint that a NULL value must carry a marker.

- Arithmetic on an Unknown operand yields Unknown, never zero. Totals
  that include an Unknown are shown as **Known subtotal** with an
  unpriced count, never as a complete total.

- KnownZero and NotApplicable must be set explicitly with a reason.

A component marked NotApplicable with a reason counts as complete and
adds nothing to a sum (for example freight N/A on a delivered cost), so
a total of known values plus N/A components is complete. N/A as a factor
in a product or quotient is an error, not a silent zero. Subtraction and
division follow the same rules, so labor hours, differences and margin
are tracked too.

- Database columns are paired (qty, qty_marker, qty_source, qty_asof),
  with a CHECK constraint that a NULL value requires a marker.

### 5.2 Evidence classes

Each stored fact carries one class from Estimating §4 / Purchasing §0:
VerifiedSource, Calculation, Judgment (requires basis, owner, approver)
or OpenItem. AI output enters as NotVerified until a person accepts it
against its cited source.

### 5.3 Status machines

| Module           | States                                                                                           | Transition rule enforced in code                                                                                                                                                                                                                                                                                                                             |
|------------------|--------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Bid (Estimating) | HOLD → READY FOR AUTHORIZED SUBMISSION → SUBMITTED → AWARDED / NOT AWARDED; WITHDRAWN            | READY only when the release checklist passes and every required approval record exists; SUBMITTED only with a receipt-evidence attachment; AWARDED/NOT AWARDED only with an attached notice or tabulation; WITHDRAWN only with an approval record by the Authorized Official designation and a withdrawal evidence file. Any open material item forces HOLD. |
| Takeoff workbook | DRAFT, NOT READY FOR QUOTING → READY FOR QUOTING                                                 | All in-scope items have a quantity or open RFI; all QA checks pass or are explained; Assumptions complete                                                                                                                                                                                                                                                    |
| PO / subcontract | HOLD → READY FOR AUTHORIZED RELEASE → RELEASED → CLOSED; WITHDRAWN                               | RELEASED only with issuance evidence                                                                                                                                                                                                                                                                                                                         |
| Submittal        | HOLD → READY FOR AUTHORIZED RELEASE → SUBMITTED → CLOSED; WITHDRAWN (+ normalized filter status) | SUBMITTED only with receipt evidence; approval only from a reviewer action record                                                                                                                                                                                                                                                                            |

A Conditional flag can sit on any recommendation and must list the
missing evidence.

*An AWARDED bid has an award-setup record (7.12) that must be accepted
before Purchasing's Initial Build (gate G-14). A PO or subcontract
reaches READY FOR AUTHORIZED RELEASE only when its release checklist
(9.8) passes (gate G-15).*

### 5.4 Material test and human gates

- "Material" = affects responsiveness, eligibility, a certification or
  representation, bid security, legal or ethical compliance, or
  cost/schedule beyond the company threshold (post-award: contract
  compliance replaces responsiveness and bid security). If no threshold
  is set, the item's materiality is Unknown and the program prompts for
  the threshold (captured in 4D.3 and 4D.4 A; gate G-1).

- Human-only actions (Guide §8) are buttons that create an
  ApprovalRecord (action, official's name and role, date, evidence
  file). The AI layer has no API to create these records. Approval
  authority comes from the role table, not from typed text.

### 5.5 Data-handling gate

- Each project records information categories (Proprietary quotes, FCI,
  CUI, Export-controlled) and a data-approval record (approver, date).
  With no record, all AI calls for that project are blocked.

Precedence: the most restrictive answer wins. An AI call runs only when
(1) the install-time policy allows AI for every information category on
the inputs, (2) the bid has a data-approval record covering those
categories, and (3) for CUI or export-controlled inputs, the bid's AI
connector carries the CUI/ITAR mark (10.0). A per-bid record can never
widen the install-time policy. An install-time "No" for CUI overrides
any per-bid approval.

- Documents marked classified cannot be imported (user attestation at
  import; the program cannot detect classification itself).

- Documents or fields tagged CUI or export-controlled are flagged
  SearchRestricted; the AI gateway refuses web-search tools for them and
  the field shows "Not verified – search restricted".

- Supplier quotes are tagged Confidential and never included in AI
  requests about another supplier.

*The data-approval record also holds the compliance statements the
standalone app asks for, C1 to C7: category confirmed against the files'
markings; nothing classified; distribution and NDA terms allow storage
and processing; storage allowed for the category; the bid's connector
approved for the category; CUI safeguards (CUI and export-controlled
bids); export-control access (export-controlled bids). A bid-team member
ticks them, a person with the Compliance Officer designation approves,
and the approval is tied to a fingerprint of the category, the connector
and the ticks: any later change makes it stale and blocks upload and AI
again until it is approved anew. Each drawing upload also needs its own
marking tick (8.1 step 2). The wording of C1 to C7 is the company's to
set in company settings. Test AT-AI2.*

### 5.6 Ethics guards

Basis: Partly sourced – Estimating §4 ethics rules; extension –
competitor-name flag (design choice); see 2.1.

The program offers no feature to share one supplier's price with
another, flags quote-leveling notes containing competitor names, and
routes items tagged "possible conflict / improperly received" to the
Ethics Reviewer before they can be used in pricing.

*Release check 17 (extension): before release, the Authorized Official
records that the price was arrived at independently, without
consultation or agreement with other offerors, and that no competitor or
source-selection information was improperly obtained or used. The record
is an approval record. Where the solicitation includes its own
certificate, the check points to that T1 row instead. Test AT-R4.*

*The Ethics Reviewer route also covers Purchasing. Any User may raise a
purchasing Exception of category Ethics concern (possible kickback or
gratuity, conflict of interest, or improperly received information) on a
vendor, quote or package. The record is visible only to the person who
raised it, the Ethics Reviewer and the audit log; a package it names
cannot reach READY FOR AUTHORIZED RELEASE while it is open. The Ethics
Reviewer records the decision with a reason. Whether anything must be
reported outside the company is decided under company policy and the
contract's clauses, never by the program. Test AT-P25.*

## 6. Shared data model and Item ID scheme

One PostgreSQL database holds every bid, takeoff and post-award
purchasing record, linked by permanent Item IDs; this removes the
copy-between-chats handoffs the user guide describes.

### 6.1 Core shared tables

| Table           | Purpose                                                                                                                                             | Key              |
|-----------------|-----------------------------------------------------------------------------------------------------------------------------------------------------|------------------|
| project         | Name, location, owner/agency, funding, role, contract no.                                                                                           | project_id       |
| company_profile | Roles, people, thresholds, data-approval record (from Workflow Design setup)                                                                        | singleton        |
| document        | Document register (T2) shared by all modules; also the takeoff Sheet Register parent and Purchasing Sources. Columns per Product 3 Word T2 (7.4c)   | bid_id + doc_id  |
| item            | Permanent Item ID registry, unique per bid                                                                                                          | bid_id + item_id |
| item_revision   | Revision history per item (revision tag, changed fields, source doc)                                                                                | item_id + rev    |
| rfi             | One RFI log (T8) for takeoff and estimating, carried into Purchasing Exceptions with original IDs. Columns per Product 3 Word T8 (7.4c)             | bid_id + rfi_id  |
| approval_record | Human approvals with official, role, date, evidence                                                                                                 | approval_id      |
| change_log      | Every meaningful change: timestamp, record, field, old, new, reason, source; also bid_id, record_type and record_id, checked per record type (9.2b) | change_id        |
| ai_call_log     | Every AI request/response hash, model, task, user, project, tokens                                                                                  | call_id          |
| attachment      | Evidence files (receipts, notices, quotes) stored inside the project folder                                                                         | attachment_id    |

### 6.2 Item ID rules

- Format: \<PKG\>-\<NNNN\> assigned by the Takeoff module (for example
  03-0012 for a Division 03 line). The package prefix comes from the
  cost-code system chosen at takeoff intake.

- Items created in estimating with no takeoff line get the suffix -EST;
  items created in purchasing get -PUR; assembly components reference a
  parent_item_id.

- IDs are immutable. The item table has no UPDATE path for item_id;
  deletes are replaced by status = Superseded. Revisions add an
  item_revision row and never renumber.

- No screen or export uses row numbers as identifiers; imports match by
  header name and Item ID.

*Item IDs such as 23-0001 or SVC-0001 recur on every bid, so the item
key is composite (bid_id, item_id); an Item ID is unique within its bid
and permanent. Every key that identifies a bid is uuid throughout
Sections 6 and 7.4. Every reference to an item carries bid_id with it,
including in Purchasing (Section 9). A human-readable bid number is
stored separately on bid.bid_no.*

-- Created by a Django migration; the trigger is added with RunSQL.  
-- Composite key (bid_id, item_id); bid_id is uuid everywhere.  
CREATE TABLE item (  
bid_id uuid NOT NULL REFERENCES bid(bid_id),  
item_id text NOT NULL, -- immutable; unique within the bid  
origin text NOT NULL CHECK (origin IN ('TAKEOFF','EST','PUR','SVC')),  
parent_item_id text, -- same bid as the child  
work_package text,  
cost_code text,  
description text NOT NULL,  
status text NOT NULL DEFAULT 'Active' CHECK (status IN
('Active','Superseded')),  
current_rev text NOT NULL,  
created_at timestamptz NOT NULL DEFAULT now(),  
created_by integer NOT NULL REFERENCES auth_user(id),  
PRIMARY KEY (bid_id, item_id),  
FOREIGN KEY (bid_id, parent_item_id) REFERENCES item(bid_id, item_id)  
);  
  
CREATE FUNCTION item_id_immutable() RETURNS trigger LANGUAGE plpgsql AS
\$\$  
BEGIN  
IF NEW.item_id \<\> OLD.item_id OR NEW.bid_id \<\> OLD.bid_id THEN  
RAISE EXCEPTION 'Item IDs are permanent';  
END IF;  
RETURN NEW;  
END \$\$;  
  
CREATE TRIGGER item_id_immutable BEFORE UPDATE ON item  
FOR EACH ROW EXECUTE FUNCTION item_id_immutable();

## 7. Estimating module (coded from Appendix A, Products 1–4)

The estimating module is built directly from the Workflow Design
outputs: the operating table (A3) becomes data that drives a step
engine, the templates (A4) become tables and grids, the routing table
(A2) becomes pricing strategy classes, and the workflow tests (A5)
become acceptance tests.

### 7.1 Derivation map

| Appendix A product                                                           | Becomes in the program                                                                 |
|------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|
| A1 Process map (Product 1)                                                   | Read-only "Bid Map" view showing the bid's current step, swimlane owner and open gates |
| A2 Routing table (Q1–Q4) (Product 2 §A–B)                                    | bid_routing table + PricingStrategy implementations (7.5)                              |
| A3 Operating table, steps 0–10 (Product 2 §C, p.3)                           | StepDefinition seed data + StepEngine (7.3)                                            |
| A3 Roles (Product 2 §C, roles to confirm)                                    | role and person tables; Second Reviewer ≠ preparer enforced                            |
| A4 T1–T12 and T5-S templates (Product 3 workbook and Word set)               | Tables in 7.4, each with a grid screen and matching .xlsx export sheet                 |
| A4 T12 release checks (Product 3 Word; checks 1 to 21, listed in Appendix A) | Seeded release_check rows for every new bid                                            |
| A5 WT-1, WT-2, WT-3 (Product 4)                                              | Automated acceptance tests AT-E1 to AT-E3 (Section 11)                                 |
| A5 Assumptions (Products 1–4, "Unknown" lists)                               | Install-time and bid-start settings (4B)                                               |

### 7.2 Company setup (install wizard and Administrator settings)

The Workflow Design chat is replaced by the install wizard and the
Administrator's **Company settings** page (4B): business units, roles
and designations, thresholds, cost codes, rates and templates are stored
once and used by every bid. Blank fields stay Unknown and appear on an
Assumptions page. An optional **Generate with AI** button sends the
company context to the Workflow Design prompt and loads any returned
template changes as proposals the Administrator accepts or rejects.

The Generate with AI helper is AI task CFG-01 Company setup draft. It
has its own prompt template (10.2a) and runs through the AI gateway like
every other task. It sends only the company settings fields on the page
and the Administrator's notes: never bid data, uploaded documents, FCI
or CUI. It runs only when the install-time data-handling approval allows
AI and an AI connector is enabled (4B, 10.0, 5.5). It returns proposed
company values and template changes, each marked Not verified and naming
the field it would fill; blank fields stay Unknown and stay on the
Assumptions page. Nothing is saved until the Administrator accepts each
proposal in the Review panel (10.4). Built in block B29; test AT-E24.
Requested by the design owner on 2026-11-25 (origin U).

### 7.3 Step engine

The ten A3 steps (plus step 0, the data gate) are stored as seed data,
not hard-coded screens, so a company can edit owners and failure actions
without a rebuild.

from dataclasses import dataclass  
from typing import Protocol  
from django.db import models  
  
@dataclass(frozen=True)  
class StepDefinition: \# seeded from Appendix A3; editable by
Administrators  
number: int  
name: str  
accountable_designation: str \# e.g. "Pricing Approver"  
ai_task: str  
inputs: tuple\[str, ...\]  
outputs: tuple\[str, ...\]  
approval_evidence: str  
acceptance_test_id: str  
failure_action: str  
runs_parallel_with: tuple\[int, ...\]  
required_before_price_approval: bool  
  
class StepState(models.TextChoices):  
NOT_STARTED = "not_started"  
IN_PROGRESS = "in_progress"  
AWAITING_APPROVAL = "awaiting_approval"  
ACCEPTED = "accepted"  
FAILED = "failed"  
REOPENED = "reopened"  
  
class AcceptanceTest(Protocol): \# one class per A3 "Acceptance test"
cell  
id: str  
def evaluate(self, ctx: "BidContext") -\> "TestResult": ...  
  
class StepEngine:  
def try_accept(self, bid, step: int, approval: "ApprovalRecord") -\>
"TestResult":  
"""Runs the step's test; the approving user must hold the step's
designation on this bid."""  
def reopen(self, bid, change: "ChangeEvent") -\> None:  
"""Applies the reopen_rule rows above to the rows the change
affects."""  
def compute_status(self, bid) -\> "BidStatus":  
"""HOLD unless every gate in 5.3 is met."""

Reopen rules (A1 Product 1 step key and map; A3 Product 2 p.3; A5
Product 4 WT-1), seeded as reopen_rule rows from the accepted defaults
Q5 to Q8 (Appendix B). They are protected settings: a change on the
Defaults page takes effect only after a second person approves it. Only
the rows each change affects are reopened (Estimating §3.9); EST-13
proposes them and a person confirms:

| **Trigger**                      | **Steps reopened**                                               | **Approvals cleared**                                                                   | **Source**                                |
|----------------------------------|------------------------------------------------------------------|-----------------------------------------------------------------------------------------|-------------------------------------------|
| New addendum or SF 30 amendment  | 2, 4, 5, 6; also 3 when it changes legal, contract or wage terms | Approvals of the reopened steps; Pricing Approver approval; affected T12 release checks | Product 1; Product 2 p.3; Estimating §3.9 |
| Revised drawing                  | 2, 4, 5, 6 (affected rows)                                       | As above                                                                                | Product 1; Product 2 p.3                  |
| Late quote                       | 2, 4, 5, 6 (affected rows; normally 5 and 6)                     | As above                                                                                | Product 1; Product 2 p.3                  |
| Wage-decision modification       | 3 and 6, plus 2 for the affected compliance rows                 | Contracts Lead determination; Pricing Approver approval                                 | Product 4 WT-1; Product 2 p.3             |
| Any change to the approved price | 6 and 7                                                          | Pricing Approver approval; affected T12 release checks                                  | Product 2 p.3; Estimating §3.9            |
| Bid type change (4D.4 A)         | 3, and the release checks the bid type selects                   | Contracts Lead determinations of the affected screens; affected T12 release checks      | Extension, 2026-11-26 (2.1)               |

***The three sources differ:** Product 1 says 2, 4, 5 and 6 for an
addendum, revised drawing or late quote; Product 2 lists the same steps
and adds wage modifications and price changes as triggers; Product 4
WT-1 says a wage SF 30 reopens 3 and 6. The table takes Products 1–2 as
the base set and adds Product 4's step 3 for wage and legal changes
(accepted defaults, Appendix B Q5 to Q8).*

*Late-addendum escalation. When an addendum or SF 30 arrives inside the
bid's late-change window (company setting; default 72 hours before the
deadline, accepted 2026-11-24), the program places a decision in the Bid
Manager's Approvals inbox: rework and re-approve; ask the buyer for an
extension (drafted as an RFI for authorized release); or no-bid or
withdraw. The second review then covers only the rows the change
reopened (EST-13 lists them), and the Pricing Approver re-approves the
price. No control is skipped: the decision orders the work and records
who chose. Test AT-E13.*

Example acceptance test for step 6:

class Step6ReconcilesToBidForm:  
id = "AT-S6"  
\# Differences the buyer's rules make legitimate (Est. prompt 3.6;
design 7.7).  
\# Accepted list (Appendix B Q4); every other non-zero difference
fails.  
ALLOWED = {"BaseVsEvaluated", "EvaluatedVsMaxPotential",
"BuyerRounding",  
"OwnerVsInternalQuantity"}  
  
def evaluate(self, c: "BidContext") -\> "TestResult":  
fails = \[\]  
for line in c.bidform_lines:  
if not line.in_evaluated_total:  
continue  
if not line.selling_price.usable:  
fails.append(f"Bid line {line.bid_line}: price Unknown")  
elif not line.difference.usable:  
fails.append(f"Bid line {line.bid_line}: difference Unknown")  
elif line.difference.value != 0 and not self.\_explained(line):  
fails.append(f"Bid line {line.bid_line}: difference
{line.difference.value} "  
"has no approved explanation in an allowed category")  
if not c.evaluated_total.usable:  
fails.append("Evaluated total Unknown")  
return TestResult.failed(fails) if fails else TestResult.passed()  
  
def \_explained(self, line) -\> bool:  
return (line.difference_category in self.ALLOWED  
and bool(line.explanation)  
and line.explanation_approval is not None \# ApprovalRecord  
and line.explanation_approval.designation == "Pricing Approver")

*AT-S6 passes a line when the difference is zero, or when the difference
is in an allowed category, carries an explanation, and has a Pricing
Approver approval record. An Unknown difference fails. Products 2 and 4
describe a strict test (estimate = approved price = bid lines =
evaluated total), so the allowed-category list is deliberately narrow
(Appendix B Q4).*

### 7.3a Qualifications-only bids

*Handling for qualifications-only phases (Estimating prompt §1, §2,
§3.8; Product 4 WT-2).*

#### 7.3a.1 What the sources require

| **Source**       | **Text**                                                                                                                                                                                                                                                                                                               | **Use**                                                           |
|------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------|
| Estimating §1    | "In a qualifications-only phase, deliver the requested qualifications and carry the pricing work forward."                                                                                                                                                                                                             | No price is released; pricing work continues as draft and is kept |
| Estimating §2 Q2 | "qualifications-based shortlisting, two-phase procurements … Identify which phase asks for price"                                                                                                                                                                                                                      | The phase decides whether price is required                       |
| Estimating §3.8  | "Prepare … qualifications, experience, … and past-performance content only as requested and supported. Map each evaluation factor to a specific response and its evidence."                                                                                                                                            | The qualification package and the factor-to-evidence map          |
| Estimating §4    | "Cite … factual proposal claims to a precise source"; "Never invent … project histories"                                                                                                                                                                                                                               | Every qualification claim needs evidence                          |
| Product 2 §A Q2  | "Sets deliverables per phase"                                                                                                                                                                                                                                                                                          | Phase-specific package index                                      |
| Product 4 WT-2   | Phase 1: qualifications and technical approach only, mapped to evaluation factors with evidence; no price. Hold if "a past-performance or capability claim without supporting evidence; CUI handling not approved". "Phase 1 and Phase 2 are separate bid versions; the Phase 1 package index contains no price item." | Hold conditions, versioning, package rule, AT-E2                  |
| User Guide §4    | Phase examples: "prequalification, RFQ, RFP, sealed bid, best and final offer"                                                                                                                                                                                                                                         | Phase list                                                        |

#### 7.3a.2 How the system knows

- procurement_phase (4D.4 A) set to **Prequalification**,
  **QualificationsOnly** or **Phase1** makes the bid version a
  **qualifications-only version**. price_required_this_phase defaults to
  false for these phases.

- The Bid Coordinator must confirm that value against the solicitation
  at step 2, with a T1 row citing where the solicitation says what this
  phase requests (Estimating §2: "Read what an 'RFQ' actually
  requests").

- EST-04 (route) may propose the phase from the solicitation text. The
  proposal is Not verified until accepted.

- **Phase is a property of the bid version, not the bid**. A two-phase
  competition is one bid with:

  - version 1, reason Phase1, qualifications-only;

  - version 2, reason Phase2, priced, created only if the bid is
    short-listed.

#### 7.3a.3 Step applicability (overrides the 7.3b seed for qualifications-only versions)

| **Step**                       | **Priced version** | **Qualifications-only version**                                                                                                                                                   |
|--------------------------------|--------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 0 Data gate                    | Required           | Required. CUI handling approval is a hold condition (WT-2).                                                                                                                       |
| 1 Intake and bid/no-bid        | Required           | Required. The decision is to pursue this phase (WT-2: the Bid Manager decides Phase 1 and, if short-listed, Phase 2).                                                             |
| 2 Compliance matrix            | Required           | Required. T1 rows for this phase's deliverables; later-phase obligations are kept with due_phase and carried forward.                                                             |
| 3 Legal and contract checks    | Required           | Required for eligibility, registration, set-aside, DFARS/CMMC screens that the phase evaluates (WT-2); price-only screens may be marked "Not applicable this phase" with a reason |
| 4 Scope and takeoff            | Required           | Optional, carried forward. Needed only where the technical approach relies on it                                                                                                  |
| 5 Quotes and leveling          | Required           | Optional, carried forward. Quote packages may not be released for a no-price phase unless the Bid Manager approves (extension).                                                   |
| 6 Estimate and reconcile       | Required           | Optional draft, carried forward. AT-S6 not run.                                                                                                                                   |
| 7 Price challenge and approval | Required           | **Replaced by** a qualifications review: the Second Reviewer (not the preparer) checks each claim's evidence and the factor map. No Pricing Approver approval.                    |
| 8 Buyer's package              | Required           | Required: the qualification package (T11) with no price item                                                                                                                      |
| 9 Release and receipt          | Required           | Required, unchanged (Authorized Official; SUBMITTED only with receipt)                                                                                                            |
| 10 Closeout                    | Required           | Required: phase outcome recorded (B.5)                                                                                                                                            |

#### 7.3a.4 What reaches READY FOR AUTHORIZED SUBMISSION without a price

READY is reached when all of the following hold:

- **Steps accepted:** 0, 1, 2, 3, 8, and the step 7 qualifications
  review.

- **Factor map complete:** every evaluation factor of this phase is
  mapped to a response and evidence (B.6).

- **Claims supported:** no qualification claim lacks evidence.

- **No price in the package:** the T11 package index for the version has
  no is_price_item = true row (7.4c extension). A trigger rejects adding
  one while price_required_this_phase = false.

- **T12 checks:**

| **T12 check**                                 | **Qualifications-only version**                                                                   |
|-----------------------------------------------|---------------------------------------------------------------------------------------------------|
| 1 Amendments acknowledged                     | Applies                                                                                           |
| 2 Posting rechecked                           | Applies                                                                                           |
| 3 No material Not verified T1 rows            | Applies                                                                                           |
| 4 Second review by a non-preparer             | Applies (the qualifications review)                                                               |
| 5 Final price approved                        | **N/A, reason "no price in this phase"** (seeded)                                                 |
| 6 Bid guarantee meets the solicitation's rule | **N/A** unless the phase requires bid security; then it applies                                   |
| 7 Legal name, UEI, SAM.gov                    | Applies on Federal and Defense bids                                                               |
| 8 Reps and certs                              | Applies on Federal and Defense bids                                                               |
| 9 CMMC and flowdowns                          | Applies on Federal and Defense bids, and wherever the solicitation requires CMMC or an assessment |
| 10 Form editions                              | Applies                                                                                           |
| 11 Format, page limits, copies                | Applies                                                                                           |
| 12 Delivery and time zone                     | Applies                                                                                           |
| 13 Signed by Authorized Official              | Applies                                                                                           |

**Seed check 14 (from Product 4 WT-2), "Every qualification,
past-performance and capability claim has cited evidence", applies to
qualifications-only versions and to any priced version whose package
includes qualification content. How checks 15 to 21 apply to a
qualifications-only version is Unknown: the sources give no rule (11.5
item 20).**

- **Draft pricing does not block READY**: unpriced estimate lines,
  Unknown GMP components, and so on. It stays in the version and is
  copied forward (gate G-11).

#### 7.3a.5 Status and outcome

- **Statuses.** The Estimating §5 statuses apply unchanged to each
  version: HOLD → READY FOR AUTHORIZED SUBMISSION → SUBMITTED. The
  sources define no "short-listed" status, so the outcome of a
  qualifications phase is recorded, not turned into a new status (design
  choice, R-15 origin D):

| **Outcome**                          | **Evidence**                | **Version status**                                                                    | **Next**                                                                                                          |
|--------------------------------------|-----------------------------|---------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------|
| Short-listed / invited to next phase | Written notice (attachment) | stays SUBMITTED, outcome = Shortlisted                                                | "Start next phase" creates the Phase 2 version, copying the carried-forward data with provenance and no approvals |
| Not short-listed                     | Written notice              | NOT AWARDED (Estimating §5: "a tabulation or written notice showing you did not win") | Step 10 closeout                                                                                                  |
| No notice yet                        | —                           | SUBMITTED, outcome Unknown                                                            | Deadline reminder (11.6)                                                                                          |
| Withdrawn                            | Authorized Official record  | WITHDRAWN                                                                             | —                                                                                                                 |

- **Bid-level status** shown on My Bids is the latest version's status,
  plus a phase badge ("Phase 1 – Shortlisted").

#### 7.3a.6 Data model

ALTER TABLE bid_version ADD COLUMN procurement_phase TEXT NOT NULL
DEFAULT 'SealedBid'  
CHECK (procurement_phase IN
('Prequalification','QualificationsOnly','RFQ','RFP','SealedBid','BAFO',  
'Phase1','Phase2','NegotiatedRevision')),  
ADD COLUMN price_required boolean NOT NULL, -- 4D
price_required_this_phase, confirmed at step 2  
ADD COLUMN price_required_confirmed_req_id TEXT, -- T1 row citing the
solicitation  
ADD COLUMN phase_outcome TEXT CHECK (phase_outcome IN
('Shortlisted','NotShortlisted','Unknown')),  
ADD COLUMN phase_outcome_doc_id TEXT;  
-- Evaluation factors and the factor-to-evidence map (Estimating §3.8;
EST-12 output)  
CREATE TABLE evaluation_factor (bid_id uuid, version_id uuid REFERENCES
bid_version, factor_id TEXT,  
factor TEXT NOT NULL, source_req_id TEXT, weight_or_order TEXT, PRIMARY
KEY (bid_id, version_id, factor_id));  
CREATE TABLE qualification_claim (bid_id uuid, version_id uuid
REFERENCES bid_version, claim_id TEXT,  
factor_id TEXT, claim TEXT NOT NULL,  
claim_type TEXT CHECK (claim_type IN
('PastPerformance','Capability','Experience','Personnel','Certification','TechnicalApproach','Other')),  
evidence_attachment_id TEXT, evidence_source TEXT, project_ref TEXT, --
a real project record, never invented (Estimating §4)  
pkg_item_id TEXT, reviewed_by TEXT, reviewed_at timestamptz,  
marker TEXT, -- Not verified until evidence is attached and reviewed  
PRIMARY KEY (bid_id, version_id, claim_id),  
FOREIGN KEY (bid_id, version_id, factor_id) REFERENCES
evaluation_factor(bid_id, version_id, factor_id));  
-- Trigger: INSERT/UPDATE on package_item with is_price_item = true
fails when bid_version.price_required = false.

**AI tasks:**

- **EST-12 (package draft)** produces the factor map and draft responses
  only from supplied company records. Any claim without a cited source
  is returned in missing_inputs (4D.7), never drafted as fact.

- **EST-02** lists the missing evidence as Missing Inputs with an owner.

#### 7.3a.7 Acceptance tests

| **Test**                                | **Pass condition**                                                                                                                                                      |
|-----------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| AT-E2                                   | Phase 1 and Phase 2 are separate versions; the Phase 1 package index has no price item; Phase 2 volumes are separate; CUI with no CUI/ITAR-marked connector disables AI |
| AT-Q1 Qualifications-only reaches READY | A Prequalification version with steps 0–3, 8, the qualifications review and T12 (with 5 and 6 N/A) complete reaches READY while its estimate lines are Unknown          |
| AT-Q2 No price item                     | Adding a price item to a version with price_required = false is rejected                                                                                                |
| AT-Q3 Unsupported claim holds           | One qualification claim with no evidence keeps the version on HOLD (T12 check 14 fails), as in WT-2                                                                     |
| AT-Q4 Phase not confirmed               | With price_required not confirmed by a T1 row, step 2 cannot be accepted                                                                                                |
| AT-Q5 Carry forward                     | "Start next phase" on a Shortlisted version creates a priced version with draft pricing copied, no approvals copied, and T12 check 5 re-enabled                         |
| AT-Q6 Not short-listed                  | A written notice of non-selection moves the version to NOT AWARDED and opens step 10                                                                                    |

### 7.3b Step parallelism and the price-approval gate (R-3)

*Reconciles Product 1 and Product 2 (accepted defaults, Appendix B Q9
and Q10).*

**Conflict:**

- **Product 1** (map and "How to read it"): after the bid decision,
  steps 2, 3, 4 and 5 "all run at the same time and feed the estimate".

- **Product 2 p.3:** "steps 2 and 3 run together after step 1;
  takeoff (4) and quotes (5) run in parallel once the scope map exists".
  It also says "Must finish before price approval: steps 2 through 7".

Reconciliation: the two can be reconciled once start conditions are
separated from parallelism. Steps 2, 3 and 4 may all start once the step
1 bid decision is recorded. Step 5 may start only once step 4 has
produced a scope map, because Product 2 is the operating table and is
more specific; quote packages need a scope. After that, 4 and 5 run
alongside 2 and 3, which is Product 1's picture. Nothing in Product 1
forbids 5 waiting for the scope map, so the stricter Product 2 condition
governs.

**"Before price approval":** Product 2's "2 through 7" includes step 7,
which is itself the price-approval step. The rule is coded as follows:

- steps 2–6 are accepted;

- the Second Reviewer's review record exists (step 7 part 1);

- then the Pricing Approver may approve (step 7 part 2).

Product 1's map has the same order: S6 → S7 second review → D7 price
approved.

\# Seed values for StepDefinition (7.3), with start_after.  
@dataclass(frozen=True)  
class StepDefinition:  
...  
runs_parallel_with: tuple\[int, ...\]  
start_after: tuple\[str, ...\] \# step numbers or named outputs that
must exist first  
required_before_price_approval: bool  
  
SEED = {  
0: dict(start_after=(), runs_parallel_with=(),
required_before_price_approval=True),  
1: dict(start_after=("step:0",), runs_parallel_with=(),
required_before_price_approval=True),  
2: dict(start_after=("decision:bid",), runs_parallel_with=(3, 4, 5),
required_before_price_approval=True),  
3: dict(start_after=("decision:bid",), runs_parallel_with=(2, 4, 5),
required_before_price_approval=True),  
4: dict(start_after=("decision:bid",), runs_parallel_with=(2, 3, 5),
required_before_price_approval=True),  
5: dict(start_after=("output:scope_map",), runs_parallel_with=(2, 3, 4),
required_before_price_approval=True),  
6: dict(start_after=("step:2", "step:3", "step:4", "step:5"),
runs_parallel_with=(), required_before_price_approval=True),  
7: dict(start_after=("step:6",), runs_parallel_with=(),
required_before_price_approval=True), \# review, then approval  
8: dict(start_after=("decision:price_approved",), runs_parallel_with=(),
required_before_price_approval=False),  
9: dict(start_after=("step:8",), runs_parallel_with=(),
required_before_price_approval=False),  
10: dict(start_after=("status:SUBMITTED",), runs_parallel_with=(),
required_before_price_approval=False),  
}

**Further rules:**

- **Step 6** may be worked on early, with draft lines, while 2–5 are
  open. It can be \*accepted\* only after 2–5 are accepted (Product 2
  step 6 input "T4–T6", i.e. takeoff, estimate and quotes).

- **Qualifications-only phase** (gate G-3): steps 5–7 are not required
  for READY, and their start_after entries are not enforced.

- **Step 7 failure:** "Return to steps 4–6" (Product 2 step 7) reopens
  4, 5 and 6 and clears their approvals.

*Step 5 may also start from a preliminary scope map built at step 2 from
the specification sections and the bid form (start_after becomes
output:scope_map or output:preliminary_scope_map). Trade packages
released from it carry revision P1. When step 4's scope map differs,
each affected package gets a new revision, the quote distribution log
(7.4e) records who received it, and quotes against the old revision are
flagged covers_revision = No until confirmed. Step 6 still cannot be
accepted before step 4. Test AT-E12.*

**Tests:**

- **AT-E5:** step 5 cannot start before a scope map exists.

- **AT-E6:** the Pricing Approver cannot approve before steps 2–6 are
  accepted and a Second Reviewer record exists.

- **AT-E7:** a step 7 failure reopens steps 4–6.

### 7.3c Start a new bid from a past bid

Basis: Extension – user-decided (U), decided by the design owner on
2026-11-24 (not in source documents); see 2.1.

*A new bid can be opened quickly for work similar to a past bid. The
reusable data of the past bid is copied in as a starting point; nothing
about its progress is. The new bid is processed from the beginning,
exactly like a blank bid.*

Starting it. "Copy from a past bid" is a choice on My Bids and on the
first page of the bid-start wizard (4D.4). The User picks any bid
version they are allowed to see, in any status (including NOT AWARDED
and closed bids), then ticks which groups below to copy. Every group is
ticked by default except where noted. The wizard then runs as normal
with the copied answers filled in; each must still be confirmed.

What can be copied (as editable starting values):

- **Bid basics:** owner or agency, business unit, location, our role
  (prime, sub, joint venture) and the primes or partners, routing
  answers Q1–Q4, funding source, contract type and information
  categories. The new bid's information categories cannot be set lower
  than the past bid's while any copied record carries a FCI, CUI or
  export-control marking.

- **Bid team:** the people and their bid designations. Each person must
  still hold the designation in their account (4A); otherwise the slot
  is left empty.

- **Scope structure:** trade packages, the scope map and performer
  assignments (7.4f), cost codes, and the vendors or subcontractors
  invited per package (the distribution list, not their quotes).

- **Estimate structure:** estimate lines with description, unit, cost
  code, crew, production rate with its basis, and labor classification
  (T5); indirect and markup line items and percentages (T6). Quantities
  are not copied.

- **Wording:** assumptions, exclusions, clarifications and qualification
  text, each as a draft. Qualification claims keep their links to
  company evidence records but return to Not verified until reviewed
  again (7.3a).

- **Risk prompts (not ticked by default):** the past bid's risk-log rows
  (T9) as open rows to review, with no probability, cost or decision
  carried over.

What is never copied: the solicitation, addenda and every other uploaded
document; the document register (T2) and bid calendar (T3); compliance
rows (T1), which must come from the new solicitation; takeoff
measurements and quantities; supplier quotes, leveling, ROM values,
plugs and prices; the wage decision and every regulatory check; the
data-handling approval; any approval, review, release-check result, gate
result or step status; Missing Inputs; AI proposals; submission, award
and purchasing records; and the past bid's logs.

Reset rules. The new bid starts at step 0 with status HOLD, every step
not started and every gate (data gate, G-1 to G-18, QA, release,
receipt) evaluated afresh. No AI call or upload is allowed until the new
bid has its own data-handling approval. Copied values carry provenance
CopiedFromBid with the source bid, version and copy date, and the marker
Not verified until a person confirms or edits them on the step that uses
them. Company settings are taken fresh: labor rates come from the
current company rate card (the past bid's own changed labor rates, 4D.3,
are shown for reference only), and templates are copied from the current
Master Library version, not from the past bid. New Item IDs are issued
by the Item ID service for the new bid; the copied line keeps a
reference to the source line for history. Unit costs from the past bid
are not copied, but remain available through the history store (7.4e)
with their dates.

Records. The copy is logged on both bids ("copied to" / "copied from"),
with who copied it and which groups. The past bid is not changed in any
way. A user can only copy from a bid they can see, and copied files or
text keep their information-category markings.

Tests: AT-E14 (reset), AT-E15 (what is and is not copied), AT-E16
(markings and access).

### 7.4 Schema (from templates T1–T12)

Each template's columns map one-to-one to a table, created by Django
migrations in PostgreSQL; only the key and constraint lines are shown.
Every money, quantity, rate and duration column is declared as a Tracked
field (5.1), which creates value numeric(18,4), \_m marker, \_source and
\_asof columns; dates are date or timestamptz and flags are boolean. The
DDL is illustrative and the Django models in B17–B25 are authoritative;
and every table also carries created/updated user and timestamp columns.
\_m columns hold the Marker for the preceding value (5.1).

*Template numbers follow Product 3
(Estimating_Workflow_Product3_Takeoff_Estimate_Workbook.xlsx and
Estimating_Workflow_Product3_Templates_Word.docx), which Product 4 also
uses (Appendix B Q21). Product 2 uses an eleven-template numbering; the
crosswalk below maps one to the other.*

Template crosswalk (Product 3 numbering is authoritative):

| **Template**            | **Product 3 ID (this design)** | **Product 2 ID**        | **Table (7.4)**                                  | **Column source**       |
|-------------------------|--------------------------------|-------------------------|--------------------------------------------------|-------------------------|
| Compliance matrix       | T1                             | T1                      | compliance_req                                   | Product 3 Word T1       |
| Document register       | T2                             | T2                      | document (6.1)                                   | Product 3 Word T2       |
| Bid calendar            | T3                             | T3                      | calendar_event                                   | Product 3 Word T3       |
| Takeoff detail          | T4                             | – (Takeoff module, 8.2) | takeoff line (8.2)                               | Product 3 workbook T4   |
| Estimate                | T5                             | T4                      | estimate_line                                    | Product 3 workbook T5   |
| Service quote           | T5-S                           | –                       | service quote lines (7.11)                       | Product 3 workbook T5-S |
| Indirects and markups   | T6                             | T5                      | markup                                           | Product 3 workbook T6   |
| Quote leveling          | T7                             | T6                      | quote_level, level_adjustment                    | Product 3 workbook T7   |
| RFI log                 | T8                             | T7                      | rfi (6.1)                                        | Product 3 Word T8       |
| Risk log                | T9                             | T8                      | risk                                             | Product 3 Word T9       |
| Bid-form reconciliation | T10                            | T9                      | bidform_line                                     | Product 3 Word T10      |
| Package index           | T11                            | T10                     | package_item                                     | Product 3 Word T11      |
| Release checklist       | T12                            | T11                     | release_check (21 pre-loaded checks, Appendix A) | Product 3 Word T12      |

*Every bid_id is uuid; references to item are composite (bid_id,
item_id). Tables cover bid versions, primes, price-cut requests and JV
detail; allowances, exclusions, escalation, design basis and fees,
unresolved scope and GMP components. bidform_line has
difference-category, explanation-approval and unit-rate-basis columns,
using the column set of Product 3 Word template T10 (Bid-form
reconciliation).*

-- every numeric column is numeric(18,4) with an \_m marker; dates are
date/timestamptz; flags are boolean.  
-- compliance_req (T1), document (T2), calendar_event (T3), rfi (T8),
risk (T9), package_item (T11)  
-- and release_check (T12) are defined in 7.4c, aligned to the Product 3
Word templates, with per-bid composite keys.  
-- estimate_line, markup and quote_level columns aligned to Product 3
T5, T6, T7 (7.4b).  
-- every bid_id is uuid. (C-7): prime_name and jv_share replaced by
bid_prime and jv_detail.  
CREATE TABLE bid (bid_id uuid PRIMARY KEY, bid_no TEXT UNIQUE NOT NULL,
project_id TEXT NOT NULL, mode TEXT CHECK (mode IN ('LiveBid')),  
phase TEXT, due_utc timestamptz, due_tz TEXT NOT NULL, status TEXT NOT
NULL DEFAULT 'HOLD',  
role TEXT CHECK (role IN ('Prime','JV','Subcontractor')), bid_type TEXT
CHECK (bid_type IN ('Commercial','StateLocal','Federal','Defense')),
bid_type_confirmation TEXT REFERENCES approval_record,
current_version_id uuid); -- bid_type: 4D.4 A  
  
CREATE TABLE bid_routing (bid_id uuid PRIMARY KEY REFERENCES bid, --
A2  
q1_buyer TEXT, q2_selection TEXT, q3_delivery TEXT, q3_ordering TEXT,
q4_payment TEXT,  
evaluated_price_rule TEXT, cpppc_flag boolean, contracts_lead_review
TEXT REFERENCES approval_record);  
  
  
  
CREATE TABLE estimate_line (bid_id uuid, item_id TEXT, takeoff_rev TEXT,
-- T5 --  
business_unit TEXT REFERENCES business_unit(code), bid_item TEXT,
work_package TEXT, cost_code TEXT, qty numeric(18,4), qty_m TEXT, unit
TEXT, qty_source TEXT CHECK (qty_source IN
('Takeoff','Owner','Calculated')), -- C-11  
crew_id TEXT, prod_rate numeric(18,4), prod_rate_m TEXT, prod_basis
TEXT, labor_hours numeric(18,4), labor_hours_m TEXT, wage_class TEXT, --
prod_rate in units per labor-hour (C-8)  
wage_decision TEXT, base_rate numeric(18,4), base_rate_m TEXT, fringe
numeric(18,4), fringe_m TEXT, burden_pct numeric(18,4), burden_pct_m
TEXT, labor_cost numeric(18,4), labor_cost_m TEXT,  
mat_unit_cost numeric(18,4), mat_unit_cost_m TEXT, mat_quote_id TEXT,
mat_asof date, mat_cost numeric(18,4), mat_cost_m TEXT,  
equip_id TEXT, equip_owned boolean, equip_includes TEXT, equip_hours
numeric(18,4), equip_hours_m TEXT, equip_rate numeric(18,4),
equip_rate_m TEXT, equip_cost numeric(18,4), equip_cost_m TEXT, -- item
4: P3 T5 AC  
sub_level_id TEXT, sub_cost numeric(18,4), sub_cost_m TEXT, odc
numeric(18,4), odc_m TEXT, direct_cost numeric(18,4), direct_cost_m
TEXT,  
basis_notes TEXT, estimator TEXT, confidence TEXT, marker TEXT, PRIMARY
KEY (bid_id, item_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));  
  
CREATE TABLE markup (markup_id TEXT PRIMARY KEY, bid_id uuid, category
TEXT CHECK (category IN ('GC Time-Related','GC
Fixed','Overhead','Escalation','Tax','Insurance','Bond','Permit','Allowance','Contingency','Fee')),
basis TEXT CHECK (basis IN ('Fixed','% of Cost','Per Duration')), --
T6  
applies_to TEXT, rate numeric(18,4), rate_m TEXT, base_amount
numeric(18,4), base_amount_m TEXT, duration numeric(18,4), duration_m
TEXT, duration_unit TEXT, duration_driver TEXT, amount numeric(18,4),
amount_m TEXT,  
on_cost_or_margin TEXT CHECK (on_cost_or_margin IN
('MarkupOnCost','MarginOnRevenue')),  
ocip_enrolled boolean, contingency_owner TEXT, source_approval TEXT,
approver TEXT, approval_id TEXT REFERENCES approval_record);  
  
CREATE TABLE quote_level (bid_id uuid NOT NULL REFERENCES bid, level_id
TEXT, item_id TEXT, -- T7 --  
work_package TEXT, bidder TEXT, internal_pfc_quote BOOLEAN, quote_ref
TEXT, quote_date date, as_of date NOT NULL, expires date, addenda_ack
TEXT,  
original_amount numeric(18,4), original_amount_m TEXT,
original_attachment_id TEXT NOT NULL,  
scope_in TEXT, scope_out TEXT, freight numeric(18,4), freight_m TEXT,
tax numeric(18,4), tax_m TEXT, bond numeric(18,4), bond_m TEXT,
alternates TEXT, lead_time TEXT, flowdown_exceptions TEXT,
sam_exclusion_check_date date, domestic_content_evidence TEXT,  
leveled_amount numeric(18,4), leveled_amount_m TEXT, -- original +
freight + tax + bond + adjustments (P3 T7 Y)  
selected boolean, selection_reason TEXT, gap_note TEXT, gap_owner TEXT,
confidential boolean DEFAULT true, PRIMARY KEY (bid_id, level_id), --
per-bid key  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));  
CREATE TABLE level_adjustment (bid_id uuid, adj_id TEXT, level_id TEXT
NOT NULL, -- per-bid key  
description TEXT, amount numeric(18,4), amount_m TEXT, basis TEXT NOT
NULL, PRIMARY KEY (bid_id, adj_id), -- adjustments kept separate from
originals  
FOREIGN KEY (bid_id, level_id) REFERENCES quote_level(bid_id,
level_id));  
  
  
-- columns per Product 3 Word template T10; explained differences need
an approval.  
CREATE TABLE bidform_line (bid_id uuid, version_id uuid REFERENCES
bid_version, bid_line TEXT, -- T10  
bid_item TEXT, form TEXT, description TEXT,  
owner_qty numeric(18,4), owner_qty_m TEXT, unit TEXT, internal_qty
numeric(18,4), internal_qty_m TEXT,  
qty_variance numeric(18,4), qty_variance_m TEXT, qty_variance_risk_id
TEXT,  
unit_rate_basis TEXT CHECK (unit_rate_basis IN
('SellingPriceOverOwnerQty','SellingPriceOverInternalQty','LumpSumLine')),  
unit_price numeric(18,4), unit_price_m TEXT, extended numeric(18,4),
extended_m TEXT,  
cost_rollup numeric(18,4), cost_rollup_m TEXT, alloc_indirects
numeric(18,4), alloc_indirects_m TEXT, alloc_markup numeric(18,4),
alloc_markup_m TEXT, selling_price numeric(18,4), selling_price_m
TEXT,  
rounding_rule TEXT, line_type TEXT CHECK (line_type IN
('Base','Option','Alternate')),  
in_evaluated_total boolean, evaluated_amount numeric(18,4),
evaluated_amount_m TEXT, difference numeric(18,4), difference_m TEXT,  
difference_category TEXT CHECK (difference_category IN  
('BaseVsEvaluated','EvaluatedVsMaxPotential','BuyerRounding','OwnerVsInternalQuantity')),  
explanation TEXT, explanation_approval_id TEXT REFERENCES
approval_record,  
CHECK (difference_category IS NULL OR (explanation IS NOT NULL AND
explanation_approval_id IS NOT NULL)),  
PRIMARY KEY (bid_id, version_id, bid_line),  
FOREIGN KEY (bid_id, qty_variance_risk_id) REFERENCES risk(bid_id,
risk_id)); -- composite  
  
  
  
-- bid versions, primes, price-cut requests, JV detail (Est. 3.1, 3.9;
Guide 6; WT-2).  
CREATE TABLE bid_prime (bid_prime_id uuid PRIMARY KEY, bid_id uuid NOT
NULL REFERENCES bid,  
prime_name TEXT NOT NULL, scope_offered TEXT NOT NULL,
prime_subcontract_form_doc_id TEXT,  
scope_letter_attachment_id TEXT, flowdown_review_attachment_id TEXT,
submission_status TEXT,  
FOREIGN KEY (bid_id, prime_subcontract_form_doc_id) REFERENCES
document(bid_id, doc_id)); -- composite  
CREATE TABLE bid_version (version_id uuid PRIMARY KEY, bid_id uuid NOT
NULL REFERENCES bid,  
seq INTEGER NOT NULL, parent_version_id uuid REFERENCES bid_version,  
reason TEXT NOT NULL CHECK (reason IN
('Initial','Phase1','Phase2','NegotiatedRevision','BAFO',  
'PostClosingCorrection','Withdrawal')),  
bid_prime_id uuid REFERENCES bid_prime, -- subcontract bids: one version
chain per prime  
status TEXT NOT NULL DEFAULT 'HOLD', -- 5.3 status machine runs per
version  
price_approval_id TEXT REFERENCES approval_record,
submitted_snapshot_attachment_id TEXT,  
receipt_attachment_id TEXT, created_at timestamptz NOT NULL, UNIQUE
(bid_id, seq));  
CREATE TABLE price_cut_request (request_id uuid PRIMARY KEY,
bid_prime_id uuid NOT NULL REFERENCES bid_prime,  
version_id uuid REFERENCES bid_version, received_at timestamptz, request
TEXT NOT NULL,  
decision TEXT CHECK (decision IN
('Accepted','Rejected','Countered','Pending')), basis TEXT,  
decision_approval_id TEXT REFERENCES approval_record, -- Pricing
Approver  
scope_change_attachment_id TEXT, -- any scope change in writing; no
undisclosed cuts  
CHECK (decision IN ('Pending') OR decision_approval_id IS NOT NULL));  
CREATE TABLE jv_detail (bid_id uuid PRIMARY KEY REFERENCES bid,
jv_legal_name TEXT, jv_registration TEXT,  
agreement_doc_id TEXT, managing_partner TEXT, signing_partner TEXT,  
joint_bond_evidence_attachment_id TEXT,
joint_insurance_evidence_attachment_id TEXT,  
FOREIGN KEY (bid_id, agreement_doc_id) REFERENCES document(bid_id,
doc_id)); -- composite  
CREATE TABLE jv_partner (bid_id uuid REFERENCES jv_detail, partner TEXT,
share numeric(18,4), share_m TEXT,  
work_split TEXT, risk_split TEXT, registration_verified TEXT, PRIMARY
KEY (bid_id, partner));  
  
-- GMP, lump-sum and design-build inputs (Est. 2, 3.4, 3.6; Product 2 B;
WT-2, WT-3).  
CREATE TABLE design_basis (bid_id uuid, version_id uuid REFERENCES
bid_version,  
drawing_set TEXT, revision TEXT, design_maturity TEXT, design_maturity_m
TEXT,  
delegated_design TEXT, design_fee numeric(18,4), design_fee_m TEXT,
design_fee_basis TEXT,  
design_contingency numeric(18,4), design_contingency_m TEXT, PRIMARY KEY
(bid_id, version_id));  
CREATE TABLE allowance (allowance_id TEXT PRIMARY KEY, bid_id uuid NOT
NULL, version_id uuid REFERENCES bid_version,  
item_id TEXT, description TEXT NOT NULL, basis TEXT NOT NULL, amount
numeric(18,4), amount_m TEXT,  
owner TEXT NOT NULL, in_gmp boolean, approval_id TEXT REFERENCES
approval_record,  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));  
CREATE TABLE exclusion (exclusion_id TEXT PRIMARY KEY, bid_id uuid NOT
NULL, version_id uuid REFERENCES bid_version,  
item_id TEXT, description TEXT NOT NULL, reason TEXT NOT NULL, owner
TEXT NOT NULL,  
disclosed_in_package boolean NOT NULL DEFAULT 1,  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));  
CREATE TABLE escalation (escalation_id TEXT PRIMARY KEY, bid_id uuid NOT
NULL, version_id uuid REFERENCES bid_version,  
bearer TEXT NOT NULL CHECK (bearer IN
('Company','Owner','Shared','Unknown')),  
basis TEXT, index_ref TEXT, period TEXT, amount numeric(18,4), amount_m
TEXT, exposure_note TEXT,  
epa_clause_req_id TEXT, -- set when an EPA clause shifts the risk  
FOREIGN KEY (bid_id, epa_clause_req_id) REFERENCES
compliance_req(bid_id, req_id)); -- composite  
CREATE TABLE unresolved_scope (scope_id TEXT PRIMARY KEY, bid_id uuid
NOT NULL, description TEXT NOT NULL,  
treatment TEXT NOT NULL CHECK (treatment IN
('Allowance','Exclusion','Unknown')),  
allowance_id TEXT REFERENCES allowance, exclusion_id TEXT REFERENCES
exclusion,  
owner TEXT, risk_id TEXT,  
CHECK (treatment \<\> 'Allowance' OR allowance_id IS NOT NULL),  
CHECK (treatment \<\> 'Exclusion' OR exclusion_id IS NOT NULL),  
FOREIGN KEY (bid_id, risk_id) REFERENCES risk(bid_id, risk_id)); --
composite  
CREATE TABLE gmp_component (bid_id uuid, version_id uuid REFERENCES
bid_version,  
component TEXT CHECK (component IN
('CostOfWork','GeneralConditions','Fee','Allowances','Contingency')),  
amount numeric(18,4), amount_m TEXT, source_rollup TEXT NOT NULL, --
e.g. sum of estimate_line, allowance, markup  
contingency_owner TEXT, PRIMARY KEY (bid_id, version_id, component));

### 7.4b Product 3 workbook columns (T4–T7, T5-S, Lists)

*The estimate-workbook export and import reproduce Product 3
(Estimating_Workflow_Product3_Takeoff_Estimate_Workbook.xlsx) column by
column, in its column order. Formulas are copied from row 2 of each
sheet. The five cell-comment drawings in the workbook could not be read;
any rules they hold are not reflected here. Where a column has no
formula, the type comes from the header and the Lists sheet. The mapping
of dropdown lists to columns is inferred from column names, because the
workbook's data-validation ranges were not read.*

T4 Takeoff Detail (25 columns, A–Y)

| **Column**                                | **Type / list**           | **Rule or formula (Product 3 cell)**                                               |
|-------------------------------------------|---------------------------|------------------------------------------------------------------------------------|
| Item ID; Parent Item ID; Revision         | text                      | Permanent Item ID (6.2); parent for assembly components; revision tag              |
| Package; Cost Code; Description           | text                      | Cost code from the company system (CSI divisions assumed, Unknown for the company) |
| System                                    | text                      | Piping or mechanical system, for example process gas, chilled water                |
| Size; Material/Spec Ref                   | text                      | From drawings or spec, else Not verified                                           |
| Schedule/Class/Rating                     | text                      | Pipe schedule, pressure class or rating                                            |
| Sheet; Detail; Location (Floor/Area/Grid) | text                      | Sheet and Detail are separate columns                                              |
| Measurement Method                        | list Method               | Counted \| Written Dimension \| Scaled \| Schedule \| Calculated                   |
| Raw Quantity; Unit                        | Tracked number; list Unit | Unit: EA \| LF \| SF \| SY \| CY \| LB \| TON \| LS \| HR                          |
| Formula or Dimensions; Waste %            | text; Tracked fraction    | Waste % is a fraction (0.05 = 5%)                                                  |
| Quantity with Waste                       | formula                   | S = IF(O="","",IF(COUNT(O,R)=2, O\*(1+R), "Unknown"))                              |
| Purchase Unit; Units per Purchase Unit    | text; Tracked number      | Divisor for purchase rounding                                                      |
| Rounded Purchase Quantity                 | formula                   | V = IF(S="","",IF(AND(ISNUMBER(S),ISNUMBER(U)), ROUNDUP(S/U,0), "Unknown"))        |
| Confidence; Linked RFI ID; Notes          | list Confidence; text     | High \| Medium \| Low; RFI ID from T8 required when the quantity is Unknown        |

T5 Estimate (38 columns, A–AL)

| **Column**                                                                             | **Type / list**                       | **Rule or formula (Product 3 cell)**                                                                                                                           |
|----------------------------------------------------------------------------------------|---------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Item ID; Takeoff Revision                                                              | text                                  | Item ID from T4, or -EST                                                                                                                                       |
| Business Unit                                                                          | list BU                               | Unit codes from company settings                                                                                                                               |
| Bid Item/CLIN; Work Package; Cost Code; Description                                    | text                                  | Links to T10                                                                                                                                                   |
| Quantity; Unit                                                                         | formula (lookup)                      | H = IFERROR(INDEX(T4!S, MATCH(Item ID, T4!A, 0)), "Unknown"); I likewise from T4!P. Never retyped.                                                             |
| Quantity Source (rule)                                                                 | list QtySource                        | Takeoff \| Owner \| Calculated. Cost uses Takeoff Quantity with Waste; Owner is used only on T10 extensions; Calculated for -EST lines with formula and source |
| Crew ID; Production Rate (units per labor-hour); Production Basis (incl. season)       | text; Tracked; text                   |                                                                                                                                                                |
| Labor Hours                                                                            | formula                               | N = IF(AND(COUNT(H,L)=2, L\<\>0), H/L, "Unknown")                                                                                                              |
| Wage Classification; Wage Decision ID/Mod; Base Rate (\$/hr); Fringe (\$/hr); Burden % | text; Tracked                         | Rates cite the wage decision when one applies, else Not verified                                                                                               |
| Labor Cost                                                                             | formula                               | T = IF(COUNT(N,Q,R,S)=4, N\*(Q+R)\*(1+S), "Unknown")                                                                                                           |
| Material Unit Cost; Material Quote ID; Material As-Of                                  | Tracked; text; date                   |                                                                                                                                                                |
| Material Cost                                                                          | formula                               | X = IF(COUNT(H,U)=2, H\*U, "Unknown")                                                                                                                          |
| Equipment ID; Owned/Rental; Equipment Rate Includes; Equipment Hours                   | text; list OwnedRental; text; Tracked | Owned \| Rental                                                                                                                                                |
| Equipment Rate (\$/hr)                                                                 | Tracked number                        |                                                                                                                                                                |
| Equipment Cost                                                                         | formula                               | AD = IF(COUNT(AB,AC)=2, AB\*AC, "Unknown")                                                                                                                     |
| Subcontract Level ID; Subcontract Cost; Other Direct Cost                              | text; Tracked                         | Level ID links to T7                                                                                                                                           |
| Total Direct Cost                                                                      | formula                               | AH = IF(COUNT(T,X,AD,AF,AG)=5, T+X+AD+AF+AG, "Unknown"). A Not applicable component counts with a reason (5.1).                                                |
| Basis Notes; Estimator; Confidence; Marker                                             | text; list Confidence; list Marker    | Marker: Unknown \| Not verified                                                                                                                                |

T5-S Service Quote (31 columns, A–AE)

| **Column**                                                                                                                                                                                                                                                 | **Type / list**               | **Rule or formula (Product 3 cell)**                            |
|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------|-----------------------------------------------------------------|
| Item ID (SVC-); Customer; Customer RFQ/PO Ref; Part or Assembly; Part Number; Quantity; Material                                                                                                                                                           | text; Tracked                 |                                                                 |
| Required Specification (customer-supplied); Cleanliness Requirement                                                                                                                                                                                        | text                          | Unknown until the customer gives it                             |
| Process Step; Test Type                                                                                                                                                                                                                                    | list Process; list Test       | see Lists                                                       |
| Test Pressure; Test Medium; Shop or Field                                                                                                                                                                                                                  | Tracked; text; list ShopField | Shop \| Field                                                   |
| Labor Hours; Labor Rate (\$/hr)                                                                                                                                                                                                                            | Tracked                       |                                                                 |
| Labor Cost                                                                                                                                                                                                                                                 | formula                       | Q = IF(COUNT(O,P)=2, O\*P, "Unknown")                           |
| Clean-Room or Test-Stand Cost; Consumables Cost; Lab Analysis Cost; Lab Analysis Source (In-house/Outside Quote ID); Packaging Cost; Documentation (CoC/Test Report/FAI); Documentation Cost; Mobilization Cost (Field); Crew Days (Field); Equipment Cost | Tracked; text                 |                                                                 |
| Line Total                                                                                                                                                                                                                                                 | formula                       | AB = IF(COUNT(Q,R,S,T,V,X,Y,AA)=8, Q+R+S+T+V+X+Y+AA, "Unknown") |
| Lead Time; Trial ID; Marker                                                                                                                                                                                                                                | text; text; list Marker       | Trial ID links to the cleaning-trial record (7.11)              |

T6 Indirects and Markups (14 columns, A–N)

| **Column**                                                                              | **Type / list**                 | **Rule or formula (Product 3 cell)**                                                                                                          |
|-----------------------------------------------------------------------------------------|---------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------|
| Markup ID; Category                                                                     | text; list Category             | 11 categories: GC Time-Related \| GC Fixed \| Overhead \| Escalation \| Tax \| Insurance \| Bond \| Permit \| Allowance \| Contingency \| Fee |
| Basis; Applies To                                                                       | list Basis; text                | Fixed \| % of Cost \| Per Duration                                                                                                            |
| Rate or Amount; Base Amount (for % of Cost); Duration (for Per Duration); Duration Unit | Tracked; Tracked; Tracked; text | Duration unit, for example weeks; the duration comes from the activity schedule (7.6)                                                         |
| Calculated Amount                                                                       | formula                         | I = Fixed → E; % of Cost → E×F; Per Duration → E×G; any missing input → "Unknown"                                                             |
| Markup on Cost or Margin on Revenue                                                     | list MarkupType                 | Markup on Cost \| Margin on Revenue                                                                                                           |
| Source/Approval; OCIP/CCIP Enrolled (Y/N); Contingency Owner; Approver                  | text; list YN; text; text       |                                                                                                                                               |

T7 Quote Leveling (29 columns, A–AC)

| **Column**                                                                | **Type / list**     | **Rule or formula (Product 3 cell)**                                                                                         |
|---------------------------------------------------------------------------|---------------------|------------------------------------------------------------------------------------------------------------------------------|
| Level ID; Item ID; Work Package; Bidder                                   | text                | Keyed to the takeoff Item ID                                                                                                 |
| Internal (service) Quote (Y/N)                                            | list YN             | Y when a contractor bid carries a service quote as a supplier quote (8.6)                                                    |
| Quote Ref; Quote Date; As-Of; Expiration; Addenda Acknowledged            | text; dates         |                                                                                                                              |
| Original Quote Amount; Scope Included; Scope Excluded; Freight; Tax; Bond | Tracked; text       | The original quote amount is never edited                                                                                    |
| Alternates; Lead Time; Flowdown Exceptions                                | text                |                                                                                                                              |
| SAM.gov Exclusion Check Date; Domestic-Content Evidence                   | date; text          | Unchecked = Not verified                                                                                                     |
| Adjustment Description; Adjustment Amount; Adjustment Basis               | text; Tracked; text | Adjustments kept separate (level_adjustment). In the export, multiple adjustments are summed into W with their bases listed. |
| Leveled Amount                                                            | formula             | Y = IF(COUNT(K,N,O,P,W)=5, K+N+O+P+W, "Unknown"), i.e. original + freight + tax + bond + adjustments                         |
| Selected (Y/N); Selection Reason; Gap/Overlap Note; Gap Owner             | list YN; text       |                                                                                                                              |

Lists sheet (dropdown values, exactly as in Product 3)

| **Column**  | **Type / list** | **Rule or formula (Product 3 cell)**                                                                                                           |
|-------------|-----------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| Method      | T4              | Counted \| Written Dimension \| Scaled \| Schedule \| Calculated                                                                               |
| Confidence  | T4, T5          | High \| Medium \| Low                                                                                                                          |
| Unit        | T4              | EA \| LF \| SF \| SY \| CY \| LB \| TON \| LS \| HR                                                                                            |
| BU          | T5              | Unit codes from company settings                                                                                                               |
| QtySource   | T5              | Takeoff \| Owner \| Calculated                                                                                                                 |
| OwnedRental | T5              | Owned \| Rental                                                                                                                                |
| Marker      | T5, T5-S        | Unknown \| Not verified                                                                                                                        |
| YN          | T6, T7          | Y \| N                                                                                                                                         |
| ShopField   | T5-S            | Shop \| Field                                                                                                                                  |
| Process     | T5-S            | Critical Clean \| Oxygen Clean \| Ultrasonic Clean \| Passivation \| Field Clean \| AM Part Clean \| Fabrication \| Welding \| Blast and Paint |
| Test        | T5-S            | None \| Hydrostatic \| Pneumatic \| Cryogenic/Coldshock \| Bubble Point \| Valve Recertification                                               |
| Category    | T6              | GC Time-Related \| GC Fixed \| Overhead \| Escalation \| Tax \| Insurance \| Bond \| Permit \| Allowance \| Contingency \| Fee                 |
| Basis       | T6              | Fixed \| % of Cost \| Per Duration                                                                                                             |
| MarkupType  | T6              | Markup on Cost \| Margin on Revenue                                                                                                            |

Read Me conventions carried into every export (Product 3 Read Me): blue
text = input cells; grey = formula cells, protected; row 2 is a yellow
EXAMPLE row whose dollar values are 0 placeholders, not prices; enter
Unknown for missing values and Not verified for unconfirmed ones, and 0
only for a known zero, because formulas return Unknown when any input is
missing; Item IDs are permanent and -EST marks items with no takeoff
line; formula rows are pre-filled for 200 lines per sheet.

### 7.4c Product 3 Word templates T1–T3, T8, T9, T11, T12 (aligned)

*Columns, order and value spellings follow
Estimating_Workflow_Product3_Templates_Word.docx exactly (Appendix B
Q24). The definitions below are the definitions of compliance_req (T1),
document (T2), calendar_event (T3), rfi (T8), risk (T9), package_item
(T11) and release_check (T12). Money and quantity columns are Tracked
(5.1). System columns (bid_id, version_id, audit columns) are not
exported as template columns. Extensions not in the Word templates are
labelled as such.*

#### T1 Compliance matrix → compliance_req

Key: Req ID. Links to Doc ID (T2), RFI ID (T8) and Item IDs (Product 3
Word "How the templates link").

| **\#** | **Word header**                                       | **Column**                       | **Type and rule**                                                          |
|--------|-------------------------------------------------------|----------------------------------|----------------------------------------------------------------------------|
| 1      | Req ID                                                | req_id                           | text, PK with bid_id                                                       |
| 2      | Business Unit (from company settings)                 | business_unit                    | text REFERENCES business_unit(code)                                        |
| 3      | Source Doc ID                                         | source_doc_id                    | text, FK document (bid_id, doc_id)                                         |
| 4      | Section/Page/Clause                                   | section_page_clause              | text                                                                       |
| 5      | Drawing/Sheet                                         | drawing_sheet                    | text                                                                       |
| 6      | Addendum or SF 30 No.                                 | addendum_ref                     | text                                                                       |
| 7      | Effective Revision                                    | effective_rev                    | text                                                                       |
| 8      | Obligation Text                                       | obligation                       | text NOT NULL                                                              |
| 9      | Due Phase (With Offer/Before Award/Performance)       | due_phase                        | CHECK IN ('With Offer','Before Award','Performance')                       |
| 10     | Applicability (Applicable/Inapplicable/Not verified)  | applicability                    | CHECK IN ('Applicable','Inapplicable','Not verified')                      |
| 11     | Applicability Rationale                               | rationale                        | text; required when Inapplicable                                           |
| 12     | Information Category (None/FCI/CUI/Export-controlled) | information_category             | CHECK IN ('None','FCI','CUI','Export-controlled'); feeds the 5.5 data gate |
| 13     | Responsible Role                                      | responsible_role                 | text (designation)                                                         |
| 14     | Responsible Person                                    | responsible_person               | user                                                                       |
| 15     | Due Date                                              | due_date                         | date                                                                       |
| 16     | Due Time                                              | due_time                         | time                                                                       |
| 17     | Time Zone                                             | due_tz                           | text; required when a due date is set                                      |
| 18     | Proof Required                                        | proof_required                   | text                                                                       |
| 19     | Cost Impact                                           | cost_impact (+ \_m)              | Tracked money; Unknown, never 0                                            |
| 20     | Schedule Impact                                       | schedule_impact                  | text                                                                       |
| 21     | Bid Destination (Form/Volume/Estimate Line)           | destination                      | CHECK IN ('Form','Volume','Estimate Line')                                 |
| 22     | Linked RFI ID                                         | rfi_id                           | text, FK rfi                                                               |
| 23     | Linked Item IDs                                       | compliance_req_item (link table) | (bid_id, req_id, item_id), FK item (bid_id, item_id), per C-4              |
| 24     | Status                                                | status                           | text                                                                       |
| 25     | Reviewer                                              | reviewer                         | user                                                                       |
| 26     | Review Date                                           | review_date                      | date                                                                       |

Rule (Word T1 purpose): nothing is set to Applicable or Inapplicable
without a checked source. A row with applicability ≠ 'Not verified'
requires a reviewer and review date.

-- aligned to Product 3 Word T1 (26 columns).  
CREATE TABLE compliance_req (bid_id uuid REFERENCES bid, req_id TEXT, --
T1  
business_unit TEXT REFERENCES business_unit(code),  
source_doc_id TEXT, section_page_clause TEXT, drawing_sheet TEXT,
addendum_ref TEXT,  
effective_rev TEXT, obligation TEXT NOT NULL,  
due_phase TEXT CHECK (due_phase IN ('With Offer','Before
Award','Performance')),  
applicability TEXT NOT NULL CHECK (applicability IN
('Applicable','Inapplicable','Not verified')),  
rationale TEXT, CHECK (applicability \<\> 'Inapplicable' OR rationale IS
NOT NULL),  
information_category TEXT CHECK (information_category IN
('None','FCI','CUI','Export-controlled')),  
responsible_role TEXT, responsible_person TEXT, due_date date, due_time
time, due_tz TEXT,  
proof_required TEXT, cost_impact numeric(18,4), cost_impact_m TEXT,
schedule_impact TEXT,  
destination TEXT CHECK (destination IN ('Form','Volume','Estimate
Line')),  
rfi_id TEXT, status TEXT, reviewer TEXT, review_date date,  
CHECK (applicability = 'Not verified' OR (reviewer IS NOT NULL AND
review_date IS NOT NULL)),  
PRIMARY KEY (bid_id, req_id),  
FOREIGN KEY (bid_id, source_doc_id) REFERENCES document(bid_id,
doc_id),  
FOREIGN KEY (bid_id, rfi_id) REFERENCES rfi(bid_id, rfi_id));  
CREATE TABLE compliance_req_item (bid_id uuid, req_id TEXT, item_id
TEXT, -- T1 "Linked Item IDs"  
PRIMARY KEY (bid_id, req_id, item_id),  
FOREIGN KEY (bid_id, req_id) REFERENCES compliance_req(bid_id,
req_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));

#### T2 Document register → document (defined here; referenced from 6.1)

Key: Doc ID. Drives the takeoff Sheet Register and the Purchasing
Sources sheet (Word T2 purpose).

| **\#** | **Word header**                          | **Column**          | **Type and rule**                                                                                                      |
|--------|------------------------------------------|---------------------|------------------------------------------------------------------------------------------------------------------------|
| 1      | Doc ID                                   | doc_id              | text, PK with bid_id                                                                                                   |
| 2      | File Name                                | file_name           | text NOT NULL                                                                                                          |
| 3      | Title                                    | title               | text                                                                                                                   |
| 4      | Document Type                            | document_type       | text (solicitation, drawing, specification, addendum, SF 30, wage decision, quote, other)                              |
| 5      | Discipline                               | discipline          | text                                                                                                                   |
| 6      | Revision                                 | revision            | text                                                                                                                   |
| 7      | Issue Date                               | issue_date          | date                                                                                                                   |
| 8      | Date Received                            | date_received       | date NOT NULL                                                                                                          |
| 9      | Received From                            | received_from       | text                                                                                                                   |
| 10     | Precedence Rank                          | precedence_rank     | integer, Unknown allowed; taken from the documents' own order of precedence, never a generic hierarchy (Purchasing §2) |
| 11     | Superseded By                            | superseded_by       | text, FK document (bid_id, doc_id)                                                                                     |
| 12     | Changed By Addendum/SF 30                | changed_by_addendum | text, FK document                                                                                                      |
| 13     | Pages Reviewed                           | pages_reviewed      | text (ranges)                                                                                                          |
| 14     | Vector or Raster                         | vector_or_raster    | CHECK IN ('Vector','Raster','Mixed','Unknown')                                                                         |
| 15     | Readability/OCR Status                   | readability_status  | text                                                                                                                   |
| 16     | Marking (None/FCI/CUI/Export-controlled) | marking             | CHECK IN ('None','FCI','CUI','Export-controlled'); drives SearchRestricted (5.5)                                       |
| 17     | Notes                                    | notes               | text                                                                                                                   |

**System columns kept, not exported as template columns:**

- attachment_id, sha256 hash and the malware-scan result (4C uploads);

- upload revision;

- purchasing extras from Purchasing §12 Sources: role,
  current/superseded, gaps.

Those extras appear only on the Purchasing Sources export.

-- aligned to Product 3 Word T2 (17 columns).  
CREATE TABLE document (bid_id uuid REFERENCES bid, doc_id TEXT, -- T2  
file_name TEXT NOT NULL, title TEXT, document_type TEXT, discipline
TEXT, revision TEXT,  
issue_date date, date_received date NOT NULL, received_from TEXT,  
precedence_rank INTEGER, precedence_rank_m TEXT,  
superseded_by TEXT, changed_by_addendum TEXT, pages_reviewed TEXT,  
vector_or_raster TEXT CHECK (vector_or_raster IN
('Vector','Raster','Mixed','Unknown')),  
readability_status TEXT,  
marking TEXT NOT NULL CHECK (marking IN
('None','FCI','CUI','Export-controlled')),  
notes TEXT,  
attachment_id TEXT NOT NULL, sha256 TEXT NOT NULL, -- system (4C), not
exported  
purchasing_role TEXT, is_current boolean, gaps TEXT, -- Purchasing §12
Sources extras  
PRIMARY KEY (bid_id, doc_id),  
FOREIGN KEY (bid_id, superseded_by) REFERENCES document(bid_id,
doc_id),  
FOREIGN KEY (bid_id, changed_by_addendum) REFERENCES document(bid_id,
doc_id));

Note: marking is NOT NULL. A file whose marking is not yet known is
entered as a decision, not defaulted, because 4B requires information
categories before any AI work. The upload dialog asks for it.

#### T3 Bid calendar → calendar_event

Key: Event ID. Built back from the receipt deadline in the bid's time
zone.

| **\#** | **Word header**                                                                                             | **Column**             | **Type and rule**           |
|--------|-------------------------------------------------------------------------------------------------------------|------------------------|-----------------------------|
| 1      | Event ID                                                                                                    | event_id               | text, PK with bid_id        |
| 2      | Event (Questions Due/Site Visit/Addenda Check/Quote Cutoff/Surety Request/Price Approval/Sign-off/Delivery) | event                  | CHECK IN those eight values |
| 3      | Controlling Source                                                                                          | controlling_source     | text (Doc ID + location)    |
| 4      | Due Date                                                                                                    | due_date               | date                        |
| 5      | Due Time                                                                                                    | due_time               | time                        |
| 6      | Time Zone                                                                                                   | due_tz                 | text NOT NULL               |
| 7      | Back-Scheduled From                                                                                         | back_scheduled_from    | text, FK calendar_event     |
| 8      | Lead Time (days)                                                                                            | lead_days              | integer (+ \_m)             |
| 9      | Owner                                                                                                       | owner                  | user                        |
| 10     | Status                                                                                                      | status                 | text                        |
| 11     | Completed Date                                                                                              | completed_date         | date                        |
| 12     | Evidence                                                                                                    | evidence_attachment_id | text, FK attachment         |

-- aligned to Product 3 Word T3 (12 columns).  
CREATE TABLE calendar_event (bid_id uuid REFERENCES bid, event_id TEXT,
-- T3  
event TEXT NOT NULL CHECK (event IN ('Questions Due','Site
Visit','Addenda Check','Quote Cutoff',  
'Surety Request','Price Approval','Sign-off','Delivery')),  
controlling_source TEXT, due_date date, due_time time, due_tz TEXT NOT
NULL,  
back_scheduled_from TEXT, lead_days INTEGER, lead_days_m TEXT, owner
TEXT, status TEXT,  
completed_date date, evidence_attachment_id TEXT,  
PRIMARY KEY (bid_id, event_id),  
FOREIGN KEY (bid_id, back_scheduled_from) REFERENCES
calendar_event(bid_id, event_id));

**Note on the event list:** the eight values are exactly the Word list.
Closeout deadlines (protest, mistake claim, withdrawal, validity) are
not T3 events in the Word template, so they stay in the step 10 records.
If the company wants them on the calendar, that is an extension to label
as such.

#### T8 RFI log → rfi (defined here; referenced from 6.1)

Key: RFI ID. One log for estimating and takeoff. Carried into Purchasing
Exceptions with original IDs (Purchasing §2A).

| **\#** | **Word header**             | **Column**            | **Type and rule**                                        |
|--------|-----------------------------|-----------------------|----------------------------------------------------------|
| 1      | RFI ID                      | rfi_id                | text, PK with bid_id                                     |
| 2      | Origin (Estimating/Takeoff) | origin                | CHECK IN ('Estimating','Takeoff')                        |
| 3      | Source RFI ID               | source_rfi_id         | text (the takeoff workbook's own RFI ID, kept unchanged) |
| 4      | Doc ID                      | doc_id                | FK document                                              |
| 5      | Sheet/Detail/Section        | location              | text                                                     |
| 6      | Question                    | question              | text NOT NULL                                            |
| 7      | Conflict Between            | conflict_between      | text (Doc IDs and locations)                             |
| 8      | Affected Item IDs           | rfi_item (link table) | FK item (bid_id, item_id)                                |
| 9      | Impact on Quantity          | impact_quantity       | text; Tracked quantity optional                          |
| 10     | Impact on Price             | impact_price (+ \_m)  | Tracked money; Unknown, never 0                          |
| 11     | Suggested Resolution        | suggested_resolution  | text                                                     |
| 12     | Owner                       | owner                 | user                                                     |
| 13     | Date Submitted              | date_submitted        | date                                                     |
| 14     | Channel                     | channel               | text (the solicitation's authorized channel)             |
| 15     | Response                    | response              | text                                                     |
| 16     | Response Date               | response_date         | date                                                     |
| 17     | Addendum/SF 30 Ref          | addendum_ref          | text, FK document                                        |
| 18     | Status                      | status                | text                                                     |

Takeoff prompt §5 "RFIs and Clarifications" (ID, sheet/detail, question,
impact on quantity, suggested resolution) is a subset of these columns,
so the takeoff export writes those five in that order.

-- aligned to Product 3 Word T8 (18 columns).  
CREATE TABLE rfi (bid_id uuid REFERENCES bid, rfi_id TEXT, -- T8  
origin TEXT NOT NULL CHECK (origin IN ('Estimating','Takeoff')),
source_rfi_id TEXT,  
doc_id TEXT, location TEXT, question TEXT NOT NULL, conflict_between
TEXT,  
impact_quantity TEXT, impact_price numeric(18,4), impact_price_m TEXT,  
suggested_resolution TEXT, owner TEXT, date_submitted date, channel
TEXT,  
response TEXT, response_date date, addendum_ref TEXT, status TEXT,  
PRIMARY KEY (bid_id, rfi_id),  
FOREIGN KEY (bid_id, doc_id) REFERENCES document(bid_id, doc_id),  
FOREIGN KEY (bid_id, addendum_ref) REFERENCES document(bid_id,
doc_id));  
CREATE TABLE rfi_item (bid_id uuid, rfi_id TEXT, item_id TEXT, PRIMARY
KEY (bid_id, rfi_id, item_id),  
FOREIGN KEY (bid_id, rfi_id) REFERENCES rfi(bid_id, rfi_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));

#### T9 Risk log → risk

Key: Risk ID. Exposure carried, qualified or excluded, with an owner and
an approver.

| **\#** | **Word header**                                      | **Column**                            | **Type and rule**                                      |
|--------|------------------------------------------------------|---------------------------------------|--------------------------------------------------------|
| 1      | Risk ID                                              | risk_id                               | text, PK with bid_id                                   |
| 2      | Description                                          | description                           | text NOT NULL                                          |
| 3      | Category                                             | category                              | text                                                   |
| 4      | Affected Item IDs/Work Package                       | risk_item (link table) + work_package | link table FK item; work_package text                  |
| 5      | Low Exposure                                         | low (+ \_m)                           | Tracked money                                          |
| 6      | Most Likely Exposure                                 | likely (+ \_m)                        | Tracked money                                          |
| 7      | High Exposure                                        | high (+ \_m)                          | Tracked money                                          |
| 8      | Treatment (Price/Contingency/Exclude/Qualify/Accept) | treatment                             | CHECK IN those five                                    |
| 9      | Carried Amount                                       | carried (+ \_m)                       | Tracked money                                          |
| 10     | Basis                                                | basis                                 | text; required (Estimating §4: judgment needs a basis) |
| 11     | Owner                                                | owner                                 | user NOT NULL                                          |
| 12     | Approver                                             | approver                              | user; approval_record when material                    |
| 13     | Material (Y/N/Unknown)                               | material                              | CHECK IN ('Y','N','Unknown')                           |
| 14     | Status                                               | status                                | text                                                   |

-- aligned to Product 3 Word T9 (14 columns).  
CREATE TABLE risk (bid_id uuid REFERENCES bid, version_id uuid
REFERENCES bid_version, risk_id TEXT, -- T9  
description TEXT NOT NULL, category TEXT, work_package TEXT,  
low numeric(18,4), low_m TEXT, likely numeric(18,4), likely_m TEXT, high
numeric(18,4), high_m TEXT,  
treatment TEXT CHECK (treatment IN
('Price','Contingency','Exclude','Qualify','Accept')),  
carried numeric(18,4), carried_m TEXT, basis TEXT NOT NULL, owner TEXT
NOT NULL,  
approver TEXT, approval_id TEXT REFERENCES approval_record,  
material TEXT NOT NULL DEFAULT 'Unknown' CHECK (material IN
('Y','N','Unknown')), status TEXT,  
CHECK (material \<\> 'Y' OR approval_id IS NOT NULL),  
PRIMARY KEY (bid_id, risk_id));  
CREATE TABLE risk_item (bid_id uuid, risk_id TEXT, item_id TEXT, PRIMARY
KEY (bid_id, risk_id, item_id),  
FOREIGN KEY (bid_id, risk_id) REFERENCES risk(bid_id, risk_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));

Other tables that reference risk (bidform_line.qty_variance_risk_id,
unresolved_scope.risk_id) use composite (bid_id, risk_id) references.

#### T11 Package index → package_item

Key: Package Item ID; Required By = Req ID (T1).

| **\#** | **Word header**          | **Column**            | **Type and rule**                                                               |
|--------|--------------------------|-----------------------|---------------------------------------------------------------------------------|
| 1      | Package Item ID          | pkg_item_id           | text, PK with bid_id and version                                                |
| 2      | Required By (Req ID)     | req_id                | FK compliance_req (bid_id, req_id)                                              |
| 3      | Item                     | item                  | text NOT NULL                                                                   |
| 4      | Form Number              | form_number           | text (e.g. SF 1442), FK form library when mapped                                |
| 5      | Form Edition Required    | form_edition_required | text; Not verified until a regulatory_check (4D) exists                         |
| 6      | Form Edition Used        | form_edition_used     | text; must equal required or carry an explanation (T12 check 10)                |
| 7      | Volume                   | volume                | text                                                                            |
| 8      | Format                   | format                | text                                                                            |
| 9      | Page Limit               | page_limit            | integer (+ \_m)                                                                 |
| 10     | Copies                   | copies                | integer (+ \_m)                                                                 |
| 11     | Signature Required (Y/N) | signature_required    | boolean                                                                         |
| 12     | Signer                   | signer                | user (Authorized Official where a signature is required)                        |
| 13     | Prepared By              | prepared_by           | user                                                                            |
| 14     | Status                   | status                | text                                                                            |
| 15     | File                     | file_attachment_id    | FK attachment                                                                   |
| 16     | Checked By               | checked_by            | user; must differ from prepared_by (proposed; mirrors the Second Reviewer rule) |
| 17     | Check Date               | check_date            | date                                                                            |

**Extensions:** version_id, so a Phase 1 and a Phase 2 package are each
indexed per bid version (Product 4 WT-2), and is_price_item boolean,
which AT-E2 needs ("the Phase 1 package index contains no price item";
Appendix B Q25). Neither is in the Word template, so both are labelled
extensions.

-- aligned to Product 3 Word T11 (17 columns) + version_id,
is_price_item (extensions).  
CREATE TABLE package_item (bid_id uuid REFERENCES bid, version_id uuid
REFERENCES bid_version, pkg_item_id TEXT, -- T11  
req_id TEXT, item TEXT NOT NULL, form_number TEXT, form_edition_required
TEXT, form_edition_required_m TEXT,  
form_edition_used TEXT, volume TEXT, format TEXT, page_limit INTEGER,
page_limit_m TEXT,  
copies INTEGER, copies_m TEXT, signature_required boolean, signer TEXT,
prepared_by TEXT, status TEXT,  
file_attachment_id TEXT, checked_by TEXT, check_date date,  
is_price_item boolean NOT NULL DEFAULT false, -- extension (AT-E2)  
CHECK (checked_by IS NULL OR checked_by \<\> prepared_by), -- proposed
rule  
PRIMARY KEY (bid_id, version_id, pkg_item_id),  
FOREIGN KEY (bid_id, req_id) REFERENCES compliance_req(bid_id, req_id));

#### T12 Release checklist → release_check

Key: Check ID. Objective checks before the Authorized Official releases
the bid.

| **\#** | **Word header**         | **Column**             | **Type and rule**                                     |
|--------|-------------------------|------------------------|-------------------------------------------------------|
| 1      | Check ID                | check_id               | text                                                  |
| 2      | Check                   | check_text             | text NOT NULL                                         |
| 3      | Evidence Required       | evidence_required      | text                                                  |
| 4      | Result (Pass/Fail/N/A)  | result                 | CHECK IN ('Pass','Fail','N/A'); N/A requires a reason |
| 5      | Evidence Reference      | evidence_attachment_id | FK attachment                                         |
| 6      | Checked By              | checked_by             | user                                                  |
| 7      | Date                    | check_date             | date                                                  |
| 8      | Reopened By (Change ID) | reopened_by_change     | FK change_log                                         |

**Extensions:** version_id, because the release is per bid version, and
na_reason. Both are labelled extensions.

**Seed rows (Product 3 Word T12, 21 checks):**

1.  Every SF 30 amendment or addendum acknowledged.

2.  Official posting rechecked within the last day before release.

3.  No material Not verified rows in the compliance matrix.

4.  Second review done by someone other than the preparer.

5.  Final price approved by the Pricing Approver.

6.  Bid guarantee (SF 24 penal sum or other form) at least the amount
    the solicitation's bid-guarantee rule requires for the final offer.

7.  Legal name, UEI and SAM.gov registration current and matching.

8.  Representations and certifications current in SAM.gov.

9.  Required CMMC level, NIST SP 800-171 assessment and flowdowns
    confirmed for the solicitation.

10. Form editions match those the solicitation requires.

11. Format, page limits and copies checked.

12. Delivery method, deadline and time zone confirmed.

13. Signed by the Authorized Official.

14. Every qualification, past-performance and capability claim has cited
    evidence.

15. Exclusions, qualifications and substitutions only where the
    solicitation permits them.

16. Every plug approved, its exposure carried in the risk log, and none
    hidden as a quote.

17. Price arrived at independently (Authorized Official record).

18. Required state and local certifications signed; participation goals
    met or good-faith efforts documented.

19. Offeror eligible for the set-aside and NAICS size standard, with the
    representation and any certification current.

20. Subcontracting plan included where the solicitation requires one.

21. FASCSA representation completed and SAM.gov searched for FASCSA
    orders where the solicitation includes the provision.

Check 6 applies to every bid whose solicitation requires a bid
guarantee: an SF 24 on federal work, or an AIA A310 or the owner's or
state's form on other work; when the solicitation requires none, check 6
is N/A with that reason. Checks 7 and 8 apply to Federal and Defense
bids. Check 9 applies to Federal and Defense bids and to any bid whose
solicitation requires CMMC status or a NIST SP 800-171 assessment. On
other bids each of checks 7 to 9 is seeded with result N/A and a written
reason that the Contracts Lead confirms (Appendix B Q22). They are never
silently passed. The bid type is set in 4D.4 A.

-- aligned to Product 3 Word T12 (8 columns) + version_id, na_reason
(extensions).  
CREATE TABLE release_check (bid_id uuid REFERENCES bid, version_id uuid
REFERENCES bid_version, check_id TEXT, -- T12  
check_text TEXT NOT NULL, evidence_required TEXT,  
result TEXT CHECK (result IN ('Pass','Fail','N/A')), na_reason TEXT,  
CHECK (result \<\> 'N/A' OR na_reason IS NOT NULL),  
evidence_attachment_id TEXT, checked_by TEXT, check_date date,
reopened_by_change TEXT,  
PRIMARY KEY (bid_id, version_id, check_id));

### 7.4d Wage decisions (R-10)

*The wage-decision entity; capture fields and gate G-5 are in 4D.4 C.*

**Integration:**

- Section 4D (4D.4 C, 4D.6) defines the bid-time capture fields and the
  wage_decision / wage_rate tables, with gate G-5.

- This section defines the links to estimate lines, the supersession
  rule, the reopen hook and the governing determination.

-- Extends 4D.6 wage_decision / wage_rate.  
ALTER TABLE wage_decision ADD COLUMN supersedes_wd_id uuid REFERENCES
wage_decision, -- modification chain  
ADD COLUMN status TEXT NOT NULL DEFAULT 'Proposed'  
CHECK (status IN
('Proposed','Governing','Superseded','NotApplicable')),  
ADD COLUMN published_date date, ADD COLUMN source_doc_id TEXT, -- the SF
30 or attachment (T2)  
ADD COLUMN applies_to TEXT; -- e.g. building vs heavy portions  
-- estimate_line: replace wage_class / wage_decision text with a
reference  
ALTER TABLE estimate_line DROP COLUMN wage_decision,  
ADD COLUMN wd_id uuid REFERENCES wage_decision,  
ADD FOREIGN KEY (wd_id, wage_class) REFERENCES wage_rate(wd_id,
classification);

**Rules:**

1.  A bid can hold several wage decisions, for example a building and a
    heavy decision on one project (Estimating §3.6 "construction type").
    Each estimate line using prevailing-wage labor names one wd_id and
    one classification. base_rate and fringe on the line default from
    wage_rate. Any override needs a reason and shows as Not verified
    (Estimating §4).

2.  **Governing decision.** Exactly one decision per applies_to scope
    can have status Governing. It becomes Governing only through a
    determination (section 4, R-11) recorded by the Contracts Lead, with
    authority and date. Whether a modification governs depends on
    publication timing versus bid opening, which Product 4 WT-1 marks
    Not verified until checked. That check is a regulatory_check (4D.4
    D).

3.  **Modification received** (an SF 30 upload or a user entry): a new
    wage_decision row is created with supersedes_wd_id set and status
    Proposed. In the same transaction:

    - every estimate_line on the old decision is flagged "re-price: wage
      modification";

    - the wage-change reopen rule (steps 3 and 6, plus 2; Appendix B Q8)
      fires;

    - the Pricing Approver's approval is cleared.

This matches Product 4 WT-1 "How BidSuite handles it".

4.  **Export.** Product 3 T5 column P "Wage Decision ID/Mod" is written
    as identifier + " / Mod " + modification_no. The import resolves it
    back to wd_id, and an unknown value is an import error.

5.  **Gate (extends G-5).** Step 6 cannot be accepted while any
    prevailing-wage line has no wd_id, or uses a decision that is not
    Governing.

6.  **Tests:**

    - AT-E1: uploading a wage-modification SF 30 flags every line on the
      old decision, reopens 2, 3 and 6, and blocks READY until the
      Contracts Lead determination and re-approval exist.

    - AT-E10: a line with a classification not in the governing decision
      shows labor cost Unknown.

### 7.4e Bid records (R-11)

*The estimating records listed in the BidSuite Design Verification
Report.*

**Defined elsewhere in this design:**

- purge exemption (11.6);

- bid_version.submitted_snapshot_attachment_id;

- price-cut requests and JV detail (C-7);

- licenses, registration, closeout deadlines and redaction authorization
  (4D).

The records below complete the report's list (Completeness Findings,
"Estimating Module Gaps").

-- Step 1: eligibility check against company licenses / registration /
bonding (Product 2 step 1)  
CREATE TABLE eligibility_check (bid_id uuid REFERENCES bid, check_id
TEXT, kind TEXT CHECK (kind IN  
('License','Registration','Bonding','SiteVisit','Prequalification','SetAside','RestrictedFileAccess')),  
requirement TEXT, company_record_ref TEXT, result TEXT CHECK (result IN
('Meets','DoesNotMeet','Not verified')),  
checked_by TEXT, checked_date date, PRIMARY KEY (bid_id, check_id));  
  
-- Step 3: determinations log (Product 2 step 3 output; Estimating
§3.3)  
CREATE TABLE determination (determination_id uuid PRIMARY KEY, bid_id
uuid REFERENCES bid,  
subject TEXT NOT NULL, determination TEXT NOT NULL, authority TEXT NOT
NULL, -- clause / statute / decision cited  
effective_date date, regulatory_check_id uuid REFERENCES
regulatory_check, -- 4D.4 D  
reviewer TEXT NOT NULL, approval_id TEXT REFERENCES approval_record,
escalated_to_counsel boolean DEFAULT false,  
material TEXT CHECK (material IN ('Y','N','Unknown')));  
  
-- Step 5: quote distribution log (Estimating §3.5: who received each
revision; does each quote cover it)  
CREATE TABLE quote_distribution (bid_id uuid, package TEXT,
package_revision TEXT, recipient TEXT,  
released_by_approval_id TEXT REFERENCES approval_record, sent_date
date,  
quote_level_id TEXT, covers_revision TEXT CHECK (covers_revision IN
('Yes','No','Unknown')),  
PRIMARY KEY (bid_id, package, package_revision, recipient));  
  
-- Step 6: activity schedule (Estimating §3.6: durations from
quantities, crew production, sequencing, access windows)  
CREATE TABLE activity (bid_id uuid, version_id uuid REFERENCES
bid_version, activity_id TEXT,  
description TEXT, work_package TEXT, driving_item_id TEXT, quantity
numeric(18,4), quantity_m TEXT,  
crew_size numeric(9,2), prod_rate numeric(18,4), prod_rate_m TEXT, --
units per labor-hour (C-8)  
hours_per_day numeric(9,2), duration_days numeric(18,4), duration_m
TEXT, -- = qty / (rate × crew × hours)  
predecessors TEXT, access_window TEXT, start_offset_days
numeric(18,4),  
PRIMARY KEY (bid_id, version_id, activity_id),  
FOREIGN KEY (bid_id, driving_item_id) REFERENCES item(bid_id,
item_id));  
-- T6 'Per Duration' lines reference activity_id or the schedule total;
Unknown duration → Unknown amount.  
  
-- Step 7: review record and sensitivity cases (Product 2 step 7
outputs)  
CREATE TABLE review_record (review_id uuid PRIMARY KEY, bid_id uuid,
version_id uuid REFERENCES bid_version,  
reviewer TEXT NOT NULL, scope_checked TEXT NOT NULL, -- quantities,
extensions, rates, coverage, schedule, top items  
findings TEXT, result TEXT CHECK (result IN
('Accepted','ReturnToSteps4to6')), review_date date NOT NULL);  
-- trigger: reviewer must not be the preparer of any item the review
covers (Product 2 step 7)  
CREATE TABLE sensitivity_case (bid_id uuid, version_id uuid, case_id
TEXT, driver TEXT CHECK (driver IN  
('LaborProductivity','LongLeadPricing','Schedule','Other')), assumption
TEXT, price_effect numeric(18,4),  
price_effect_m TEXT, PRIMARY KEY (bid_id, version_id, case_id));  
CREATE TABLE benchmark_variance (bid_id uuid, version_id uuid, item_id
TEXT, unit_cost numeric(18,4),  
benchmark_source TEXT CHECK (benchmark_source IN
('HistoricalActual','PublicBenchmark')),  
historical_cost_id uuid, adjusted_for TEXT, -- date, location, scope  
variance_pct numeric(9,4), explanation TEXT,  
PRIMARY KEY (bid_id, version_id, item_id, benchmark_source));  
  
-- Historical cost store (Estimating §3.7, §3.10; Product 1 step 10
"cost history")  
CREATE TABLE historical_cost (historical_cost_id uuid PRIMARY KEY,
source_bid_id uuid REFERENCES bid,  
source_kind TEXT CHECK (source_kind IN
('BidEstimate','JobActual','AwardTabulation','LawfulCompetitorPricing')),  
business_unit TEXT, cost_code TEXT, description TEXT, unit TEXT,
unit_cost numeric(18,4), unit_cost_m TEXT,  
location TEXT, as_of date NOT NULL, lawful_source_note TEXT,  
CHECK (source_kind \<\> 'LawfulCompetitorPricing' OR lawful_source_note
IS NOT NULL));  
  
-- Step 9: frozen submission snapshot (Estimating §3.9: retain the exact
submitted package and receipt)  
CREATE TABLE submission_snapshot (snapshot_id uuid PRIMARY KEY, bid_id
uuid, version_id uuid REFERENCES bid_version,  
bid_prime_id uuid REFERENCES bid_prime, -- one per prime (C-7)  
package_zip_attachment_id TEXT NOT NULL, manifest_sha256 TEXT NOT
NULL,  
receipt_attachment_id TEXT, submitted_at timestamptz, frozen_at
timestamptz NOT NULL);  
-- immutable: no UPDATE or DELETE (trigger as for item IDs); exempt from
purge (11.6)  
  
-- Open items (Estimating §5: owner, evidence or decision needed,
deadline, effect)  
CREATE TABLE open_item (open_item_id uuid PRIMARY KEY, bid_id uuid,
version_id uuid,  
description TEXT NOT NULL, owner TEXT NOT NULL, needed TEXT NOT NULL,
deadline timestamptz,  
effect_on_bid TEXT NOT NULL, material TEXT CHECK (material IN
('Y','N','Unknown')),  
source_kind TEXT, -- RFI, capture_field, DRAFT blocker, determination,
etc.  
source_ref TEXT, status TEXT);  
  
-- Step 10: closeout (Estimating §3.10); deadlines and validity
extensions are in 4D.6  
CREATE TABLE closeout_record (bid_id uuid PRIMARY KEY, result TEXT CHECK
(result IN ('AWARDED','NOT AWARDED','WITHDRAWN')),  
result_doc_id TEXT, debrief_offered boolean, debrief_requested boolean,
debrief_held_date date, debrief_notes TEXT);  
CREATE TABLE lesson (bid_id uuid, lesson_id TEXT, lesson TEXT NOT NULL,
owner TEXT NOT NULL, action TEXT, status TEXT,  
PRIMARY KEY (bid_id, lesson_id));

**How the records connect:**

- open_item is what the My Bids page (7.9) and the Missing Inputs panel
  (4D.2) list.

- It is populated from RFIs, unmet capture fields, takeoff DRAFT
  blockers and Not verified material determinations.

- **Closeout:** archiving a bid copies its accepted estimate lines into
  historical_cost (source_kind = 'BidEstimate'). Job actuals are
  imported later.

**Tests:**

- **AT-R1:** a submission snapshot cannot be modified or purged.

- **AT-R2:** a review record by the preparer is rejected.

- **AT-R3:** a T6 Per-Duration line follows the activity-schedule
  duration and shows Unknown when that duration is Unknown.

### 7.4f Scope assignment, trade packages and coverage

This section closes the scope-coverage findings F-1 to F-14 from the
"Scope Coverage and Subcontractor ROM Review". It gives each in-scope
item exactly one recorded performer and each trade package a record, and
it checks that nothing is left unpriced, unassigned or priced twice
(Estimating §3.4, §3.5, §3.6, §3.8; Takeoff §1, §5; Purchasing §2A, §3;
Product 2 steps 4–5).

#### Trade packages and scope assignment

CREATE TABLE trade_package (bid_id uuid NOT NULL, version_id uuid
REFERENCES bid_version, package_id TEXT,  
title TEXT NOT NULL, scope_description TEXT, inclusions_to_confirm TEXT,
exclusions_to_confirm TEXT,  
drawing_refs TEXT, work_package TEXT,  
performer TEXT NOT NULL DEFAULT 'Unknown' CHECK (performer IN
('Self-perform','Subcontract','Supplier',  
'Service quote','Mixed','Unknown')),  
make_or_buy_basis TEXT, make_or_buy_approval_id TEXT REFERENCES
approval_record,  
PRIMARY KEY (bid_id, version_id, package_id));  
CREATE TABLE scope_assignment (bid_id uuid NOT NULL, version_id uuid
REFERENCES bid_version, item_id TEXT NOT NULL,  
package_id TEXT, performer TEXT NOT NULL CHECK (performer IN
('Self-perform','Subcontract','Supplier',  
'Service
quote','Owner-furnished','Allowance','Alternate','Excluded','Unknown')),  
furnish TEXT, install TEXT, test TEXT, warrant TEXT, -- each: Company \|
Sub \| Owner \| Other \| Unknown  
exclusion_id TEXT, allowance_id TEXT, basis TEXT,  
PRIMARY KEY (bid_id, version_id, item_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id),  
FOREIGN KEY (bid_id, version_id, package_id) REFERENCES
trade_package(bid_id, version_id, package_id),  
CHECK (performer \<\> 'Excluded' OR exclusion_id IS NOT NULL),  
CHECK (performer \<\> 'Allowance' OR allowance_id IS NOT NULL));  
-- Takeoff and estimate lines reference (bid_id, version_id, package_id)
instead of free-text package names.  
  
-- Quote exclusions as Item IDs, not only text (F-3), and sub flowdown
exceptions linked to T1 (F-13)  
CREATE TABLE quote_scope_item (bid_id uuid, level_id TEXT, item_id
TEXT,  
coverage TEXT NOT NULL CHECK (coverage IN
('Included','Excluded','Qualified')), note TEXT,  
PRIMARY KEY (bid_id, level_id, item_id),  
FOREIGN KEY (bid_id, level_id) REFERENCES quote_level(bid_id,
level_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));  
CREATE TABLE quote_flowdown_exception (bid_id uuid, level_id TEXT,
req_id TEXT, exception TEXT NOT NULL,  
PRIMARY KEY (bid_id, level_id, req_id),  
FOREIGN KEY (bid_id, level_id) REFERENCES quote_level(bid_id,
level_id),  
FOREIGN KEY (bid_id, req_id) REFERENCES compliance_req(bid_id,
req_id));  
  
-- Qualifications, clarifications, assumptions, substitutions for the
bid form and scope letters (F-5, F-6)  
CREATE TABLE qualification (bid_id uuid NOT NULL, version_id uuid
REFERENCES bid_version, qual_id TEXT,  
kind TEXT NOT NULL CHECK (kind IN
('Qualification','Clarification','Assumption','Substitution')),  
text TEXT NOT NULL, applies_to TEXT, bid_prime_id uuid REFERENCES
bid_prime,  
permitted_req_id TEXT, -- T1 row stating the solicitation allows it  
disclosed boolean NOT NULL DEFAULT true,  
PRIMARY KEY (bid_id, version_id, qual_id),  
FOREIGN KEY (bid_id, permitted_req_id) REFERENCES compliance_req(bid_id,
req_id));

The exclusion and unresolved_scope tables (7.4) apply to every bid type
(F-7). Step 2 records, as a T1 row, whether the solicitation permits
exclusions, qualifications and substitutions (F-5).

#### Gate G-12 "Scope coverage"

Step 6 cannot be accepted, and the bid cannot reach READY, until all of
the following hold:

1.  Every in-scope item (takeoff or -EST) has exactly one scope
    assignment with a performer other than Unknown (F-1).

2.  Every bid item / CLIN has at least one priced estimate line or a
    disclosed exclusion (F-11; Product 2 step 4 "Every bid item has
    scope lines").

3.  Every item that a selected quote marks Excluded or Qualified is
    assigned to another performer, an allowance or a disclosed exclusion
    (F-3).

4.  No item has both self-performed cost (labor, material or equipment)
    and a selected sub, supplier or service quote, unless the item is
    split into separate lines with an explanation (F-4, F-10). The 7.6
    double-recovery check includes this item-level test.

5.  Every unresolved scope item has an owner and a treatment, on every
    bid type (F-7).

6.  Every easy-to-miss answer "Out of scope" links to an exclusion, and
    every "Taken off" item has a performer (F-8).

**Release check 15 (extension):** "Exclusions, qualifications and
substitutions only where the solicitation permits them". On a
solicitation that does not permit them, any disclosed exclusion or
qualification fails the check (F-5).

#### Related rules

- **8.6 Service scope lines:** "Cleaning per system" and "Pressure test
  per system" lines default to performer "service quote". Their
  self-performed cost columns are locked to Not applicable (F-10).

- **9.1 Initial Build:** copies the awarded version's scope assignments
  into purchasing_item.responsibility and package_id, and flags any
  later change for review (F-12).

- **Outputs (7.9):** the scope letter to each prime, and the bid's
  qualifications and exclusions list, are generated from qualification,
  exclusion and scope_assignment (F-6).

#### Tests

| **Test**                                    | **Pass condition**                                                                                               |
|---------------------------------------------|------------------------------------------------------------------------------------------------------------------|
| AT-SC1 Sub exclusion picked up              | An item excluded by the selected sub and not reassigned blocks step 6                                            |
| AT-SC2 No double pricing                    | An item with self-performed labor and a selected sub quote is flagged and blocks step 6 until split or explained |
| AT-SC3 Every bid item covered               | A bid item with no priced line and no disclosed exclusion blocks READY                                           |
| AT-SC4 Exclusions only where permitted      | A sealed bid whose solicitation permits no exclusions fails release check 15 when an exclusion is disclosed      |
| AT-SC5 Out-of-scope disclosed               | An easy-to-miss "Out of scope" answer appears on the bid's exclusion list                                        |
| AT-SC6 Service line has no contractor labor | A service cleaning line cannot carry contractor labor cost                                                       |
| AT-SC7 Carried to Purchasing                | Initial Build sets responsibility Subcontract and the package for sub-assigned items                             |
| AT-SC8 Sample bids classified               | WT-1 to WT-3 fixtures have every scope item assigned                                                             |

*Limitations on subcontracting. When the solicitation's T1 rows include
a limitations-on-subcontracting clause, the bid records los_category
(Services, Supplies, General construction, Construction by special trade
contractors, or Mixed, applied as the clause states) and the cap for
that category as a regulatory_check. As checked on 2026-11-26, FAR
52.219-14 caps the amount paid to subcontractors that are not similarly
situated entities at 50% for services, 85% for general construction and
75% for special trade construction, with the cost of materials excluded
for the construction categories; the seeded values are suggestions until
checked on the bid. Each performer in the scope assignment carries
similarly_situated (Yes, No or Unknown, with evidence) from the Vendors
table. Code computes the share from the selected quotes, plugs and
teaming workshare (7.14), on the basis the clause states; Unknown
propagates. Gate G-18 holds step 6 and READY while the share is over the
cap or Unknown. After award, the Purchasing control block shows the
committed share against the cap and 9.8 check 13 re-tests it at each
release. Tests AT-LOS1, AT-LOS2.*

### 7.4g Independent package estimates (ROM) and plug numbers

*An independent rough-order-of-magnitude estimate is made for each
subcontracted, supplier or service-quoted package. It is used to check
quotes, to carry an approved plug when a quote is missing, and as the
second reviewer's benchmark. Grounded in Estimating §3.5, §3.7 and §4,
Purchasing §9 and Product 3 T5. Estimate classes, accuracy bands,
variance flags and plug rules are proposed / not in sources (see 2.1).
No unit cost is supplied by the design or by the AI: every rate comes
from a company rate card, the history store or a bid-time input with its
source.*

*Each ROM class R1 to R3 is mapped to the corresponding class of a
recognized cost-estimate classification, such as AACE International's
recommended practice. The company enters the mapping and each class's
expected accuracy range from the published practice (company setting,
accepted 2026-11-24; the values are Not verified in this design). The
mapped class is printed on every output that shows a ROM; with no
mapping set it reads Unknown. Test AT-ROM10.*

#### What the sources already say

| **Topic**                       | **What the sources say**                                                                                                                                                                   | **Source**                                                              |
|---------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|
| Independent pricing             | "Keep pricing independent, using authorized supplier quotes, company data, and lawful public benchmarks." Never invent prices; never convert a missing price to zero.                      | Estimating §4                                                           |
| Checking quotes against history | The second reviewer must "compare high-impact unit costs to authorized historical actuals or public benchmarks adjusted for date, location, and scope, and explain significant variances". | Estimating §3.7; Product 2 step 7                                       |
| Scope with no quote             | "Identify gaps, overlaps, and make-or-buy options … Assign each scope gap to an owner and record its approved pricing basis or unresolved exposure."                                       | Estimating §3.5; Product 2 step 5 ("Gap owner named; exposure carried") |
| Estimator judgments             | "For an estimator judgment, record the basis, range or exposure, owner, and approval."                                                                                                     | Estimating §4                                                           |
| Budget prices                   | "Budgetary estimate, with basis" is one of six evidence types; a published or budget price "is not a project-specific formal quotation".                                                   | Purchasing §9; User Guide §7                                            |
| Allowances                      | Added "on their documented bases" (Estimating §3.6). On a GMP every undesigned item gets "an allowance with a stated basis or a written exclusion, and a named owner" (Product 4 WT-3).    | Estimating §3.6; Product 4 WT-3                                         |
| Cost formulas                   | Labor Hours = Quantity ÷ Production Rate (units per labor-hour); Labor Cost = Hours × (Base + Fringe) × (1 + Burden %); quantity looked up from takeoff by Item ID.                        | Product 3 Read Me; T5 formulas                                          |
| Confidential working papers     | "Keep confidential quotes, working papers, internal risk allowances, and margin analysis in the internal file."                                                                            | Estimating §3.8                                                         |

**Not in the sources:**

- the terms "ROM", "plug number", "conceptual estimate" and "estimate
  class";

- any accuracy percentage;

- a minimum number of trade quotes at bid stage. Purchasing's "three
  distinct legal selling entities" applies after award.

Everything below that goes beyond the table is labelled **proposed / not
in sources**.

#### Design

##### 1. When a ROM runs

| **Moment**                                    | **Purpose**                                                                                                                                       | **Trigger**                                                                                      |
|-----------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------|
| Before quotes arrive (step 4 → 5)             | A **pre-quote ROM** for every package whose scope assignment is Subcontract, Supplier or service quote, so quotes can be checked when they arrive | The package exists and has at least one quantified item (proposed)                               |
| At leveling (step 5)                          | **Quote check**: each leveled quote is compared with the ROM                                                                                      | A quote is entered                                                                               |
| At quote cutoff with no usable quote (step 5) | **Plug**: the ROM is carried as the package's price                                                                                               | The T3 "Quote Cutoff" event passes with no usable quote; the estimator chooses "Use ROM as plug" |
| Second review (step 7)                        | **Benchmark** for high-impact items                                                                                                               | Estimating §3.7 comparison                                                                       |

##### 2. Inputs (no invented unit costs)

Every rate in a ROM must come from one of these four places, recorded
per line:

| **Input**                             | **Where it comes from**                                                                                                                                                                    |
|---------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Quantities                            | Takeoff Quantity with Waste by Item ID (T4, 8.2). Owner quantities only when the package is priced per unit on the bid form. Calculated with formula when there is no takeoff line (-EST). |
| Scope                                 | The package's scope assignment and trade package (7.4f)                                                                                                                                    |
| Labor rates and production            | Company rate cards (4D.3) and the governing wage decision (4D.4 C, 7.4d). Production rate in units per labor-hour with its basis (7.6).                                                    |
| Material, equipment, other unit costs | Historical cost store (7.4e) adjusted for date, location and scope; or a company rate card; or a bid-time input entered by the estimator with a source and as-of date                      |
| Sub overhead and profit allowance     | A company setting by trade (4D.3, proposed). Unknown until set.                                                                                                                            |
| Duration-based costs                  | The activity schedule (7.4e)                                                                                                                                                               |

A line whose rate has no source is **Unknown**, never zero, and the AI
may not fill it.

##### 3. Estimate class and accuracy band (proposed / not in sources)

The class is set from what the ROM is built on, not chosen freely:

| **Class**                 | **Built from**                                                                                  | **Range**                                                                                                                           |
|---------------------------|-------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------|
| R1 Quantity-based         | Every item quantified from takeoff and priced from a rate card, history or bid-time rate        | Low / likely / high from the low and high values of each rate source, for example the history range or the estimator's stated range |
| R2 Unit-cost from history | A package-level unit cost from history × one driving quantity (for example cost per LF of pipe) | From the spread of the history records used; Unknown if fewer than two records                                                      |
| R3 Budget allowance       | No usable quantities; a stated budget basis                                                     | Low and high entered with a basis; it is an allowance and appears as one                                                            |

Ranges are calculated from the inputs, never from a fixed percentage. A
company may also set a default band per class (4D.3). That setting is
Unknown until entered, because the sources give no accuracy figures.
Recognized industry estimate-classification practices could be used to
choose these bands; **Not verified** here.

##### 4. Output

Per ROM:

- **Header:** package, purpose (Pre-quote, Plug, Benchmark), class,
  basis, preparer, low / likely / high totals with markers.

- **Line items in the T5 layout:** Item ID, quantity, unit, quantity
  source, production rate, labor hours, labor cost, material, equipment,
  sub-tier, other direct cost, total. Each money figure carries low,
  likely and high.

- **Per line:** a rate source (rate card line, history record, bid-time
  input) with as-of date.

- **Evidence class (Estimating §4):**

  - **Calculation** when every input is a verified source;

  - **Judgment** (basis, range, owner, approval) when any rate is an
    estimator's figure;

  - **Open item** when a line is Unknown.

- **Sub overhead and profit** as a separate line, so it can be compared.

- A ROM is **internal** and never appears in a buyer or prime package
  (Estimating §3.8).

##### 5. Use in quote leveling

- **Comparison:** T7 shows, for each quote, the package ROM's likely
  value and range, and the variance = (leveled amount − ROM likely) ÷
  ROM likely.

- **Flags (proposed):**

  - **below ROM low:** "possible missing scope – check exclusions";

  - **above ROM high:** "check scope or premium";

  - **ROM range Unknown:** "no check possible".

These are prompts, not rejections.

- **Selecting a quote outside the ROM range** requires a selection
  reason (Estimating §3.5 "Record why the selected quote is usable and
  competitive").

- **Recomputation:** when the scope map or takeoff changes after a ROM,
  the ROM is marked "stale" and recomputed. The quote comparison shows
  stale until then.

##### 6. Plug numbers

A plug is a ROM carried as a package price when no usable quote exists.
This is the "approved pricing basis or unresolved exposure" of
Estimating §3.5.

1.  **Allowed only after the package's quote cutoff** (T3) or with Bid
    Manager approval before it (proposed).

2.  **Requirements:** the ROM's likely total must be usable (no Unknown
    likely input), with evidence class Judgment and marker Not verified.

3.  **Approvals:**

    - the Pricing Approver must approve the plug (approval record);

    - if (high − likely) or the plug itself exceeds the company
      materiality threshold, the item is material (5.4) and needs the
      approver level for that amount.

4.  **Records created:**

    - a T9 risk-log row with exposure = high − likely and owner;

    - an open item ("quote needed") with owner and deadline;

    - an estimate line with sub_cost from the plug and plug_rom_id.

5.  **Release check 16 (extension):** "Every plug approved, its exposure
    carried in the risk log, and none hidden as a quote".

6.  **A late quote replaces nothing automatically.** It arrives under
    the late-quote reopen rule (7.3), and the estimator chooses between
    quote and plug.

7.  **After award**, a plug carried into Purchasing has evidence type
    "Budgetary estimate, with basis" (Purchasing §9). It is never a
    quotation.

##### 7. Markers and confidence

- **ROM total:** a ROM total with any Unknown likely input is shown as a
  Known subtotal plus an unpriced count, never as a total (5.1).

- **Confidence per line:** High = rate from a verified rate card or at
  least two history records; Medium = one history record or adjusted
  history; Low = estimator-entered rate (proposed).

- **Package confidence:** the lowest line confidence weighted by the
  line's share of the likely total (proposed).

##### 8. Data model

CREATE TABLE rom_estimate (bid_id uuid NOT NULL, version_id uuid
REFERENCES bid_version, rom_id TEXT,  
package_id TEXT NOT NULL,  
purpose TEXT NOT NULL CHECK (purpose IN
('Pre-quote','Plug','Benchmark')),  
rom_class TEXT NOT NULL CHECK (rom_class IN ('R1 Quantity-based','R2
Unit-cost from history','R3 Budget allowance')),  
basis TEXT NOT NULL, prepared_by TEXT NOT NULL, prepared_at timestamptz
NOT NULL,  
total_low numeric(18,4), total_low_m TEXT, total_likely numeric(18,4),
total_likely_m TEXT,  
total_high numeric(18,4), total_high_m TEXT,  
evidence_class TEXT CHECK (evidence_class IN
('Calculation','Judgment','Open item')),  
status TEXT NOT NULL DEFAULT 'Draft' CHECK (status IN
('Draft','Accepted','Stale','Superseded')),  
approval_id TEXT REFERENCES approval_record, -- Pricing Approver,
required when purpose = 'Plug'  
CHECK (purpose \<\> 'Plug' OR approval_id IS NOT NULL OR status =
'Draft'),  
PRIMARY KEY (bid_id, version_id, rom_id),  
FOREIGN KEY (bid_id, version_id, package_id) REFERENCES
trade_package(bid_id, version_id, package_id));  
CREATE TABLE rom_line (bid_id uuid, version_id uuid, rom_id TEXT,
line_no INTEGER, item_id TEXT,  
qty numeric(18,4), qty_m TEXT, unit TEXT, qty_source TEXT CHECK
(qty_source IN ('Takeoff','Owner','Calculated')),  
prod_rate numeric(18,4), prod_rate_m TEXT, -- units per labor-hour
(7.6)  
labor_hours numeric(18,4), labor_hours_m TEXT,  
cost_kind TEXT NOT NULL CHECK (cost_kind IN
('Labor','Material','Equipment','Sub-tier','Other','Sub OH&P')),  
unit_cost_low numeric(18,4), unit_cost_likely numeric(18,4),
unit_cost_high numeric(18,4), unit_cost_m TEXT,  
rate_source_kind TEXT CHECK (rate_source_kind IN
('RateCard','History','BidInput','WageDecision')),  
rate_card_id uuid, rate_card_key TEXT, historical_cost_id uuid, wd_id
uuid, bid_input_source TEXT, rate_as_of date,  
amount_low numeric(18,4), amount_likely numeric(18,4), amount_high
numeric(18,4), amount_m TEXT,  
confidence TEXT CHECK (confidence IN ('High','Medium','Low')),  
CHECK (unit_cost_likely IS NULL OR rate_source_kind IS NOT NULL), -- no
rate without a source  
PRIMARY KEY (bid_id, version_id, rom_id, line_no),  
FOREIGN KEY (bid_id, version_id, rom_id) REFERENCES rom_estimate(bid_id,
version_id, rom_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id),  
FOREIGN KEY (rate_card_id, rate_card_key) REFERENCES
rate_card_line(rate_card_id, key),  
FOREIGN KEY (historical_cost_id) REFERENCES
historical_cost(historical_cost_id),  
FOREIGN KEY (wd_id) REFERENCES wage_decision(wd_id));  
ALTER TABLE quote_level ADD COLUMN rom_id TEXT, ADD COLUMN
rom_variance_pct numeric(9,4),  
ADD COLUMN rom_flag TEXT CHECK (rom_flag IN ('Within range','Below ROM
low','Above ROM high','No check possible','ROM stale'));  
ALTER TABLE estimate_line ADD COLUMN plug_rom_id TEXT; -- set when
sub_cost comes from an approved plug  
ALTER TABLE estimate_line ADD COLUMN plug_risk_id TEXT, ADD COLUMN
plug_open_item_id uuid;

Company settings added to 4D.3 (all Unknown until set):

- default accuracy band per ROM class;

- sub overhead and profit allowance by trade;

- whether a ROM is required for every non-self-performed package or only
  above a dollar value.

##### 9. AI behavior

- **New task EST-15 "ROM draft":**

  - **Inputs:** the package's items, quantities, rate-card lines and
    history records.

  - **Output:** proposed ROM lines that cite the rate source of each
    rate.

  - **Arithmetic:** done in code (7.8).

- **The AI never supplies a rate from its own knowledge.** A missing
  rate goes to missing_inputs (4D.7). AI-proposed lines are Not verified
  until the estimator accepts them.

- **EST-09 (leveling compare)** also lists quote-vs-ROM variances and
  the scope items a low quote may be missing. Proposals only.

- **On a CUI bid with no CUI/ITAR-marked connector**, ROM building is
  manual. All formulas still work (10.5 offline mode).

##### 10. Screens

- **Quotes page, per package:**

  - a ROM tab with a T5-style grid, a rate-source picker per line (rate
    card, history record, bid input), and the low / likely / high
    totals;

  - leveling grid columns "ROM likely", "ROM range" and "Variance" with
    the flags;

  - a "Use ROM as plug" button that opens the approval dialog.

- **My Bids and HOLD reasons:** plug count and total plug exposure per
  bid.

- **Second review page:** ROM benchmark next to each high-impact item.

##### 11. Acceptance tests

| **Test**                  | **Pass condition**                                                                                                                                                         |
|---------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| AT-ROM1 No invented rates | A ROM line without a rate source shows Unknown; the AI task cannot fill it                                                                                                 |
| AT-ROM2 Formulas          | ROM labor hours, labor cost and totals use the T5 formulas; a missing input gives Unknown                                                                                  |
| AT-ROM3 Range             | Low / likely / high come from the rate sources; with fewer than two history records an R2 range is Unknown                                                                 |
| AT-ROM4 Quote flag        | A quote below the ROM low is flagged "possible missing scope"; selecting it requires a reason                                                                              |
| AT-ROM5 Plug gate         | A plug cannot be used before the quote cutoff without Bid Manager approval, and cannot reach price approval without a Pricing Approver record, a risk row and an open item |
| AT-ROM6 Plug not a quote  | A plug never appears as a quotation in T7 or Purchasing; after award its evidence type is "Budgetary estimate, with basis"                                                 |
| AT-ROM7 Stale ROM         | Changing a takeoff quantity marks the ROM stale and blocks its use as a plug until recomputed                                                                              |
| AT-ROM8 Internal only     | ROM lines never appear in a buyer package, scope letter or export marked for release                                                                                       |
| AT-ROM9 Release check 16  | A bid with an unapproved plug fails release check 16                                                                                                                       |

#### Worked example: WT-2 two-phase defense design-build (Product 4)

**Why WT-2.**

- It is the only sample that names subcontracted or outside packages:
  cleaning, pressure testing and relief-valve work priced as a service
  quote, plus delegated design.

- It is a CUI bid with no CUI/ITAR-marked connector, so it shows the ROM
  being built by hand.

- Product 4 assumes **no figures or quantities**, so every quantity and
  rate below is an input, marked with where it will come from. No
  numbers are invented.

**Phase 1:** no price, so no ROM is required (7.3a). **Phase 2:** one
ROM per non-self-performed package.

| **Package (scope assignment)**                                                                                    | **ROM class**   | **Lines (T5 / T5-S layout)**                                                                                                                                                                               | **Quantity source**                                                                       | **Rate source**                                                                                         | **Values now**                                                      |
|-------------------------------------------------------------------------------------------------------------------|-----------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------|
| Critical/oxygen cleaning per system (service quote, 8.6 "Cleaning per system")                                    | R1              | One line per system and process step: process (Lists: Critical Clean / Oxygen Clean / Passivation), labor hours, clean-room or test-stand cost, consumables, lab analysis, documentation (CoC/test report) | System boundaries from the takeoff (8.6); Unknown until measured                          | Service process rate card (4D.3, still Unknown for the company per Product 3 Read Me)                   | All Unknown → ROM shows "no check possible" until rates are entered |
| Pressure testing per system (service quote, 8.6 "Pressure test per system")                                       | R1              | Test type (Hydrostatic / Pneumatic), test pressure, test medium, labor hours, test-stand cost, documentation                                                                                               | Test pressure and medium from the spec, else Unknown (8.6)                                | Service process rate card                                                                               | Unknown                                                             |
| Relief-valve recertification (service quote)                                                                      | R1 or R2        | Valve count × recertification rate                                                                                                                                                                         | Count from the valve schedule (8.6 "Valve and specialty set")                             | Service process rate card, or history if the service provider has priced recertification before         | Unknown                                                             |
| Delegated design (Subcontract: design consultant)                                                                 | R2 or R3        | Design fee by discipline; delegated-design items from design_basis (7.4)                                                                                                                                   | Delegated-design list from the solicitation (WT-2: "delegated design must be identified") | History of design fees on past design-build bids (7.4e), or an R3 budget basis entered by the estimator | Unknown; if no history, R3 with a stated basis, low/high and owner  |
| Cybersecurity/CUI handling, installation access, export-control costs (Self-perform or Subcontract per scope map) | R3 until scoped | One line each, as WT-2 lists them                                                                                                                                                                          | —                                                                                         | Bid-time input with source                                                                              | Unknown; listed as open items                                       |

**What the program does on WT-2:**

1.  When the scope map assigns the three service packages to "service
    quote", it creates pre-quote ROMs. They show Unknown rates and list
    the service process rates as Missing Inputs (owner: service
    estimating).

2.  When the service provider's service quote arrives from its own
    instance (8.6), T7 compares it with the ROM once rates exist. Until
    then the comparison reads "no check possible".

3.  If no delegated-design proposal arrives by the T3 quote cutoff, the
    estimator may build an R3 ROM with a stated basis and carry it as a
    plug. That needs a Pricing Approver approval, a T9 risk row with the
    exposure, an open item "design proposal needed", and release check
    16.

4.  The plug and the ROMs stay in the internal file and never appear in
    the Phase 2 price volume (AT-ROM8).

### 7.4h State, local and commercial contract requirements

Basis: Extension – user-accepted (U), decided 2026-11-24, from the
Contracting and Bid-Flow Design Review, finding F-09 and F-18 (not in
source documents); see 2.1.

*Requirements of state, local and private contracts.*

Prevailing wage beyond federal. wage_decision (7.4d) also holds
issuing_authority (Federal, State, Local) and authority_ref. State and
local determinations follow the same governing, supersession and reopen
rules as federal ones. Whether a state act applies is a
regulatory_check. Example to verify per project: a state prevailing-wage
act for state public projects, and whether that state exempts projects
that use federal funds; each is checked for the project's state.

State bid certifications. A state_certification record per bid holds the
type, form, statute citation, signer and evidence file. Forms are added
through the form mapper (4C). Examples to check on each solicitation:
state public-entity crime rules and state E-Verify laws, some of which
also require each subcontractor's affidavit, kept by the contractor for
the contract's life (carried to 9.7).

Participation goals. Where the solicitation sets DBE, MBE, WBE or
similar goals, the bid records the goal, each listed firm with its
certification evidence and committed amount, and a good-faith-effort
record when commitments fall short of the goal.

Tax treatment. Pricing inputs (4D.4 B) include tax_treatment: Taxable,
Exempt with certificate, Owner direct purchase, or Unknown. An exemption
is never assumed (9.3).

Contract-terms checklist (bid types State and local and Commercial, step
3). Seeded items, each answered from the contract with a citation or
left Unknown: liquidated damages; indemnity; warranty; insurance limits
and endorsements; payment terms, including pay-when-paid or pay-if-paid;
retainage; lien rights and notices; termination; dispute resolution;
consequential-damages waiver. A material item opens a T9 risk row, and
step 3 cannot be accepted while a material item is unanswered.

Release check 18 (extension): required state and local certifications
are signed, and participation goals are met or good-faith efforts are
documented. Not applicable, with a reason, when the solicitation has
none.

Tests: AT-ST1, AT-ST2, AT-ST3.

### 7.5 Pricing strategies (from A2)

The bid's Q4 answer selects one strategy; hybrids compose several, one
per bid line.

class PricingStrategy(Protocol):  
payment_type: str  
required_inputs: tuple\[str, ...\] \# A2 "Required inputs" column  
def price(self, c: "BidContext") -\> "PricingResult": ... \# A2
"Calculation"; Unknown propagates  
def validate(self, c: "BidContext") -\> list\["Finding"\]: ... \# e.g.
CPPC flag -\> Contracts Lead  
  
\# Implementations: LumpSum, FixedPriceEpa, UnitPrice, Gmp, CostPlusFee,
TimeAndMaterials, Joc, Incentive  
  
class UnitPriceStrategy: \# unit-rate derivation stated  
payment_type = "Unit price"  
required_inputs = ("owner bid quantities", "allocated selling price per
bid line", "buyer rounding rule")  
  
def price(self, c):  
\# unit rate = allocated selling price / OWNER quantity, rounded by the
buyer's rule;  
\# extended = owner qty x unit rate. Cost stays on the internal takeoff
quantity  
\# (Quantity with Waste); the owner-vs-internal variance goes to the
risk log.  
return PricingResult.from_lines(  
line.with_unit_rate(c.rounding(line.selling_price / line.owner_qty)) \#
Tracked math  
.with_extended(line.owner_qty \* line.unit_price) \# owner qty, never
internal  
.with_qty_variance(line.owner_qty - line.internal_qty)  
for line in c.bidform_lines  
)  
  
class GmpStrategy: \# WT-3  
payment_type = "GMP"  
required_inputs = ("cost of work", "general conditions", "fee",
"allowances",  
"contingency and its owner", "design basis")  
  
def price(self, c):  
return PricingResult.total(sum_tracked(g.amount for g in
c.gmp_components)) \# Unknown propagates  
  
def validate(self, c):  
f = \[\]  
f += \[Finding.hold(f"GMP component {g.component} Unknown") for g in
c.gmp_components if not g.amount.usable\]  
f += \[Finding.hold(f"Unresolved scope {s.scope_id}: no owner or
treatment")  
for s in c.unresolved_scope if not s.owner or s.treatment ==
"Unknown"\]  
if sum_tracked(a.amount for a in c.allowances if a.in_gmp) !=
c.gmp("Allowances"):  
f.append(Finding.hold("Allowance total not reconciled to GMP
breakdown"))  
if not c.gmp_contingency_owner:  
f.append(Finding.hold("Contingency ownership not stated"))  
if not c.design_basis or not c.design_basis.revision:  
f.append(Finding.hold("Design basis (drawing set and revision) not
stated"))  
return f  
  
class LumpSumStrategy: \# Product 2 B, escalation owner  
payment_type = "Lump sum / FFP"  
required_inputs = ("full required scope", "escalation bearer")  
def validate(self, c):  
return \[\] if c.escalation and c.escalation.bearer != "Unknown" else
\[  
Finding.hold("Escalation bearer not identified")\]  
  
\# Design-build bids (any payment type) also require design_basis:
design maturity,  
\# delegated design, design fee and design contingency (Est. 3.4; WT-2),
else HOLD.

The EPA and incentive strategies store the contract's formula as text
with a source reference and never apply an unverified formula to the bid
price.

*Each strategy's required inputs are 4D capture fields; see 7.5a for
every payment type.*

### 7.5a Pricing inputs by payment type (R-5)

*Binds each pricing strategy to the 4D.4 B capture fields with the
Product 2 §B calculation and hold rules.*

**Integration:**

- Section 4D (4D.4 B, 4D.6) defines the fields per payment type and the
  pricing_terms table.

- This section binds each PricingStrategy to those fields, states the
  calculation from Product 2 §B, and the validation.

- Every strategy's required_inputs is a tuple of capture_field keys, so
  the Missing Inputs panel and gate G-4 come from one definition.

| **Strategy**     | **required_inputs (capture_field keys)**                                           | **Calculation (Product 2 §B)**                         | **validate() → HOLD when**                                                                                                  |
|------------------|------------------------------------------------------------------------------------|--------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|
| LumpSum          | escalation.bearer, escalation.basis                                                | Sum of costs + indirects + markups on documented bases | bearer Unknown; an EPA clause exists but escalation is priced (double recovery)                                             |
| UnitPrice        | bidform.owner_qty, bidform.rounding_rule                                           | Owner quantity × unit rate per line (7.7)              | any owner_qty Unknown                                                                                                       |
| Gmp              | gmp.\* ×5, gmp.contingency_owner, design_basis.\*                                  | Cost of work + GC + fee + allowances + contingency     | GmpStrategy rules (7.5)                                                                                                     |
| TimeAndMaterials | tm.rate_schedule, tm.material_handling_pct, tm.ceiling                             | Rate × estimated hours; materials at cost + handling   | ceiling Unknown when the contract states one; estimate above the ceiling (flag to the Pricing Approver)                     |
| FixedPriceEpa    | epa.base_price, epa.index_ref, epa.formula_text, epa.formula_source                | Base price; formula stored, never applied              | formula_source missing; formula still Not verified at release                                                               |
| Joc              | joc.book_edition, joc.book_edition_check, joc.coefficients, joc.non_prepriced_rule | Book price × quantity × coefficient                    | book edition has no regulatory_check (Product 2: "verified before use"); a line with no book item and no non-prepriced rule |
| Idiq (order)     | idiq.master_terms_ref, idiq.order_terms_ref, idiq.ceiling, idiq.min, idiq.max      | As for the order's payment type                        | order quantity not supported by the order (Estimating §2: "Use only supported order quantities"); order total above ceiling |
| CostPlusFee      | cpf.reimbursable_categories, cpf.fee_basis                                         | Reimbursable estimate + fee                            | fee basis is a percentage of cost → cpppc_flag set, routed to the Contracts Lead (Estimating §2)                            |
| Incentive        | inc.target_cost, inc.target_fee, inc.share_ratio, inc.formula_text                 | Target and share ratio; formula stored                 | formula Not verified at release                                                                                             |

\# example binding; the other strategies follow the table.  
class JocStrategy:  
payment_type = "JOC"  
required_inputs = ("joc.book_edition", "joc.book_edition_check",
"joc.coefficients", "joc.non_prepriced_rule")  
def price(self, c):  
return PricingResult.from_lines(  
line.with_extended(line.book_unit_price \* line.qty \*
c.terms("joc.coefficients").for_line(line))  
for line in c.joc_lines) \# Tracked math; Unknown propagates  
def validate(self, c):  
f = c.missing(self.required_inputs) \# one Finding per Unknown capture
field (G-4)  
if not c.regulatory_check_verified("joc.book_edition_check"):  
f.append(Finding.hold("JOC unit-price book edition not verified (Product
2 §B)"))  
f += \[Finding.hold(f"Line {l.bid_line}: not in book and no
non-prepriced rule")  
for l in c.joc_lines if l.book_item is None and not
c.terms("joc.non_prepriced_rule").usable\]  
return f

The other Estimating §2 inputs that 4D already captures are wired here
as follows:

- **Responsiveness criteria (Q2)** become T1 rows at step 2.

- **Host-country requirements (Q1)** become a step 3 determination.

- **The evaluated-price rule** is read by AT-S6.

**Tests:** one AT-C4 case per strategy, with one required input removed
(4D.5), plus:

- **AT-E8:** a JOC line priced against an unverified book edition keeps
  HOLD;

- **AT-E9:** a T&M estimate above its ceiling raises a Pricing Approver
  finding.

### 7.5b Cost proposals for negotiated and sole-source pricing

Basis: Extension – user-accepted (U), decided 2026-11-24, from the
Contracting and Bid-Flow Design Review, finding F-05 (not in source
documents); see 2.1.

*A cost-proposal path for negotiated and sole-source pricing, including
requests from primes for the company's cost data.*

When it applies: procurement_phase RFP or NegotiatedRevision, a
sole-source buy, or a prime's request for cost data (common for service
providers quoting to defense primes). A CostProposal strategy is
registered with the 7.5 strategies.

- **Cost elements:** direct labor by category (hours × rate); direct
  material; subcontracts; other direct costs; indirect costs (overhead,
  G&A) as rates applied to stated bases; facilities capital cost of
  money where the company claims it; profit or fee. Each rate is Tracked
  with its source (company rate record or forward-pricing basis). A
  missing rate is Unknown.

- **Data requirement:** whether certified cost or pricing data, other
  data, or no data is required is a regulatory_check. Thresholds and
  exceptions are Not verified in this design because they change. When
  certified data is required, the data-currency date is recorded, and
  after price agreement the Authorized Official records the certificate
  as a human approval with evidence.

- **Allowability:** on cost-type and incentive work, each cost line is
  tagged Allowable, Unallowable or Not verified, with its basis.
  Unallowable costs are excluded from the proposed price and kept in a
  separate record.

- **Sub cost data:** when the prime contract requires subcontractor cost
  data, Purchasing raises a request per sub package and tracks its
  receipt and analysis (9.8 check 10).

- **Output:** the buyer's format when one is prescribed (template
  uploaded through the form mapper), otherwise a standard cost-element
  workbook.

Gate G-16 holds step 6 acceptance and price approval while any element,
rate source, data-currency date or certification decision is missing.
Tests: AT-CP1, AT-CP2.

*Gate G-16 also covers three regulatory_checks on a cost proposal:
whether Cost Accounting Standards apply and, if so, the coverage and the
disclosure-statement status; whether the contract type needs an adequate
accounting system and the evidence the company holds; and the certified
cost or pricing data threshold, taken from the threshold table (4D.4 D)
by the bid's regulation_baseline and expected award date rather than
from a fixed number. The data-requirement decision records which
threshold row it used. Test AT-CP3.*

### 7.6 Estimate calculations

All formulas are visible in the grid and in the exported workbook as
live Excel formulas.

- Labor hours = quantity ÷ production rate, where the production rate is
  in units per labor-hour, with basis and season adjustment (Product 3
  T5, column "Production Rate (units per labor-hour)"). Crew ID and crew
  size are recorded for scheduling and durations only and do not
  multiply labor hours.

Quantity basis: an estimate line&apos;s cost quantity is the takeoff
Quantity with Waste for the same Item ID, looked up and never retyped
(Product 3 T5 Quantity = T4 Quantity with Waste); quantity source
Takeoff. Owner bid quantities (source Owner) are used only to extend
unit prices on the bid form (T10), never to cost the work. A line with
no takeoff line (-EST) uses a Calculated quantity with its formula and
source. Takeoff purchase-unit rounding is not applied to cost
quantiC-11)

- Labor cost = hours × (base rate + fringe) × (1 + burden %). Base rate
  and fringe must cite a wage decision ID and modification when one
  applies; otherwise Not verified. The wage decision is captured per
  4D.4 C and linked per 7.4d.

*Base rate, fringe and burden % on a T5 line come from the bid rate
table (4D.3). That table starts from the company rate card and may be
changed for this bid; each line shows which applies (Company rate card
or Bid rate).*

- Equipment cost = hours × rate, with Owned/Rental and "rate includes"
  (operator, fuel, maintenance, transport) recorded.

- Time-related general conditions = rate × duration, where duration
  comes from the activity schedule derived from quantities, crew
  production and access windows.

- OCIP/CCIP: enrolled coverages are removed from burden and from leveled
  quotes; only non-covered coverages and deductibles are priced.

- Markup on cost vs margin on revenue are separate fields; the program
  shows both: selling price = cost × (1 + markup) and margin = (price −
  cost) ÷ price.

- Double-recovery check flags any cost category priced in more than one
  of: quote, labor burden, indirect, markup.

*Gate G-12 also applies an item-level test: no item may carry both
self-performed cost and a selected sub, supplier or service quote
(7.4f).*

### 7.7 Bid-form reconciliation algorithm

1.  Roll up estimate_line.direct_cost by bid item/CLIN.

2.  Allocate indirects and markup to bid lines by the documented method
    (stored on the bid).

3.  Apply the buyer's rounding rule per line; derive each unit rate as
    the line's allocated selling price ÷ owner quantity
    (unit_rate_basis), then compute extended = owner quantity × unit
    price; cost stays on the internal takeoff quantity with waste, and
    the quantity variance is recorded on the line and in the risk log.
    Where the buyer gives no quantity, the internal quantity is used and
    recorded as the basis.

4.  Compute the evaluated total using bid_routing.evaluated_price_rule
    (base only, base + options, selected alternates, etc.).

5.  Compare: internal estimate total, approved selling price, sum of bid
    lines, evaluated total. A zero difference passes. A non-zero
    difference passes AT-S6 only if it falls in an allowed category
    (base vs evaluated total, evaluated total vs maximum potential
    value, buyer rounding, owner vs internal quantity), carries a
    written explanation and has a Pricing Approver approval record; any
    other difference, or an Unknown one, fails and keeps the bid on HOLD
    (Appendix B Q4).

### 7.8 AI tasks in the estimating module

Each task has a prompt derived from the estimating prompt section named,
a JSON schema for the response, and a human acceptance step. AI results
land as proposals marked Not verified.

***The prompt is not fixed text:** it is built at run time from that
task's in-code dynamic prompt template, filled with this bid's data
collected during bid processing (10.2a).*

| Task ID                        | Step | Input sent                                                                                 | Structured output                                                                                          | Human acceptance                            |
|--------------------------------|------|--------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------|---------------------------------------------|
| EST-01 Register                | 1    | File names, extracted title blocks, first pages                                            | Document register rows (T2)                                                                                | Bid Coordinator confirms each row           |
| EST-02 Missing inputs          | 1    | Register + routing                                                                         | Prioritized missing-input list                                                                             | Bid Manager                                 |
| EST-03 Bid/no-bid draft        | 1    | Eligibility, capacity, calendar                                                            | Reasons to bid / hold / decline                                                                            | Bid Manager decides                         |
| EST-04 Route                   | 1–2  | Solicitation text                                                                          | Q1–Q4 answers with page citations, evaluated-price rule                                                    | Contracts Lead                              |
| EST-05 Compliance extract      | 2    | Solicitation, forms, addenda (chunked)                                                     | Compliance rows (T1) with source location; conflicts as RFIs                                               | Bid Coordinator, row by row                 |
| EST-06 Legal screen            | 3    | Compliance rows, triggers                                                                  | Screens marked Not verified with the official section to check                                             | Contracts Lead verifies on official sources |
| EST-07 Scope map               | 4    | Takeoff items, bid form                                                                    | Item → bid item/CLIN mapping, unmapped items                                                               | Estimator                                   |
| EST-08 Quote extract           | 5    | One quote PDF at a time                                                                    | Quote fields (T7) with inclusions/exclusions                                                               | Estimator                                   |
| EST-09 Leveling compare        | 5    | Extracted quotes for one package                                                           | Gaps, overlaps, suggested adjustments with basis                                                           | Estimator selects                           |
| EST-10 Basis draft             | 6    | Estimate lines and sources                                                                 | Basis-of-estimate narrative                                                                                | Estimator                                   |
| EST-11 Challenge               | 7    | Estimate, history                                                                          | Variance list, sensitivity cases                                                                           | Second Reviewer                             |
| EST-12 Package draft           | 8    | Approved price, evaluation factors                                                         | Factor-to-evidence map, scope letter draft (sub bid)                                                       | Bid Coordinator                             |
| EST-13 Addendum impact         | 9    | New addendum + register                                                                    | Affected requirements, items, forms; steps to reopen                                                       | Estimator, Bid Coordinator                  |
| EST-14 Checkpoint              | Any  | Database state                                                                             | Checkpoint summary report                                                                                  | None (report only)                          |
| EST-15 ROM draft               | 4–5  | Package items, quantities, rate-card lines, history records                                | Proposed ROM lines citing a rate source for every rate; missing rates in missing_inputs                    | Estimator accepts row by row                |
| EST-18 Wage determination read | 3    | The attached wage determination or state rate sheet (T2)                                   | Proposed wage_decision header and wage_rate rows (classification, base rate, fringe), each citing its page | Contracts Lead                              |
| EST-19 RFI draft               | Any  | One recorded conflict, Unknown or missing input, with its documents                        | Draft RFI (question, conflict between, impact on quantity, suggested resolution) with citations (T8)       | Estimator or Bid Coordinator                |
| EST-20 Meeting notes           | 1–4  | Uploaded pre-bid minutes, site-visit notes or typed notes                                  | Proposed RFIs, assumptions, calendar events and compliance rows, each citing the notes                     | Bid Coordinator                             |
| EST-21 Cost codes              | 4–6  | Takeoff and estimate lines with no cost code; the bid's cost-code list (4B)                | Proposed cost code per line, chosen only from the list; a line it cannot match stays Unknown               | Estimator                                   |
| EST-22 Qualifications draft    | 8    | Accepted assumptions and exclusions, open RFIs, scope map (7.4f)                           | Draft clarifications and exclusions list for the bid, each item citing its record                          | Bid Manager                                 |
| EST-23 Supplier message draft  | 5    | One package's scope, inclusions, exclusions and due date; the invitation record (7.9c)     | Draft invitation or reminder email to one supplier                                                         | Estimator, who alone can send it (7.9c)     |
| EST-24 Debrief summary         | 10   | Award debrief, public award document, variance report A6 (7.9b), closeout lessons (4D.4 F) | Proposed lessons-learned entries with citations                                                            | Bid Manager                                 |

No task can set an approval, a status, or a price used in the bid;
arithmetic is always done in code, never by the model.

How AI tasks start. No AI task starts by itself. A task runs only when a
user who may work on that step presses its button or accepts an offer to
run it, and that user is recorded in ai_call_log. When an event makes a
task useful, BidSuite shows an offer instead of running it: a new
addendum or SF 30 offers EST-13, a newly uploaded quote offers EST-08,
an uploaded award document offers EST-16, and a newly uploaded drawing
set offers TKO-01. EST-14 runs when a user asks for a checkpoint report.
Reason: every call costs money, must pass the data-handling gate (5.5)
and is a human choice. Built in block B28; test AT-E25; requested by the
design owner on 2026-11-25 (origin U).

*Two more tasks, each with its own prompt template (10.2a): EST-16 Award
comparison (7.12): the award document plus the submitted snapshot;
output is the differences in price, quantities, scope, options and
terms, with citations; the Bid Manager accepts each. PUR-06 Award-record
draft (9.8): the package's quotes, ROM and estimate basis; output is a
draft basis and price-reasonableness narrative; the buyer edits and the
approver decides.*

*Further tasks and extensions, each with its own prompt template (10.2a)
and a human acceptance step: EST-04 Route also proposes the NAICS code,
size standard, set-aside type and subcontracting-plan requirement with
page citations (4D.4 A); EST-17 Change impact proposes, for one contract
change, the affected requirements, Item IDs, packages and clauses with
citations (7.13), accepted by the Contracts Lead; PUR-07 Terms
comparison proposes the differences between a package's terms and the
prime's terms (9.8a), accepted by the Contracts Lead. As for every task,
the model never sets a status, an approval or a price.*

Assist tasks EST-18 to EST-24 (decided by the design owner on
2026-11-26; see 2.1) follow the same rules as every task above: each has
its own prompt template (10.2a), runs only when a person starts it or
accepts an offer, returns Not verified rows with citations, and changes
nothing until the acceptor in the table accepts each row. Offers: an
uploaded wage determination or state rate sheet offers EST-18; a
recorded conflict, Unknown or missing input shows Draft RFI (EST-19)
beside it; uploaded meeting minutes or site-visit notes offer EST-20;
lines without a cost code offer EST-21; the Package step offers EST-22;
a package's Quotes page offers EST-23 (7.9c); and a closed bid with a
debrief or public award document offers EST-24. EST-18 copies values
from the determination; the program does every total, and gate G-5 still
decides which determination governs. EST-21 may choose only a code from
the bid's cost-code list.

### 7.8a Program checks that need no AI

Basis: Extension – user-decided (U), decided by the design owner on
2026-11-26 (not in source documents); the check details are design
choices (D); see 2.1.

These checks run in code on every save or upload. They cost nothing per
use and need no connector.

- Addendum and duplicate detection: on every upload the program compares
  the file's SHA-256 hash with the bid's documents; an identical file is
  shown as a duplicate and is not registered twice. A file whose name,
  title block or first page names an addendum, an amendment or an SF 30,
  or that carries the number of a registered document or sheet with a
  new revision, is proposed as a new addendum or revision in the
  document register (T2), and the offer to run EST-13 appears. The Bid
  Coordinator confirms each proposal. Test AT-E39.

- Quote validity: each quote's Expiration (T7) is compared with the
  bid's due date and with the end of the bid validity period (4D.4 E). A
  quote that has expired, or expires before either date, is flagged on
  the Quotes page and among the estimate's open items, and the estimator
  is notified at the 11.6 intervals before it expires. The flag is a
  warning and adds no release check. A quote with no Expiration shows
  Unknown. Test AT-E40.

- Related checks elsewhere: supplier qualification expiry (9.7),
  quote-against-ROM flags (7.4g, gate G-13), the double-count check
  across packages (8.3a) and the form fill review (7.10).

### 7.9 Web pages and outputs

- **My Bids:** each bid's status (HOLD reasons listed), due date
  countdown in the bid's time zone, current step and open material items
  with owner, deadline and effect; a **New bid** and **New service
  quote** button.

- **Bid workspace:** one tab per A3 step and one grid per template
  (T1–T12), filterable, editable in the browser, with Item ID links into
  Takeoff and Purchasing. Long AI tasks run in the background with a
  progress indicator and a result review panel.

- **Approvals inbox:** items waiting for the signed-in user's
  designations; approving records name, designation, date and an
  evidence file.

- **Release page:** the T12 checklist; the Authorized Official's
  approval records evidence; status moves to SUBMITTED only after a
  receipt file is uploaded.

- **Documents page:** every upload and output with version, date and
  download (4C).

- Reports page: the bid-team reports B1 to B8 for the bid, and for Bid
  Managers a Reports page under Home with the management reports A1 to
  A7 and report schedules (7.9b).

- **Outputs:** filled buyer forms from the form library; internal
  estimate and basis of estimate (.xlsx); compliance and evaluation
  cross-reference; release decision record (PDF); subcontract scope
  letter and flowdown review per prime (bid_prime) and post-bid
  price-cut request record; JV split record (jv_detail, jv_partner); GMP
  breakdown with allowances, exclusions, contingency owner and design
  basis; service-quote letter. Every output is generated for a specific
  bid version.

### 7.9a Bid Raw Data export

Basis: Extension – user-decided (U), decided by the design owner on
2026-11-24 (not in source documents); see 2.1.

*One Excel export, "Bid Raw Data", puts every template and the other
useful data the bid holds into one workbook, filled with the bid's
current data.*

Where and when. A "Download Bid Raw Data" button on the bid workspace
and on the Documents page (4C). Any User who can see the bid can export
it at any time and in any status; it is generated on demand from the
selected bid version, saved to the Documents page with version and date,
and the download is logged (6.1). The file name is
Bid_Raw_Data\_\<bid\>\_\<YYYY-MM-DD\>\_v\<version\>.xlsx. It is a record
for reading, checking and sharing inside the company; it is not an
import path (the estimate workbook round trip, 7.9, stays the only Excel
import).

Sheets, in order:

- **Read Me:** what the file is, export date and user, bid version, and
  how to read it.

- **Bid Header:** identity, routing (4D.4 A), payment type and pricing
  inputs (4D.4 B), dates, delivery and release inputs (4D.4 E), offer
  and selling-price totals, status and hold reasons, and copy source
  (7.3c).

- **Company and Registration:** legal name, UEI, CAGE, SAM.gov dates,
  representations and certifications, SPRS assessment date and CMMC
  status, bonding and licenses (4D.3).

- **Bid Team, Approvals, Gates and Status:** every designation and
  person, every approval with evidence and status, and every gate with
  its current status and reason.

- **T1 to T12, including T5-S:** each template in its Product 3 layout
  with its dropdowns and live formulas, as in the estimate workbook
  export (7.9). Cross-sheet links work inside the file (for example T10
  rollups from T5 and the T6 price check).

- **Labor Rates:** company and bid rates side by side, source, who
  changed them and why, and the governing wage decision rate with a
  below-decision flag (4D.3).

- **Wage Decision and Regulatory Checks:** the 4D.4 C and 4D.4 D
  records.

- **Forms Register:** every 7.10 form with its edition and marker, the
  program support, whether this bid uses it, and where its data sits in
  the file.

- **Form data sheets:** one sheet per form used on the bid, holding the
  values the program fills or exports: SF 1442 offer data and bid
  schedule, SF 24 bid bond data, SF 30 amendments and acknowledgments,
  SF 1449 or SF 18 schedule lines on service quotes, the schedule of
  values for AIA G702/G703 or an owner's form (from T10), and AIA
  A310/A312 data on commercial bids. Signature, certification and
  bond-execution fields are always shown as left blank.

- **Post-Award Data:** award setup (7.12), SF 25/25A bonds, insurance,
  key dates and the contract record; cost proposal (7.5b) and state and
  local requirements (7.4h) when they apply. Each shows "Not applicable"
  with a reason until it does.

- **Lists:** dropdown values.

Rules. Values keep their markers: Unknown is never exported as zero, Not
verified stays Not verified, and each value shows its source. The export
never adds data that the bid does not hold. On a bid with FCI, CUI or
export-controlled information the marking banner is added to every sheet
(4C), the export follows the data-handling gate, and the file stays
inside the CMMC boundary like any other bid file. Test: AT-E17.

***The Bid Raw Data export also carries these records:** Bid Header
holds NAICS code, size standard, set-aside type, subcontracting-plan
requirement, limitations-on-subcontracting category and cap, and teaming
agreements; Company and Registration holds the CMMC detail (4D.4 E),
size status by NAICS, socioeconomic certifications and the SAM.gov
re-check and retention settings; T12 shows all 21 release checks;
Post-Award Data holds contract changes (7.13), at-risk purchases (9.1),
prime closeout (7.12a) and the retention clock (11.6). Each shows
Unknown, Not verified or Not applicable with a reason until the bid
holds it. Test AT-E17.*

*A Defaults sheet lists every Appendix B default with its kind, the
value this bid uses, the company's current value and the reset value, so
a reader can see where the bid differs from the company default.*

### 7.9b Bid team and management reports

Basis: Extension – user-decided (U), decided by the design owner on
2026-11-26 (not in source documents); the restricted-bid rule, the email
attachment rule and the record fields are design choices (D); see 2.1.

*The program makes the reports below in addition to the outputs in 7.9.
Every report downloads as Excel and as PDF, and any report can be sent
on a schedule by email (Scheduling and email, below). Reports only read
data: running one never changes a record, and every run is logged with
the user or schedule, the filters, the time and the file hash.*

*Who sees them. Bid-team reports B1 to B8 are on each bid's Reports page
for anyone who can see the bid. Management reports A1 to A7 are on a
Reports page under Home for Users holding the Bid Manager designation
(4A), read-only, across all bids. A bid whose information category is
CUI or Export-controlled appears in a management report only when the
person running it, or the recipient of a scheduled copy, is on that
bid's team; otherwise the report counts it as one restricted bid and
shows nothing else about it.*

*Values. Every figure keeps its marker: Unknown is never shown as zero,
Not verified stays Not verified, and a total that includes an Unknown
shows the known subtotal and the count of Unknown items (5.1). A report
holds only data the program holds; nothing is estimated or filled in to
complete it.*

*Management reports (Bid Manager):*

- A1 Bid log: every bid and service quote in the chosen period with bid
  type, business unit, customer or agency, our role, due date, status
  with HOLD reasons, current step, bid/no-bid decision, price as
  submitted (Unknown before release), owner and result.

- A2 Win/loss and hit rate: results of released bids by bid type,
  customer, business unit, NAICS code and service line, with the result
  reason, debrief notes and lessons (step 10). The hit rate counts
  awarded bids against released bids in each group; bids with no
  recorded result are listed and left out of the rate. Competitor
  results may be recorded only from a public award document (for example
  a public bid tabulation or award notice) attached to the bid's result
  record: competitor name, price as published and rank. Names taken from
  that document are not flagged by the competitor-name rule in 5.6,
  which still applies to leveling notes.

- A3 Deadline and workload calendar: every T3 calendar event, step 10
  deadline and pending approval on open bids for the next 30, 60 or 90
  days, by owner and by date, with each person's count of open items.

- A4 Bonding capacity use: open bid bonds and bid guarantees, bonds
  required on bids awaiting award, and the backlog figure, against the
  single and aggregate bonding capacity in company settings (4D.3). A
  Bid Manager enters the backlog figure with an as-of date; with no
  capacity or backlog entered, the remaining capacity is Unknown.

- A5 Company expiring items: every company record with an expiry or
  re-check date in the chosen window, such as insurance certificates,
  contractor licences, SAM.gov registration, size status and
  socioeconomic certifications, the surety letter, quality and VR
  certificates, and subcontractor insurance and qualification evidence
  (9.7), each with its owner and the date it lapses. A record with no
  date shows Unknown.

- A6 Estimate, award and buyout variance: for awarded bids in the
  period, price as submitted, award value, committed buyout cost and
  margin at each stage, by cost code, rolled up across jobs from each
  job's buyout-versus-estimate variance (purchasing handoff summary,
  Section 9).

- A7 Cost history: unit costs and production rates from the company's
  own historical_cost records (7.4e), by cost code, item, size and
  source bid, with their dates and recorded adjustments. Only the
  company's own past bids, buyouts and job actuals are used; no
  purchased cost data.

*Bid-team reports (each bid):*

- B1 Bid summary: one page for review meetings with price, margin,
  contingency, the top risks from T9, exclusions and qualifications,
  open material items with owners, and release-check status (T12), for
  one bid version.

- B2 Version comparison: the differences between two versions of a bid:
  lines added, removed or changed with old and new quantity and price,
  scope assignment, exclusions and qualifications, and the change in
  total.

- B3 Quote coverage and outreach log: for each package, every
  subcontractor and supplier invited, with date, method and contact, the
  response (quoted, declined with reason, or no response) and the quote
  received (T7), plus the small and disadvantaged business outreach
  recorded for state good-faith-effort forms and federal subcontracting
  plans. Each invitation is a record entered when the request is sent;
  the program does not send invitations.

- B4 Addenda impact: each addendum and SF 30 amendment with its
  acknowledgment, the steps it reopened (7.3) and the changes in price,
  quantity and scope made after it, by bid version.

- B5 Labor hours: hours by trade, labor classification and wage decision
  (7.4d), with cost by classification and a crew-loading table by week
  where the bid's schedule gives dates; Unknown where it does not.

- B6 Long-lead and owner-furnished items: items marked long lead or
  owner-furnished, or with a quoted lead time, with the lead time, the
  need-by date from the schedule and the gap; dates the bid does not
  hold stay Unknown.

- B7 Award handoff pack: made from the accepted award-setup record
  (7.12): scope and exclusions, budget by cost code, quotes carried,
  risks, deliverables and the submittal and CDRL list, in one workbook
  and one PDF for operations.

- B8 Bid record pack: every record and file of the bid in one zip with a
  manifest listing each file, its version, SHA-256 hash and retention
  end date (11.6), for storage or an auditor. The pack follows the
  download rules in 4C: it is permission-checked and logged, and CUI
  files keep their marking banner.

*Scheduling and email. A Bid Manager can schedule any report they can
run, choosing the report, filters, format (Excel, PDF or both),
frequency (daily, weekly or monthly), time, time zone and recipients.
Recipients must be Users of this install who may see the report; outside
addresses are refused. Each recipient's copy is made with that
recipient's permissions, so it holds only the bids they may see. Email
uses the SMTP server set at install (4B); without it a schedule cannot
be turned on. The email attaches the file only when no bid in that copy
is marked FCI, CUI or Export-controlled; otherwise it carries the report
name, the run time and a link that needs sign-in. Every scheduled run
and email is logged, and a schedule whose owner loses the Bid Manager
designation is paused.*

*Records: report_schedule (owner, report, filters, format, frequency,
time, time zone, recipients, active, last run); report_run (report, user
or schedule, filters, time, file hash); sub_invitation (bid, package,
vendor, date, method, contact, outreach category, response, decline
reason, Quote ID); bid_result_competitor (bid, Document ID of the public
award document, competitor name, published price, rank);
company_credential (kind, holder, issuer, number, issue date, expiry or
re-check date, Document ID, owner); backlog_entry (amount, as-of date,
entered by).*

### 7.9c Supplier invitations and sent messages

Basis: Extension – user-decided (U), decided by the design owner on
2026-11-26 (not in source documents): BidSuite sends approved messages
and keeps every sent item with its bid. The attachment rule, the
reminder rules and the record fields are design choices (D); see 2.1.

From a package's Quotes page, an estimator on the bid team can send
invitations to bid and reminders to the suppliers on that package's
invitation list (sub_invitation, 7.9b). AI task EST-23 can draft each
message from the package's scope, inclusions, exclusions and due date
and the bid's contact details; the estimator can also write it.

- Sending: nothing leaves BidSuite until an estimator on the bid team
  reviews the exact message and presses Send. Messages go through the
  SMTP server set at install (4B), from the outbound address set on
  Administration → Email, with the estimator as reply-to. Without SMTP,
  Send is disabled and the text can be copied instead. Each message goes
  to one supplier; other suppliers are never copied, so no supplier sees
  another's name or address.

- Reminders: the estimator can schedule reminders for a package with
  their dates and text. Each reminder is approved when it is scheduled,
  is listed with its exact text on the Sent messages page until it goes,
  and is cancelled for any supplier whose invitation is marked responded
  or declined.

- Content rules: a message that contains another supplier's price, quote
  number or name from this bid is refused (5.6), and the competitor-name
  flag applies. Attachments come only from the bid's documents (T2). A
  file marked CUI or Export-controlled is never attached; a file marked
  FCI is attached only after the Contracts Lead allows FCI for that
  package. Otherwise the message lists the documents and says they are
  available by the transfer method recorded for the bid, which is
  Unknown until the Contracts Lead records it. On a bid marked CUI or
  Export-controlled, Send also needs a tick that the message text holds
  no CUI or export-controlled information.

- Sent items: every sent or scheduled message is kept with its bid in
  bid_message (bid, package, supplier, sub_invitation, kind Invitation,
  Reminder or Other, recipient address, subject, body, attachments with
  Document ID and SHA-256, drafted by EST-23 yes or no with its
  ai_call_log ID, approved and sent by, scheduled time, sent time,
  mail-server response and any bounce the server reports). The bid's
  Sent messages page lists them by package and supplier; a send updates
  the invitation's date, method and contact; and the messages go into
  the bid record pack (7.9b B8). A sent message is never edited or
  deleted, and sending again makes a new record. BidSuite does not read
  replies: the estimator records each response on the invitation.

Tests AT-E36 and AT-E37.

### 7.10 Form library (resolves the native-form question)

Basis: Partly sourced – SF 1442, SF 24, SF 30, SF 1449, SF 18 and AIA
forms are named in the sources; other forms are extensions (design
choice); see 2.1.

The program ships field maps for the federal forms contractors and
service providers are most likely to receive, exports data for licensed
commercial forms, and tracks data-deliverable forms as records. Editions
of the GSA standard and optional forms and of WH-347 below are as
printed in the official files downloaded on 2026-11-26 from the GSA
Forms Library and dol.gov; each file, its source URL and its SHA-256
hash are listed in the form library register
(5_Form_Library/00_Form_Library_Register.xlsx in the working source
documents package). Other editions below were not re-checked and stay
Not verified. None of these editions, thresholds or FAR/DFARS citations
appears in the source documents, so each is re-checked and recorded on
the bid date (Estimating prompt §4, Purchasing prompt §0). Each check is
recorded at bid time as a regulatory_check (4D.4 D); the program
re-checks the edition printed on each solicitation's form and flags a
mismatch as Not verified. The program fills fields only: signatures,
bond execution and certifications stay with the Authorized Official and
the surety.

| Form                                | Title                                                                                 | Edition verified                                                                                                                           | Used by                                                                                                                                    | Program support                                                                                                                                                                        |
|-------------------------------------|---------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| SF 1442                             | Solicitation, Offer and Award (Construction, Alteration, or Repair)                   | Rev. 12/2022 ([FAR 53.236-1](https://www.law.cornell.edu/cfr/text/48/53.236-1))                                                            | Contractors on federal construction above the simplified acquisition threshold                                                             | **Native fill** of the offeror section from the bid record: acceptance period, amendment acknowledgments, name and title of signer (20a), offer date (20c); signature (20b) left blank |
| OF 347                              | Order for Supplies or Services                                                        | REV. 2/2012                                                                                                                                | Federal construction at or below the simplified acquisition threshold ([FAR 36.701](https://www.acquisition.gov/node/31077/printable/pdf)) | Data export                                                                                                                                                                            |
| SF 24                               | Bid Bond                                                                              | REV. 10/2023 (FAR 53.228)                                                                                                                  | Contractor federal bids                                                                                                                    | **Native fill** of principal and bid data; penal sum checked against final offer (release check)                                                                                       |
| SF 25 / SF 25A / SF 25B             | Performance Bond / Payment Bond / Continuation Sheet                                  | REV. 10/2023 / REV. 10/2023 / REV. 10/2023                                                                                                 | Contractor after federal award (Miller Act)                                                                                                | Native fill of contract data; tracked in Purchasing control block                                                                                                                      |
| SF 28                               | Affidavit of Individual Surety                                                        | REV. 10/2023                                                                                                                               | Only if an individual surety is used                                                                                                       | Track                                                                                                                                                                                  |
| SF 30                               | Amendment of Solicitation / Modification of Contract                                  | Rev. 11/2016 ([FAR 53.213](https://www.acquisition.gov/far/53.213))                                                                        | Every federal bid with amendments; post-award modifications                                                                                | **Native import**: each SF 30 creates an addendum record that reopens affected steps (A3) and an acknowledgment row on the bid form                                                    |
| SF 33                               | Solicitation, Offer and Award                                                         | REV. 12/2022                                                                                                                               | Non-construction sealed bids and negotiated buys                                                                                           | Native fill (phase 2)                                                                                                                                                                  |
| SF 1449                             | Solicitation/Contract/Order for Commercial Products and Commercial Services           | Rev. Nov 2021 ([FAR 53.212](https://www.acquisition.gov/index%2Ephp/node/32529/printable/pdf))                                             | Cleaning, testing and fabrication services bought by federal agencies                                                                      | **Native fill** of schedule of supplies/services (block 20 continuation) from the service quote                                                                                        |
| SF 18                               | Request for Quotations                                                                | Rev. 6/95 ([FAR 53.213](https://www.acquisition.gov/far/53.213))                                                                           | Small federal service buys                                                                                                                 | **Native fill**                                                                                                                                                                        |
| SF 1413                             | Statement and Acknowledgment                                                          | REV. 10/2023 (FAR 53.300 list)                                                                                                             | Federal construction subcontracts (labor-standards forms, FAR 53.222)                                                                      | Track; exact use Not verified                                                                                                                                                          |
| WH-347                              | Davis-Bacon and Related Acts Weekly Certified Payroll                                 | Rev. January 2025; OMB 1235-0008, expires 01/31/2028 (DOL)                                                                                 | Contractor site work on federal or federally assisted construction                                                                         | Not a bid form: estimate uses the same wage classifications so the labor rates priced match what will be paid and reported; payroll export is a phase-2 option                         |
| DD 1423                             | Contract Data Requirements List (CDRL)                                                | FEB 2024 ([DoD forms](https://www.esd.whs.mil/Portals/54/Documents/DD/forms/dd/dd1423.pdf))                                                | Defense contracts and subcontracts with data deliverables                                                                                  | Each CDRL item becomes a Submittals record and is priced as a deliverable                                                                                                              |
| WAWF Receiving Report / DD 250      | Material Inspection and Receiving Report                                              | [DFARS Appendix F](https://www.law.cornell.edu/cfr/text/48/appendix-F_to_chapter_2)                                                        | Direct DoD contracts; WAWF RR is the electronic equivalent of DD 250                                                                       | Track acceptance evidence only                                                                                                                                                         |
| AS9102 Forms 1–3                    | First Article Inspection Report                                                       | Rev C referenced by primes ([GDLS guide](https://www.gdls.com/wp-content/uploads/2025/12/AS9102C-Numbered-Explanation-Dec-2025-FINAL.pdf)) | Fabricated assemblies for aerospace primes                                                                                                 | Track requirement and price the FAI effort; the form itself is filled in the company's quality system                                                                                  |
| AIA A310 / A312                     | Bid Bond / Performance and Payment Bond                                               | 2010 editions ([AIA](https://learn.aiacontracts.com/contract-doc-pages/27516-contract-administration-and-project-management-forms/))       | Contractor commercial and private bids                                                                                                     | Data export only (licensed documents)                                                                                                                                                  |
| AIA G702 / G703 (and G702S / G703S) | Application and Certificate for Payment / Continuation Sheet (subcontractor editions) | 1992 (2017 for S editions)                                                                                                                 | Contractor commercial pay applications after award                                                                                         | Schedule of values exported from the bid-form reconciliation (T10)                                                                                                                     |

AIA documents are licensed products, so the program never reproduces
their layout; it exports values for entry into the company's licensed
copies. Customer-specific RFQ and PO forms from aerospace primes are
handled generically: fillable PDFs are mapped field by field once by the
estimator; non-fillable forms are completed by hand from the T10 sheet
and checked against it before release.

*The edition column cites the codified FAR. Where a bid's
regulation_baseline is an agency class deviation (for example DoD's
Revolutionary FAR Overhaul deviation for Part 28, Bonds and Insurance,
effective 1 February 2026), each form record also stores the citation
that baseline uses for the form, and the edition check is made against
that baseline. Nothing in this table is treated as verified for a bid.*

*Form library package. The 5_Form_Library folder of the working source
documents package holds the forms BidSuite uses for Commercial, State
and local, Federal and Defense bids in the service provider's
industries, with one register row per item: official forms downloaded
where the issuer allowed it (GSA standard and optional forms, DOL
labor-standards forms, IRS W-9, state bond, bid and contract forms from
Alabama, Georgia, Kansas, Minnesota, Nebraska, North Dakota and
Oklahoma, the states near Florida, Colorado and South Dakota whose
issuers allowed it, and National Board VR documents); link-only entries
that give the official source and the reason no file was retrieved (DoD
forms, refused or missing state files, statutory lien-waiver and bond
forms, and state prevailing-wage thresholds); licence-required entries
that are never reproduced (AIA, ConsensusDocs, EJCDC, ACORD 25, SAE
AS9102, ASME, the NBIC and cleaning and test standards); and original
SAMPLE templates LT01 to LT20 that hold blanks only. At install the
downloaded forms and the templates are loaded into the Master Library
(4C) with the register's edition, source and hash, and every edition
stays subject to the bid-date check above. The generic lien waiver
templates LT19 and LT20 are not offered for a project in a state that
the register lists with a statutory waiver form.*

Form fill review (decided by the design owner on 2026-11-26; see 2.1).
Before a filled form is downloaded or placed in the package, the program
lists every fillable field it left blank, other than the signature,
certification and bond-execution fields that are always left blank, with
the bid field that would fill it. Each blank field is a warning on the
Package page until it is filled or marked Not applicable with a reason.
Test AT-F3.

### 7.11 service-quote path

Basis: Partly sourced – Products 1, 2 and 3 (T5-S); cost-element
structure and cleaning trials are extensions (design choice; the source
company's website); see 2.1.

The service provider's cleaning, testing and fabrication work is priced
as job-shop and field-service quotes, not as construction bids, so the
program adds a shorter path that reuses the rules engine, compliance
matrix (T1), quote leveling (T7, for outside services) and approvals.
The cost elements below are a proposed structure for service-provider
estimators to confirm; no rates or durations are assumed.

1.  **Intake:** customer RFQ, PO terms, SF 18 or SF 1449 if federal; the
    buyer and funding_source, from which the quote's bid type is derived
    and confirmed as for a bid (4D.4 A); parts list or drawings;
    required specifications (entered by the user, Unknown until given).

2.  **Requirements and flowdowns:** AI task SVC-01 extracts quality
    clauses, cleanliness and test requirements, packaging, certification
    and FAI requirements into T1 rows with page citations.

**SVC-01 has its own prompt template (10.2a) and is built in block B33,
which depends on B28 (prompt templates and Review panel). Done when
AT-S1 passes and SVC-01 fixture results match; requested by the design
owner on 2026-11-25 (origin U).**

3.  **Process plan:** each line picks steps from a service catalog
    seeded, when the example pack is loaded, with the example service
    provider's published services (critical, oxygen and ultrasonic
    cleaning, passivation, field cleaning, AM part cleaning,
    hydrostatic, pneumatic, cryogenic/coldshock and bubble point
    testing, relief valve recertification, blast and paint, welding,
    fabrication and assembly, skids).

4.  **Cost build-up per line:** labor hours per step × rate; clean-room
    or test-stand time; consumables and solvents; sampling and analysis
    (in-house or outside lab via T7); packaging; documentation
    (certificate of conformance, test reports, FAI); for field work,
    mobilization, crew days and mobile clean-room equipment. Pricing
    uses the Lump Sum strategy for fixed price per lot, the Unit Price
    strategy for per-part pricing (quantity = customer RFQ or PO
    quantity, extended at the per-part rate), or the T&M strategy for
    field service (7.5; A2 Product 2 §B).

5.  **Cleaning trials:** the example service provider states it cleans a
    few parts at no cost to develop a process for quantity work; the
    program records a trial, its results and the process it proves, and
    links them to the quote.

6.  **Review and release:** estimator and Pricing Approver approvals;
    quote letter or customer form generated; status follows 5.3.

*Service quotes pass a short release checklist (T12-S) before the quote
letter or customer form is generated: every T1 requirement mapped to a
quote line or a stated exception; quality deliverables (certificates,
test reports, FAI, CDRL) priced; export-control screen recorded
(export-controlled drawings or data flagged and handled under 5.5);
customer flowdowns reviewed; second review by someone other than the
preparer when the quote exceeds the company threshold (4D.3); on a quote
of bid type Defense, the CMMC level the customer's flowdown requires and
the recorded status (as T12 check 9). Tests AT-SQ1 and AT-E30.*

Service-quote lines get Item IDs with the prefix SVC- so they flow into
Purchasing (consumables, outside lab services) and into job history.

### 7.12 Award and contract setup

Basis: Extension – user-accepted (U), decided 2026-11-24, from the
Contracting and Bid-Flow Design Review, finding F-01 (not in source
documents); see 2.1.

*The step between AWARDED and Purchasing, shown on the Bid Map as step
11, Award setup.*

When a bid version moves to AWARDED, the bid gets an award-setup record.
Purchasing's Initial Build (9.1) cannot start until it is accepted (gate
G-14). The Bid Manager accepts it, with the Contracts Lead for contract
terms.

- **Award document:** the award, contract, order or notice is uploaded
  to T2 and linked. The awarded version is the one the award names.

- **Bid-to-award comparison:** price, quantities by bid line, scope,
  options exercised, period of performance, key terms and any changes
  made at award, compared with the submission snapshot (7.4e). Each
  difference gets an owner and needs Bid Manager approval, and Pricing
  Approver approval when the price differs. AI task EST-16 proposes the
  comparison with citations; a person accepts it.

- **Post-award bonds and insurance:** performance and payment bonds (SF
  25 and SF 25A on federal work; AIA A312 data or the owner's form on
  commercial work; on state and local work, the forms, amounts and due
  dates the contract and the state's bond law require, each a
  regulatory_check, Not verified until checked) and the insurance
  certificates and endorsements the contract requires. Each has a due
  date cited from the contract (Not verified until cited) and an
  evidence file.

- **Notice to proceed and key dates:** notice to proceed, contract start
  and completion dates, and any liquidated-damages rate the contract
  states.

- **Schedule of values:** generated from T10 for pay applications (AIA
  G702/G703 data or the owner's form).

- **Contract record:** contract number and contract type recorded on the
  project record. An SF 30 issued at award is imported as a
  modification.

Tests: AT-A1, AT-E11.

### 7.12a Prime contract closeout

Basis: Extension – user-accepted (U), decided 2026-11-26, from the
Contracting Design Review of v9, finding DR-20 (not in source
documents); see 2.1.

*The closeout of the prime contract starts the records-retention clock
(11.6).*

When the last deliverable is accepted, the Contracts Lead opens a
closeout checklist seeded from the contract's T1 rows that concern
completion. Typical rows, each kept only when the contract calls for it:
final deliverables accepted; final invoice or voucher submitted; release
of claims; property, patent and other final reports; final indirect
rates on cost-type work; every PO and subcontract package closed (9.9).
Each row passes, or is marked Not applicable with a reason. The
Contracts Lead records the final payment date with evidence, which
starts the retention clock (11.6), and approves the closeout. Test
AT-A3.

### 7.13 Contract changes after award

Basis: Extension – user-accepted (U), decided 2026-11-26, from the
Contracting Design Review of v9, finding DR-04 (not in source
documents); see 2.1.

*Changes to the prime contract are recorded and linked to the PO and
subcontract changes they cause.*

Each change to an awarded contract gets a contract_change record:

- **Source:** a modification (SF 30 or the owner's form), a change order
  or directive, a notice of a differing site condition, a change the
  company identifies, or a prime's change to the company's subcontract.

- **Clause and notice deadline:** the clause the change falls under (a
  T1 row) and the notice deadline the clause states, as a
  regulatory_check; Unknown when the clause states none. Deadlines
  notify their owner at the 11.6 intervals.

- **Status:** Identified, Notice sent, Pricing, Proposal or request for
  equitable adjustment submitted, Negotiating, Executed, Disputed or
  claim, Withdrawn, or Closed. Disputed or claim puts the contract on
  legal hold (11.6).

- **Pricing:** a new bid version of kind Change, priced through the 7.5
  strategies or a cost proposal (7.5b), with steps 6 and 7 approvals
  before anything is submitted.

- **Effects:** affected T1 rows, Item IDs, packages and schedule,
  proposed by AI task EST-17 and accepted by the Contracts Lead.

A PO or subcontract revision (9.9) names the contract_change it comes
from, or states that it is company-initiated. A revision caused by a
change cannot reach READY FOR AUTHORIZED RELEASE until the change is
Executed or the Authorized Official approves the release at risk with an
amount cap (9.1). When a change alters a clause, the Flowdowns sheet is
re-reviewed for every affected package. Tests AT-CC1, AT-CC2.

### 7.14 Negotiated proposals, past performance and teaming

Basis: Extension – user-accepted (U), decided 2026-11-26, from the
Contracting Design Review of v9, finding DR-13, DR-15 (not in source
documents); see 2.1.

*The records negotiated proposals rely on, and the agreements made with
partners before a bid.*

- **Past performance:** a company record per contract (customer,
  contract number, value, period, scope, point of contact and the date
  the contact agreed to be named, any rating the customer issued with
  its evidence, and relevance tags). A bid links the records it cites;
  T11 can list them as a reference volume. Ratings are entered from
  evidence, never estimated.

- **Review stages:** an optional company setting lists named proposal
  reviews (none by default). Each stage, when set, sits before step 7 or
  step 8 and is an approval record by someone other than the preparer;
  its findings go to T8 or T9.

- **Discussion log:** on a NegotiatedRevision version, each evaluation
  notice, clarification request or discussion item is logged with
  received date, due date (notified at the 11.6 intervals), response and
  the T1, T5 or T10 rows it touches. A final proposal revision is a new
  bid version (7.4e).

- **Teaming and confidentiality agreements:** a teaming_agreement record
  per partner (prime, subcontractor or supplier) with type (teaming
  agreement, NDA, proprietary-information agreement or exclusivity
  letter), exclusivity and its scope, workshare, effective and expiry
  dates, signatory and evidence file. It links to bid_prime, the JV
  records and Vendors. Workshare feeds the limitations-on-subcontracting
  share (7.4f). An agreement that has expired while its bid is open is
  flagged on the bid.

Tests AT-NP1, AT-NP2, AT-TM1.

## 8. Takeoff module

The Takeoff module turns a PDF drawing set into the seven-sheet
quote-ready workbook the Takeoff prompt defines, with the estimator
measuring on screen and the AI proposing counts, extractions and checks
that the estimator accepts or corrects.

*This section specifies the takeoff functions of the standalone BidSuite
Takeoff V1 app (version 1.0.0, built and tested 2026-11-25 to
2026-11-26). Decided by the design owner on 2026-11-26 (origin U). Every
rule of Sections 5 and 6 still applies: Unknown never becomes zero, Item
IDs are permanent, AI output enters as Not verified and every write is
logged. The standalone app's own sign-in, compliance self-check and AI
settings are not carried over; the suite's sign-in (11.1), data-handling
gate (5.5) and AI connectors (10.0) do that work. Each function below
names the acceptance test that proves it (11.3).*

### 8.0 Takeoff functions at a glance

| Function                                 | In BidSuite (section)                                                                                                                                                            |
|------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Intake defaults                          | Company defaults per question; **Use defaults for the rest** writes them to Assumptions; intake completes only when each question is answered or defaulted (8.1, 8.3b)           |
| Waste factors                            | A waste-factor table on the intake page by package and unit; the most specific row fills a blank waste; **Fill blank waste** never overwrites a typed value (8.3b)               |
| Units                                    | Imperial or Metric per bid: m, m², m³, kg, tonne; written dimensions in m or mm (8.2)                                                                                            |
| Sheet register                           | Also: not-to-scale notes found as whole words, abbreviation lists skipped, file-name labels for sheets with no number (8.1)                                                      |
| Legends                                  | A legend on its own sheet drives counts on every plan sheet of the bid (8.1)                                                                                                     |
| Schedules                                | Schedules that were never read fail QA; a difference blocks the label until an RFI names the tag (8.3)                                                                           |
| Takeoff aids                             | Area deductions, typical copies, colour by symbol, text-layer tag count, sheet revisions, double-count check, sheet progress, keyboard aids (8.3a)                               |
| Manual entry                             | A line form and a grid for typed lines, with a dimension calculator; each line cites a drawing sheet or another document; Scaled only on a sheet whose scale check passed (8.7a) |
| Specification sections and sheet changes | TKO-05 proposes the bid's specification register; on a sheet revision the program compares text layers and TKO-06 describes drawn changes (8.3c)                                 |
| QA                                       | Fourteen checks (8.4)                                                                                                                                                            |
| AI result checks                         | Citations checked against the page text; TKO-02 repeats flagged; TKO-03 mark positions checked against the printed tags; TKO-03 counts new work only (8.4b)                      |
| AI evaluation kit                        | Ten synthetic drawings with answer keys grade any AI connector before use (10.7)                                                                                                 |
| Ask AI                                   | A chat for questions about takeoff, estimating or the program, with an optional bid summary (10.6)                                                                               |
| AI services                              | Ten connector types (10.0)                                                                                                                                                       |

### 8.1 Workflow

1.  **Intake** (Takeoff §1): one form with the nine intake questions
    (scope, bidding role, project basics, units and standard, waste and
    rounding, specifications, alternates, allowances and owner-furnished
    items, detail level, output preferences). Answers already in the bid
    record are carried over. A question with a company default (8.3b)
    can be filled with **Use defaults for the rest**, which writes each
    default to Assumptions; a question with no default stays blank and
    blocks completion. The same page holds the units (Imperial or
    Metric), scope included and excluded, cost-code system, the
    scale-check tolerance, the waste-factor table (8.3b) and the quote
    packages, each with its Item ID prefix, scope description,
    inclusions and exclusions. Test AT-T11.

2.  **Data gate** (5.5): uploads and AI wait for the bid's data-approval
    record. Each drawing upload also needs its own tick: "the markings
    on this file match the bid's information category, and it is not
    classified" (4C).

3.  **Register the set** (§2): for each PDF page the analyzer records
    sheet number, title, discipline, revision, date, scales found in the
    text, and vector or raster (text layer and vector paths), and
    renders the page image for the viewer. "NTS" and "not to scale"
    count only as whole words, and lines that define abbreviations (for
    example "NTS = NOT TO SCALE" on a cover sheet) are skipped. A sheet
    whose number is not yet known is labelled with its file name and
    page (underscores shown as spaces, long names cut at a word with
    "…"). AI task TKO-01 reads title blocks to propose register rows.
    Test AT-T14.

4.  **Scale verification** (§2): the user picks the two ends of a
    written dimension and enters the stated scale and the written value
    (feet and inches, or m or mm on a metric bid). The program records
    pass or fail against the bid's tolerance. A failed or not-to-scale
    sheet locks the Length, Area and Volume tools; only written
    dimensions are allowed there. Test AT-T2.

5.  **Read notes, legends, schedules** (§2): AI task TKO-02 (template
    1.1) extracts legends, symbol keys, schedules and keynotes into the
    legends table. Scope-changing notes come back as proposed
    Assumptions or RFIs. A legend kept on its own sheet (for example
    M-001) serves every current sheet of the bid: the symbol list on a
    plan sheet offers that sheet's legend rows first, then legend,
    symbol-key and schedule rows from the other sheets, marked "(legend
    on M-001)", one option per tag, a legend row preferred to a schedule
    row. Test AT-T16.

6.  **Measure** (§3): Count, Length, Area (with deductions) and Volume
    (area × depth; ÷ 27 for CY, or m³ on a metric bid). Geometry is
    stored in PDF points so every line can be highlighted again on its
    sheet. The takeoff aids in 8.3a apply. AI task TKO-03 (template 1.1)
    proposes counts for one legend symbol with a box per item; the count
    is the number of boxes, recomputed by the program. The package list
    on the viewer and on AI review starts blank ("- Choose a package -")
    unless the bid has one package, so no line lands in a package by
    default. Test AT-T17.

7.  **Easy-to-miss checklist** (8.4a) and **AI checks** (8.4b), then
    **QA** (§4, 8.4), **export** (§5, 8.5) and the label (§6).

*Every takeoff AI call (TKO-01 to TKO-04) uses its own takeoff prompt
template (10.2a). Each call sends the drawing PDF page together with the
bid's data for that sheet: sheet register entry, scale and scale-check
result, governing specification sections, and the addenda and revisions
that affect it. 10.2a gives the worked example.*

### 8.2 Takeoff Detail line

Each line stores the §3 fields: Item ID; package and cost code;
description (material, size, type, spec reference); sheet and detail;
location (floor, area, grid); method (Counted, WrittenDimension, Scaled,
Schedule, Calculated); raw quantity and unit; formula/dimensions; waste
factor; quantity with waste; purchase unit and rounded purchase
quantity; confidence (High/Medium/Low, forced to at most Medium on
raster sheets, a design choice stricter than Takeoff prompt §2, which
says only that raster quantities are lower confidence; Appendix B Q18);
notes. Measurement geometry is stored so every measured quantity can be
re-highlighted on its sheet; a manual line (8.7a) shows its source
reference instead. A quantity that cannot be measured is stored Unknown
with a linked RFI, never zero.

*Takeoff Detail lines also carry the Product 3 T4 columns Parent Item
ID, Revision, System, Size, Material/Spec Ref, Schedule/Class/Rating,
Units per Purchase Unit and Linked RFI ID. Sheet and Detail are
separate. Rounded Purchase Quantity = ROUNDUP(Quantity with Waste ÷
Units per Purchase Unit). The unit list includes LB and TON (7.4b).*

*Metric bids use the units M, M2, M3, KG and TONNE in addition to the
7.4b list; lengths, areas and volumes are measured in m, m² and m³ (test
AT-T13). A blank Waste % is filled from the waste-factor table (8.3b); a
typed value is never overwritten. An area line stores its gross outline
and each deduction, and its quantity is the net (8.3a). Lines flagged
for re-measure after a sheet revision keep their Item IDs and carry the
flag until a person clears it.*

### 8.3 Rules coded into the module

- Precedence: written over scaled, large-scale detail over small-scale
  plan, specification over drawing note unless documents say otherwise;
  conflicts create RFIs, never silent choices.

- **Schedule vs plan count cross-check** per tag: a sheet whose text has
  a schedule title (for example "EQUIPMENT SCHEDULE") but no schedule
  rows read fails the check, so an unread schedule cannot reach READY
  FOR QUOTING. A difference between the schedule quantity and the plan
  count fails until an open or answered RFI names the tag; then it is a
  warning. A schedule row the estimator marks Out of scope or No
  quantity on the Legends page, with a reason (for example existing
  equipment to remain), is left out and listed as "not counted". Test
  AT-T15.

- Overlap deduction rules (wall intersections, slab/footing edges,
  ceiling/wall finishes, opening deduction threshold) are set once in
  Assumptions and applied by the calculator.

- Revisions: marking a new page as the revision of an old sheet moves
  the old sheet's lines to the new sheet with their Item IDs, adds an
  item_revision with the new revision tag and a re-measure flag to each,
  and resets the affected packages' easy-to-miss answers to Re-review
  (AT-T8). Flagged lines block the label until checked; the old sheet
  leaves the register. Item IDs never change.

### 8.3a Takeoff aids

Basis: Extension – built in the standalone app at the user's direction
(standalone builds 2 to 7, last one completed 2026-11-26); see 2.1.
Where an aid touches a rule in Section 5 or 8, the rule still applies.

| Aid                            | What it does                                                                                                                                                                                                                                                                                                                                            | Where                      |
|--------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------|
| Keyboard and drawing aids      | Enter finishes, Esc clears, Backspace undoes a point, Shift draws straight lines, Ctrl + wheel zooms. A readout shows the last segment and the running total. Package, system, size and other fields are remembered between measurements                                                                                                                | Viewer                     |
| Area deductions                | Draw an area, choose **Add deduction** and trace each opening. The line stores the gross outline and the openings; its quantity is the net. Test AT-T18                                                                                                                                                                                                 | Viewer                     |
| Colour by symbol; show or hide | Count marks are coloured by legend tag. **Show taken off** hides finished work so what is left stands out                                                                                                                                                                                                                                               | Viewer                     |
| Text-layer tag count           | On vector sheets, finds every exact whole-word match of a tag (V1, not V10) in the PDF text, each listed with the text around it so legend and note mentions can be unticked. Not AI; reviewed like an AI proposal. Test AT-T22                                                                                                                         | Viewer, AI review          |
| Assemblies (8.6)               | Expand a measured line into linked component lines: quantity = parent × factor. Components follow the parent; an Unknown parent makes them Unknown. Components counted from the drawing, or without a factor, become reminders on the parent line and a QA warning                                                                                      | Assemblies page, line page |
| Typical copies                 | Copy a line to other locations (for example Levels 3 to 6). Each copy gets its own Item ID and is marked as typical of the original. Test AT-T18                                                                                                                                                                                                        | Line page                  |
| Sheet revisions                | Mark a new page as the revision of an old sheet (8.3 Revisions)                                                                                                                                                                                                                                                                                         | Sheet register             |
| Double-count check             | Warns when two count marks sit on the same spot, when marks with the same tag are within 1/4 inch on paper (a symbol and its tag), when the same shape is measured twice, or when two lines are identical, in the same package or in different packages. Test AT-T19                                                                                    | QA                         |
| Sheet progress                 | Each sheet is Not started, In progress, Complete or Not used (with a reason); the register shows totals                                                                                                                                                                                                                                                 | Viewer, register           |
| Workbook guards                | In the downloaded workbook, Raw Quantity accepts only a number above 0 or Unknown, and Waste % only 0 to 100%. Red cells flag duplicate Item IDs, Unknown without an RFI, and Scaled lines on sheets without a passing scale check; Unknown rows are yellow; lines flagged for re-measure are orange with a note. The upload re-checks everything (8.7) | Excel workbook             |

### 8.3b Intake defaults and waste factors

- **Company intake defaults** (Administrator → Company settings →
  Takeoff intake defaults): one optional company answer per intake
  question, for example "All divisions shown" for Scope. A blank default
  makes the question mandatory on every bid. Defaults written to a bid
  become Assumptions with source "company default" (4D.2).

- **Waste factors** (bid intake page): rows of package (or all), unit
  (or all) and waste %. Each row is an Assumptions-sheet waste factor. A
  new line with a blank waste takes the most specific row: package and
  unit, then package, then unit, then all. **Fill blank waste** applies
  the table to existing lines and never overwrites a typed waste. Test
  AT-T12.

- The company setting for the scale-check tolerance is Unknown until the
  company sets one; the tolerance is entered per bid on the intake page.

### 8.3c Specification sections and revised-sheet change lists

Basis: Extension – user-decided (U), decided by the design owner on
2026-11-26 (not in source documents); the 1/2-inch distance and the
record fields are design choices (D); see 2.1.

Specification sections. The estimator uploads the project specifications
as a bid document (T2). AI task TKO-05 reads them and proposes one row
per section: section number, title, the products and materials it names,
and its testing, inspection and submittal requirements, each with its
page. Accepted rows form the bid's specification register (spec_section:
bid, section number, title, Document ID, pages, products, requirements,
accepted by). A takeoff line's Material/Spec Ref can then be picked from
the register, and TKO-05 can propose the section for lines whose
reference is blank, citing the section text. The Estimator accepts each
row. Accepted sections fill the specification slot of TKO-03 and TKO-04
(10.2a); until then that slot stays Unknown. Test AT-T28.

Sheet change list. When a sheet revision is recorded (8.3), the program
first compares the old and new sheets' text layers word by word, without
AI, and lists text added, removed and changed, with its position and the
Item IDs whose geometry lies within 1/2 inch on paper of a change. AI
task TKO-06 then compares the two page images and describes clouded or
redrawn changes the text comparison cannot see, each with its location
on the new sheet and the Item IDs it may affect. On a raster sheet only
TKO-06 runs, and its list is marked image only. The Estimator accepts,
edits or dismisses each row, and accepted rows are kept with the
revision record. Lines on a revised sheet stay flagged for re-measure as
8.3 requires, whatever the list says. Test AT-T29.

### 8.4 QA runner

| Check                                                                          | Result rules                                                                                                                                                                              |
|--------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Every sheet used or unused-with-reason                                         | Fail while any sheet is neither used nor marked Not used with a reason                                                                                                                    |
| Every legend symbol / schedule entry / note / keynote taken off or disposed of | Fail while any legends-table row has no disposition (8.4a.3 rule 4)                                                                                                                       |
| Scale verified on every measured sheet                                         | Fail for a Scaled line on a sheet without a passing scale check                                                                                                                           |
| Schedule vs plan count cross-check                                             | 8.3: Fail for an unread schedule or an unexplained difference; Warning when an RFI names the tag; rows marked Out of scope or No quantity listed as not counted                           |
| Totals re-foot                                                                 | Package sum = sum of lines (exact)                                                                                                                                                        |
| Reasonableness                                                                 | Floor finish area vs floor plan area; wall area vs length × height; concrete volume vs footprint × thickness; variance over 5% requires an explanation. Warning when no check is recorded |
| Every in-scope item has a quantity or an open RFI                              | Fail for an Unknown quantity without an open RFI (Takeoff §6)                                                                                                                             |
| Assumptions sheet complete                                                     | Fail while an intake question is unanswered and has no default (Takeoff §6)                                                                                                               |
| Lines re-measured after sheet revisions                                        | Fail while any line carries a re-measure flag                                                                                                                                             |
| Easy-to-miss checklist complete for every in-scope package                     | 8.4a                                                                                                                                                                                      |
| Assembly components still to take off                                          | Warning while an assembly reminder is open (8.3a)                                                                                                                                         |
| Double-count check                                                             | Warning (8.3a)                                                                                                                                                                            |
| Low-confidence list                                                            | Information: Low lines for the estimator to spot-check                                                                                                                                    |
| Sheet progress                                                                 | Information: sheets by status (8.3a)                                                                                                                                                      |

The label is READY FOR QUOTING only when no check fails; warnings and
information rows are listed on the QA Checks sheet and do not block.

### 8.4a Takeoff "easy to miss" checklist

*The Takeoff prompt §3 "easy to miss" categories and the Estimating
prompt §3.4 scope categories form a gated QA check.*

#### 8.4a.1 What the sources require

| **Source**             | **Text**                                                                                                                                                                                                | **Use**                                                                       |
|------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------|
| Takeoff prompt §3      | "Include work shown but easy to miss: blocking, sleeves, penetrations, terminations, trim, accessories, temporary works the drawings require, testing, and items called out only in notes or keynotes." | The eight checklist categories (the core list)                                |
| Takeoff prompt §2      | "Read the general notes, legends, symbol keys, schedules … and keynotes before measuring. Note anything that changes scope."                                                                            | The notes and keynotes disposition check                                      |
| Takeoff prompt §4, §6  | QA checks are recorded on the QA sheet. READY FOR QUOTING needs "All QA checks have passed or have a documented explanation."                                                                           | The checklist is a QA check and gates the label                               |
| Estimating prompt §3.4 | "Include temporary works, mobilization, phasing, access restrictions, shutdowns, testing, commissioning, and closeout."                                                                                 | Six scope categories added at step 4 (the scope map, not the drawing takeoff) |

No source gives a trade-specific list beyond these. Trade prompts, for
example for Mechanical piping (hangers, supports, insulation, test
connections), are design extensions under R-15 origin D. They are kept
as editable hints, not requirements.

#### 8.4a.2 Checklist content (seeded; Administrators may add items but not remove the core ones)

| **Code** | **Category**                                          | **Applies at**       | **Source**                  | **Hint (editable, extension)**                                   |
|----------|-------------------------------------------------------|----------------------|-----------------------------|------------------------------------------------------------------|
| EM-01    | Blocking                                              | Takeoff, per package | Takeoff §3                  | Wall-hung fixtures, equipment, casework                          |
| EM-02    | Sleeves                                               | Takeoff              | Takeoff §3                  | Wall and floor penetrations for pipe and duct                    |
| EM-03    | Penetrations (including firestopping where specified) | Takeoff              | Takeoff §3                  | Rated assemblies per the spec                                    |
| EM-04    | Terminations                                          | Takeoff              | Takeoff §3                  | End caps, connections to equipment                               |
| EM-05    | Trim                                                  | Takeoff              | Takeoff §3                  | —                                                                |
| EM-06    | Accessories                                           | Takeoff              | Takeoff §3                  | Hangers, supports, fasteners (8.6 assemblies may generate these) |
| EM-07    | Temporary works the drawings require                  | Takeoff              | Takeoff §3; Estimating §3.4 | Shoring, temporary services, bypasses                            |
| EM-08    | Testing                                               | Takeoff              | Takeoff §3; Estimating §3.4 | Pressure tests (8.6 test-per-system template)                    |
| EM-09    | Items called out only in notes or keynotes            | Takeoff              | Takeoff §2, §3              | Every extracted note and keynote has a disposition (A.3 rule 3)  |
| EM-10    | Mobilization                                          | Step 4 scope map     | Estimating §3.4             | —                                                                |
| EM-11    | Phasing                                               | Step 4               | Estimating §3.4             | —                                                                |
| EM-12    | Access restrictions                                   | Step 4               | Estimating §3.4             | Feeds activity access windows (R-11)                             |
| EM-13    | Shutdowns                                             | Step 4               | Estimating §3.4             | —                                                                |
| EM-14    | Commissioning                                         | Step 4               | Estimating §3.4             | —                                                                |
| EM-15    | Closeout                                              | Step 4               | Estimating §3.4             | —                                                                |

#### 8.4a.3 Workflow

1.  **When it is shown:**

    - EM-01 to EM-09 appear on the Takeoff QA page for each quote
      package, once the package has at least one line. They are rerun
      after every revision import (8.3), and a revised sheet resets the
      affected package's answers to "Re-review".

    - EM-10 to EM-15 appear on the step 4 scope-map tab.

2.  **Who completes it.** The Estimator who owns the package. The AI
    never sets an answer.

3.  **Answer per package and category, one of:**

*An "Out of scope" answer must link to an exclusion, and "Taken off"
items must have a performer (7.4f, G-12).*

- **Taken off**: link one or more Item IDs; at least one is required.

- **Not shown in documents**: list the sheets reviewed; at least one is
  required.

- **Out of scope**: give a reason, citing the scope exclusion or the
  intake answer.

- **RFI raised**: link a T8 RFI.

- **Not applicable**: give a reason.

A blank answer is Unknown.

4.  **Notes and keynotes rule (EM-09).** Every note or keynote that
    TKO-02 extracted into the legends table must have a disposition:
    taken off (Item IDs), scope-changing (Assumption or RFI), or no
    quantity (reason). The QA check "Every legend symbol / schedule
    entry taken off or out of scope" (8.4) covers notes and keynotes.

5.  **AI assistance.** Task TKO-04 Easy-to-miss scan reads the package's
    sheets and the TKO-02 notes and proposes candidates per category,
    with page citations. The proposals land as Not verified in the
    review panel (10.4). The estimator accepts a proposal as a new
    takeoff line, an RFI, or a dismissal with a reason.

6.  **Gate.** A QA row, "Easy-to-miss checklist complete for every
    in-scope package", fails while any answer is Unknown, or is
    "Re-review" after a revision. A failure keeps the workbook at
    **DRAFT, NOT READY FOR QUOTING**, with the blocker listed (Takeoff
    §6). EM-10 to EM-15 gate acceptance of step 4 (Product 2 step 4
    test: "Every bid item has scope lines"), not the takeoff label.

7.  **Export and hand takeoff (8.5, 8.7).** The answers are written to
    the QA Checks sheet, one row per package × category, with Code,
    Category, Package, Answer, Item IDs / RFI ID / Reason, Checked By
    and Date. The workbook stays at exactly the seven sheets Takeoff §5
    defines. Hand-filled answers are validated on upload like other
    rows. An "Out of scope", "Not shown" or "Not applicable" answer with
    no reason is an error.

#### 8.4a.4 Data model

CREATE TABLE easy_to_miss_category (code TEXT PRIMARY KEY, label TEXT
NOT NULL,  
applies_at TEXT NOT NULL CHECK (applies_at IN
('TakeoffPackage','ScopeMap')),  
source_cite TEXT NOT NULL, hint TEXT, is_core boolean NOT NULL DEFAULT
true); -- core rows cannot be deleted  
CREATE TABLE easy_to_miss_answer (bid_id uuid REFERENCES bid, package
TEXT, code TEXT REFERENCES easy_to_miss_category,  
answer TEXT CHECK (answer IN
('TakenOff','NotShown','OutOfScope','RFIRaised','NotApplicable','ReReview')),  
reason TEXT, sheets_reviewed TEXT, rfi_id TEXT, checked_by TEXT,
checked_at timestamptz,  
ai_proposal_id TEXT, -- when accepted from TKO-04  
CHECK (answer NOT IN ('OutOfScope','NotApplicable') OR reason IS NOT
NULL),  
CHECK (answer \<\> 'NotShown' OR sheets_reviewed IS NOT NULL),  
CHECK (answer \<\> 'RFIRaised' OR rfi_id IS NOT NULL),  
PRIMARY KEY (bid_id, package, code),  
FOREIGN KEY (bid_id, rfi_id) REFERENCES rfi(bid_id, rfi_id));  
CREATE TABLE easy_to_miss_item (bid_id uuid, package TEXT, code TEXT,
item_id TEXT,  
PRIMARY KEY (bid_id, package, code, item_id),  
FOREIGN KEY (bid_id, package, code) REFERENCES
easy_to_miss_answer(bid_id, package, code),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id));  
-- 'TakenOff' requires ≥1 easy_to_miss_item row (checked in the QA
runner)  
ALTER TABLE takeoff_legend_entry ADD COLUMN disposition TEXT  
CHECK (disposition IN
('TakenOff','ScopeChange','NoQuantity','OutOfScope')), ADD COLUMN
disposition_reason TEXT;

Note: takeoff_legend_entry is the TKO-02 legends, notes and keynotes
table named in 8.1 step 5. Its full DDL is not given in this design; the
two columns above are added to it.

#### 8.4a.5 Acceptance tests

| **Test**                   | **Pass condition**                                                                                                                                                                                                                |
|----------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| AT-T6 Easy-to-miss gate    | A package with one category unanswered keeps the workbook at DRAFT, with "Easy-to-miss checklist incomplete: \<package\>, \<category\>" listed. Answering all categories (each with its required evidence) lets that QA row pass. |
| AT-T7 Keynote disposition  | A keynote extracted by TKO-02 with no disposition fails the legend check. Disposing of it as ScopeChange creates an Assumption or RFI link.                                                                                       |
| AT-T8 Revision reset       | Importing a revised sheet sets that package's answers to ReReview, and the label returns to DRAFT.                                                                                                                                |
| AT-T9 Hand workbook        | An uploaded QA Checks row "OutOfScope" with no reason is rejected with a cell-level error. The workbook still has seven sheets.                                                                                                   |
| AT-T10 AI is proposal-only | A TKO-04 proposal never changes an answer until the estimator accepts it. Accepting it as "Taken off" creates a takeoff line with a new Item ID.                                                                                  |

### 8.4b Checks on takeoff AI results

Basis: Extension – found necessary by live tests of the standalone app
on synthetic drawings (2026-11-25; results in 10.7); see 2.1. These
checks run in the program after the gateway's schema check (10.4). They
never accept or change a row; they add flags the estimator sees on AI
review.

| Check                                         | Rule                                                                                                                                                                                                                                                                                                                                         | Test   |
|-----------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|--------|
| Citation on the page (TKO-01, TKO-02, TKO-04) | On a vector sheet with a text layer, every cited text is compared with the page text, piece by piece (quotes joined with ";", "\|", "." or "," are checked separately). Cited text that is not on the page is flagged                                                                                                                        | AT-T20 |
| No repeats (TKO-02 template 1.1)              | The template tells the model not to return items already recorded. A row that repeats a recorded legend row, RFI or assumption, or has no citation on the drawing, is flagged                                                                                                                                                                | AT-T20 |
| New work only (TKO-03 template 1.1)           | The template counts new work only: items marked existing, (E) or to be demolished are left out, and the model says in its notes how many it left out and why                                                                                                                                                                                 | AT-T21 |
| Mark positions (TKO-03)                       | On a vector sheet the program finds the tag's whole-word matches in the text layer and pairs each mark with its own tag by maximum matching. It flags a difference between the match count and the proposed count, and any mark more than 1/2 inch on paper from its tag. The check is skipped when tags are not printed beside every symbol | AT-T21 |
| Raster sheets                                 | Raster sheets have no text layer, so none of these checks can run; the review page says so and confidence stays capped at Medium (8.2)                                                                                                                                                                                                       | AT-T21 |

Live results showed why: one model returned the right counts with marks
placed up to 120 pt away, and quoted bid records as if they were drawing
text (10.7). Treat AI counts as a cross-check, AI mark positions as
unverified, and AI citations as claims to check, until they are proven
on the company's own drawings.

### 8.5 Workbook export

Sheets: Summary, Sheet Register, Takeoff Detail, Quote Packages,
Assumptions, RFIs and Clarifications, QA Checks. Real headers, frozen
header rows, filters on, units in their own column; extended quantities
and waste written as live Excel formulas referencing input cells; Quote
Packages carries blank Unit Price and an Extended Price formula. The
label READY FOR QUOTING or DRAFT, NOT READY FOR QUOTING (with blockers)
is computed by the rules engine, and every export carries the notice
that quantities are AI-assisted and must be checked by a qualified
estimator before any price is released. One Takeoff Detail table serves
both workbooks. The User Guide §3 warns of "two takeoff templates", so
the seven-sheet takeoff workbook (Takeoff prompt §5) and the T4 sheet of
the estimate workbook (Product 3) are two exports of the same table,
with the union of their columns (8.2, 7.4b). The same workbook is the
vehicle for hand takeoff: download it from the bid, fill it in Excel and
upload it back (8.7). Import of a prompt-produced takeoff workbook is
also supported, matching by header names and Item IDs.

*The workbook carries the guards in 8.3a and the expanded QA list (8.4).
The file name is Takeoff\_\<bid name\>\_\<YYYY-MM-DD\>.xlsx; the date is
added only when the bid name does not already contain it. Every download
is logged with the file hash (6.1).*

### 8.6 Mechanical and piping takeoff assemblies

Basis: Extension – the source company's website and design choice;
Product 3 T4 piping columns support the line fields only; see 2.1.

The example contractor's published scope (process and high-purity
piping, cryogenic and vacuum-jacketed piping, HVAC, plumbing, equipment
installation) is mostly linear piping plus counted components, so the
takeoff ships assembly templates that expand one measured run into the
lines suppliers and crews price. Each template is editable; sizes,
materials and specs come from the drawings or are Not verified.

| Template                                | Measured input                                  | Generated component lines                                                                                                          |
|-----------------------------------------|-------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------|
| Pipe run                                | Length by system, size, material/spec, schedule | Pipe LF; fittings by type (counted from drawing); joints/welds by size; supports and hangers; insulation and jacketing where shown |
| Tubing run (high-purity / orbital weld) | Length by size and material                     | Tube LF; orbital welds (count); fittings; supports                                                                                 |
| Valve and specialty set                 | Count from schedule or legend                   | Valves by type/size/rating; actuators; relief valves (links to service-provider recertification)                                   |
| Equipment set                           | Count from equipment schedule                   | Equipment (vessel, skid, pump, chiller, boiler, cooling tower); rigging; connections; startup                                      |
| Pressure test per system                | System boundary                                 | Test medium and pressure (from spec, else Unknown); test duration; blinds and gauges                                               |
| Cleaning per system                     | System boundary and cleanliness requirement     | Service cleaning scope line (oxygen, critical or passivation) priced through the service-quote path (7.11)                         |
| HVAC duct and plumbing                  | Duct size/length; fixture counts                | Duct by gauge/size; fittings; fixtures; rough-in                                                                                   |

The pressure-test and cleaning templates let a contractor's construction
bid carry the service provider's work as its own line with an Item ID.
When the contractor and the service provider run separate instances, the
service provider prices that work as a service quote on its own server,
downloads the quote letter, and the contractor uploads it into its bid
as a supplier quote (T7); the prices stay traceable without the two
databases being connected.

*These lines default to performer "service quote"; their contractor
labor, material and equipment columns are locked to Not applicable
(7.4f; test AT-SC6). A pre-quote ROM is created for each such package
(7.4g).*

### 8.7 Three ways to do a takeoff: measure on screen, enter by hand, or work in Excel

Every bid's Takeoff page offers three paths that feed the same Takeoff
Detail: measure on screen (8.1), type lines in by hand (8.7a), or work
offline in the Excel workbook, mixed package by package as the estimator
prefers. Whatever the path, the same rules, QA checks and READY FOR
QUOTING test apply.

|          | In the program                                                   | By hand in Excel                                                                         |
|----------|------------------------------------------------------------------|------------------------------------------------------------------------------------------|
| Start    | Open the drawing viewer and measure (8.1)                        | **Download takeoff workbook** from the bid's Takeoff page                                |
| Work     | Counts, lengths, areas on screen; AI proposals reviewed in place | Fill in the seven-sheet workbook on any computer with Excel, from paper or PDF drawings  |
| Finish   | Lines save as you go                                             | **Upload takeoff workbook**; validate, review changes, accept                            |
| Item IDs | Issued as each line is created                                   | Existing lines keep theirs; new rows leave Item ID blank and get permanent IDs on import |

**The downloaded workbook** is generated for that bid, not a blank form:

- Pre-filled from the bid: Summary (project, drawing set, revision),
  Sheet Register from the uploaded drawings, every existing Takeoff
  Detail line with its Item ID, the Assumptions and default waste
  factors, and open takeoff RFIs.

- Built for hand entry: an Instructions sheet; dropdown lists for
  measurement method, unit, confidence, package and cost code; waste,
  quantity-with-waste and purchase rounding as live formulas; header
  rows and formula columns protected so typing cannot break them.

- Traceable: a hidden, protected \_bidsuite sheet records the bid ID,
  template version, download time, downloading user and a fingerprint of
  every row as it was, so the upload can tell what changed.

- A blank copy also sits in the Master Library (4C) for takeoffs started
  before a bid exists; uploading it into a bid asks the user to confirm
  the bid first.

**Upload and validation** (runs in the background worker):

1.  Malware scan, then file checks: must be an .xlsx produced from the
    BidSuite template; the \_bidsuite sheet must name this bid, or the
    user confirms a cross-bid import; an older template version is
    mapped by column header, never by position.

2.  Row checks, each reported with sheet, row and column: required
    fields present; unit and method from the allowed lists; numbers are
    numbers; a Scaled line cites a sheet whose scale check passed on the
    Sheet Register; a missing quantity must read "Unknown" with an RFI
    reference, never blank or 0; duplicate Item IDs rejected.

3.  Recalculation: every formula result is recomputed on the server from
    the input cells; values cached in the file are ignored, so a broken
    or overwritten formula cannot change a quantity.

4.  Errors block the import and come back as a downloadable error report
    plus a copy of the workbook with the bad cells highlighted; warnings
    (for example a Low-confidence line) let the import continue.

**Review before anything changes:** a comparison screen lists rows
added, changed (old and new value per field), unchanged, and rows
missing from the upload. Missing rows are never deleted; the user
chooses Keep or Mark superseded for each. If someone changed a line in
the program after the workbook was downloaded, both versions are shown
side by side and the user picks one; nothing is overwritten silently.
Accepting the import issues Item IDs for new rows, writes every change
to the change log (source: workbook upload, user, file hash), and offers
a fresh download of the workbook with the new IDs filled in so the
offline copy stays in step.

**After import** the lines are ordinary Takeoff Detail lines: the QA
runner (8.4) reruns, the label is recomputed (READY FOR QUOTING or
DRAFT), and the uploaded file is kept on the Documents page as evidence.
The download, edit and re-upload cycle can be repeated as often as
needed, including after addenda, when revised sheets mark lines for
re-measure in the next download.

*A workbook downloaded from the standalone BidSuite Takeoff V1 app has
the same seven sheets and headers, but its \_bidsuite sheet names a bid
in another system. Uploading it is a cross-bid import: the user confirms
the target bid, rows are matched by header, every row is treated as new
and gets a BidSuite Item ID, and the app's original Item ID is kept in
the line's source reference (proposed, origin P; test AT-T24).*

### 8.7a Manual takeoff entry

Basis: Extension – user-decided (U), decided by the design owner on
2026-11-26 (not in source documents); the calculator syntax and the grid
save behaviour are design choices (D); see 2.1.

The Takeoff page also lets an estimator type takeoff lines straight into
the program, for quantities taken from paper drawings, schedules,
written dimensions or other documents, without measuring on screen.
Manual lines are ordinary Takeoff Detail lines (8.2): they get permanent
Item IDs when saved, and the same rules, QA checks (8.4), easy-to-miss
checklist (8.4a) and READY FOR QUOTING test apply.

Two ways to enter:

- Line form: one line at a time, with every 8.2 field. The package list
  starts blank unless the bid has one package, as on the viewer (8.1
  step 6).

- Grid: spreadsheet-style rows in the browser for keying or pasting many
  lines at once, with the same columns, dropdown lists and row checks as
  the takeoff workbook upload (8.7). Each row is checked when it is
  saved; a row with an error stays on the grid with the bad cells marked
  and is not saved, while correct rows save and get their Item IDs.

Methods. A manual line may use Counted, Written Dimension, Schedule,
Calculated or Scaled. Scaled is allowed only when the cited sheet passed
its scale check on the Sheet Register (8.1 step 4), the same rule as the
workbook upload (8.7). A quantity that cannot be found is entered as
Unknown with an RFI, never as blank or 0 (5.1).

Dimension calculator. The quantity can be typed, or worked out from
dimensions typed in the line's Formula or Dimensions field: feet and
inches (for example 12'-6"), decimal feet, or m and mm on a metric bid;
products such as length × width or length × width × depth; a count times
a length; and sums of these. Volumes convert to CY (÷ 27) or m³ as in
on-screen measuring (8.1 step 6). The program works out the quantity
with Decimal arithmetic, stores the expression as the line's formula and
works it out again whenever the line is saved. An expression it cannot
read is refused with the reason, and a dimension entered as Unknown
makes the quantity Unknown.

Source. Each manual line cites its source: a registered drawing sheet
(and detail, where there is one), or another document of the bid (for
example a specification section, an owner's quantity list or site-walk
notes) with a short reason. A line that cites no drawing sheet is capped
at Medium confidence, as lines on raster sheets are (8.2). Manual lines
have no measurement geometry, so they cannot be highlighted on a sheet;
the line shows its source reference instead. Each Takeoff Detail line
records how it was entered (measured on screen, manual entry, workbook
upload or accepted AI proposal), and every manual save goes to the
change log with source Manual entry and the user.

### 8.8 The standalone BidSuite Takeoff V1 app

Basis: Extension – user-directed (2026-11-25); see 2.1.

The standalone app remains a separate product for people who need a
takeoff tool without the full suite: a single-user Windows 11 portable
edition, a single-user Ubuntu install, and a multi-user Ubuntu server
with Microsoft Entra ID sign-in, bid teams and Compliance Officer
approval. It and BidSuite Web share the takeoff rules, the seven-sheet
workbook, the TKO templates, the checks in 8.4b and the evaluation kit,
so a change made in one is made in the other. The two never share a
database; the workbook (8.7) is the only exchange.

## 9. Purchasing module

After award, the Purchasing module builds the eight-sheet buyout
workbook from the same project database: takeoff quantities, Item IDs,
the awarded estimate and the leveling sheet are already there, so
Initial Build is a mapping step rather than a re-upload.

### 9.1 Modes

- **Initial Build** (default): map Item IDs (new items get -PUR),
  takeoff RFIs into Exceptions with original IDs, Sheet Register into
  Sources; extract purchasing requirements, flowdowns and submittals
  from contract documents (AI tasks PUR-01 to PUR-04); place mandatory
  sellers in Quote slot 1. No supplier search.

What each purchasing extraction task does. PUR-01 Item requirements: for
each Item ID, the technical and purchasing requirements the contract
documents state (specifications, approved or mandatory sellers,
specialty-metals and counterfeit-parts restrictions), with citations;
mandatory sellers go to Quote slot 1. PUR-02 Flowdown clauses: the FAR,
DFARS, export-control and customer clauses that must pass to each
package, with their triggers, for the Flowdowns sheet (9.2, 9.4). PUR-03
Submittals: required submittals and deliverables per package, including
CDRL and FAI types, for the Submittals sheet (9.2, 9.6). PUR-04 Sources
and exceptions: links each extracted requirement to its source document
in Sources, and raises an Exception for a conflict, missing information
or a requirement no item covers. Each task has its own prompt template
(10.2a), and every result is Not verified until Purchasing staff accept
it in the Review panel. Built in block B46; test AT-P20; requested by
the design owner on 2026-11-25 (origin U).

*Initial Build copies the awarded version's scope assignments into
purchasing responsibility and package (7.4f; test AT-SC7). An approved
plug carried into Purchasing has evidence type "Budgetary estimate, with
basis", never a quotation (7.4g).*

*PUR-01 to PUR-05 use per-task prompt templates (10.2a), filled with the
contract documents, the takeoff and awarded estimate data by Item ID,
the Search_Mode and vendor list, open Exceptions and the flowdown
clauses that apply to the item.*

*Purchasing applies to every award, not only federal ones. Initial Build
starts once the award setup (7.12) is accepted (G-14). The clause
screens (9.4) and flowdown seeds are chosen from the bid's bid type
(4D.4 A), funding_source and contract type: federal-only screens read
"Not applicable – \<reason\>" on Commercial and State and local bids,
and state or owner flowdowns come from the contract's T1 rows. The
module is called Purchasing; "Federal Purchasing" remains the name of
the source prompt. Test AT-A2.*

- **Update and Source:** research up to three distinct legal selling
  entities per open item under Search_Mode (AI task PUR-05, using web
  search only on items not flagged SearchRestricted); rank offers; draft
  RFQs from public information.

- **Staging:** work is filtered by procurement package; the dashboard
  shows which packages remain.

- **Checkpoint:** an on-demand report; the database itself is the
  persistent record, so no chat restart is needed.

*Two kinds of early purchase. The "early-release decision" on the
Purchasing sheet means releasing a package before its submittals are
approved, inside an awarded contract. Buying before the award setup is
accepted is a separate at-risk purchase request: items, an amount cap,
the reason, the cancellation and restocking exposure, and a T9 risk row,
approved by the Authorized Official (and the Pricing Approver when the
cap is above the company tier). An approved request creates a
provisional package that is the only exception to gate G-14. It passes
the 9.8 checklist with checks 1 and 2 marked "Not applicable – at risk".
When the award setup is accepted the package converts to a normal one
and check 1 is run; if the award does not come, it is closed with the
cancellation cost recorded. Test AT-P27.*

### 9.2 Worksheets and tables

| Sheet                                    | Key rules coded                                                                                                                                                                                                                                                                                                                   |
|------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Purchasing (+ control block)             | One row per distinct item; field groups Identification, Technical, Quantities, Schedule & Submittals, Decision & Cost, Quote Summaries; control block shows known base-scope costs, pricing completeness, unpriced count, buyout vs estimate variance, pending submittals, long-lead, HOLD count, data-approval approver and date |
| Vendors                                  | Vendors!A2 = "Search", Vendors!B2 = validated Search_Mode list (Any US vendor / Prioritize Vendors list then any US vendor / Vendors list only; default the middle one); Use blank ≠ permission; Do not use excludes aliases and marketplace listings; researched suppliers are never added here                                  |
| Quotes                                   | Permanent Quote IDs; Slot 1–3; Current/Archived; Keep this quote lock; one Current per Item and slot; evidence type from the fixed list; confidential                                                                                                                                                                             |
| Submittals                               | Submittal ID + revision; item–submittal mapping table as the single authority; original reviewer codes kept plus normalized filter status; dates calculated only from documented durations                                                                                                                                        |
| Flowdowns                                | One row per clause per PO/subcontract package; applies Yes/No/Not verified with rationale and reviewer                                                                                                                                                                                                                            |
| Sources (keys and change rules: 9.2b)    | Document register shared with estimating and takeoff                                                                                                                                                                                                                                                                              |
| Exceptions (keys and change rules: 9.2b) | Includes sourcing categories (Part located – price Unknown, Possible match – Not verified, etc.)                                                                                                                                                                                                                                  |
| Changes                                  | Every meaningful edit; superseded records are marked, never deleted                                                                                                                                                                                                                                                               |

### 9.2a Field-level schemas for the eight Purchasing sheets

*The fields below are taken from the Federal Purchasing prompt §4–§13 in
the prompt's own order and wording, so the export matches the prompt's
workbook. Every ID is a stable text ID, never a row number (§5). Every
money, quantity and date field is a Tracked value (5.1) with Unknown and
Not verified markers. "Not verified – \<reason\>" is the status wording
(§0).*

Workbook format rules (Purchasing prompt §5, §15)

| **Field group**     | **Fields (in order)**                                                                                                                                                                                                                                                                                                                                                                      | **Rules and source**                                                                                                                                                                   |
|---------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Sheets              | 1 Purchasing, 2 Vendors, 3 Quotes, 4 Submittals, 5 Flowdowns, 6 Sources, 7 Exceptions, 8 Changes (all visible); optional hidden Agent Baseline                                                                                                                                                                                                                                             | Exactly eight visible sheets in this order (§5). The Agent Baseline sheet is hidden and documented, holding last generated values (§5, §13).                                           |
| Layout              | Structured Excel tables with filters; frozen identifier columns; readable widths; wrapped text; hyperlinks; date and currency formats; collapsible grouped detail fields                                                                                                                                                                                                                   | No merged cells inside tables, no macros, no external links (§5). Export validation rejects any of these.                                                                              |
| File name           | \<project\>\_\<YYYY-MM-DD\>\_v\<workbook version\>.xlsx                                                                                                                                                                                                                                                                                                                                    | §15: named by project, date and version.                                                                                                                                               |
| Pre-delivery checks | document coverage; source references; takeoff reconciliation; duplicate scope; quantity/unit math; required-seller placement; exclusions; SAM.gov status; distinct-supplier counts; quote dates and evidence; missing-slot reasons; flowdown coverage; submittal links and revisions; long-lead dates; release conditions; edit preservation; formulas; dropdowns; hyperlinks; readability | §14. Seeded as purchasing_check rows and run on every export. Any material failure is written to Exceptions and the handoff summary, and the workbook cannot be called complete (§14). |
| Handoff summary     | item count; document coverage; pricing coverage by evidence type; buyout-versus-estimate variance; mandatory suppliers; long-lead items; pending submittals; flowdowns Not verified; HOLD items with owners; outside-list fallbacks; unlocated parts; preserved edits; decisions for an authorized official                                                                                | §15. Generated with each export. The compliance statement is limited to the requirements actually checked.                                                                             |

Control block above the Purchasing sheet (§5)

| **Field group**         | **Fields (in order)**                                                                                                                                                                                                                     | **Rules and source**                                                                                                                                                                                                       |
|-------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Identification          | Project ID; contract number; workbook version; revision date; delivery location; currency; estimate purpose; basis-of-estimate reference                                                                                                  | Version increments on every export; currency is ISO code; no mixed currencies without a dated conversion basis (§14).                                                                                                      |
| Data handling           | Data-handling approval: approver name and date                                                                                                                                                                                            | From the bid's data-approval record (5.5); blank = Unknown and AI blocked.                                                                                                                                                 |
| Instructions and legend | Edit-and-reupload instructions; legend for inputs, formulas, researched data, judgments, Unknown/Not verified entries                                                                                                                     | Fixed text from the master template.                                                                                                                                                                                       |
| Summary (calculated)    | Base-scope known costs; pricing completeness; unpriced count; buyout-versus-estimate variance; pending submittals; long-lead items; HOLD count; unresolved issues; counts and totals of fully priced, partially priced and unpriced items | Never shows a partial subtotal as a complete estimate (§5, §14). Workflow state: current mode (Initial Build / Update and Source), Search_Mode in force, packages done and packages remaining (§1 staging and checkpoint). |

1\. Purchasing: one row per distinct purchase item (§6)

| **Field group**         | **Fields (in order)**                                                                                                                                                                                                                                                                                                                                                                    | **Rules and source**                                                                                                                                                                                                                                                                                                                                                                                       |
|-------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Identification          | Item ID; takeoff Item ID and revision; parent assembly; active/superseded; research action (Update, Keep, Exclude); description; trade/category; specification section and paragraph; drawing sheet/detail; equipment tag; location; CLIN or bid item; work package; base/option/alternate; purchasing responsibility; PO or subcontract package; Include in estimate Yes/No with reason | Item ID = takeoff ID, or a new ID with -PUR (§3), keyed with bid/award (6.2). Responsibility in {Contractor, Subcontractor, Government/owner-furnished, Existing to remain} (§3). A Subcontractor item links to its subcontract package (§2A). Consolidate identical items only when technical requirements, responsibility, delivery and submittal conditions match, keeping the location breakdown (§3). |
| Technical requirements  | Manufacturer; exact model/part number; required size, capacity, material, finish, rating, voltage, configuration, certifications, accessories; acceptable-manufacturer list; source restriction; mandated seller/channel; substitution conditions; domestic-content and prohibited-source determination; search restricted Yes/No; source evidence                                       | Source restriction in {Open source; Approved manufacturers list; Required manufacturer/model; Basis of design or equal permitted; Required seller/channel; Unknown} (§4). Search restricted = Yes for CUI/export-controlled details unless the contracts lead confirms they are public (§0). Equivalents are alternatives, never silent replacements (§4).                                                 |
| Quantities              | Documented quantity; base unit; basis and confidence; explicit allowance/spares; quantity available or committed; net to buy; user override and reason (kept separate from source quantity)                                                                                                                                                                                              | Basis in {Counted, Written dimension, Scaled, Schedule, Calculated, Contract-stated, User-entered} (§3). Takeoff waste and rounding used as delivered and never applied twice; pack and minimum-order rounding at quote level (§6, §14).                                                                                                                                                                   |
| Schedule and submittals | Need-by date; schedule activity; long-lead Yes/No; latest order date; early-release decision and approver; Submittal IDs; submittal requirement; review summary; order/fabrication/delivery/installation conditions; release status; blockers                                                                                                                                            | Latest order date back-scheduled from need-by through submittal prep, review, resubmittal allowance, fabrication and shipping using documented or user durations only, else Unknown (§6). Submittal requirement in {Required; Not required as documented; Unknown}; release conditions are a separate field (§4).                                                                                          |
| Decision and cost       | Recommended Quote ID and reason; Selected Quote ID (editable); estimate-basis Quote ID; buyout amount and completeness; basis-of-estimate amount; variance; purchase status; user notes                                                                                                                                                                                                  | Selected blank → a suitable recommendation is the estimate basis. A selected quote is preserved and never switched automatically (§6). Variance by Item ID and work package; material variance flagged to the Pricing Approver (§2A). Purchase status per 5.3.                                                                                                                                             |
| Quote summaries         | For Quotes 1, 2, 3: supplier; evidence type/status; normalized unit price; known subtotal or complete delivered cost (labeled); lead time; link to the Quotes record                                                                                                                                                                                                                     | Read-only references to Quotes; no duplicate editable prices (§6).                                                                                                                                                                                                                                                                                                                                         |

2\. Vendors (§7)

| **Field group**  | **Fields (in order)**                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | **Rules and source**                                                                                                                                                                                                                                                                                                                                              |
|------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Search selector  | Vendors!A2 = "Search"; Vendors!B2 = Search_Mode, validated dropdown with exactly: Any US vendor \| Prioritize Vendors list then any US vendor \| Vendors list only                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Default for new workbooks: Prioritize Vendors list then any US vendor. Preserved on reupload (§7, §13). Guard: if B2 is blank or not one of the three values, the program logs an Exception ("Search_Mode blank or invalid"), keeps all existing research, continues document-only work, and runs no supplier search. It never falls back to a broader mode (§7). |
| Vendor table     | Vendor ID; Use (Use / Do not use); approval status, scope, basis, approver and date if documented; search priority; legal and trading names; manufacturer/distributor type; product categories; represented brands; authorized-distributor evidence; website; US-presence verification; street, city, state, ZIP, country; SAM.gov registration and exclusion check with date; size and socioeconomic status with evidence; sales contact, title/department, public RFQ email, telephone/extension, alternate contact, RFQ URL; standard payment and shipping terms if known; last verified date; source; user notes | Use blank ≠ permission: the vendor is not researched. Recorded scope limits research; blank scope does not. Do not use excludes the seller, its aliases and marketplace listings in every mode. Approval and Use are set only from an explicit user list or documented authorization (§7).                                                                        |
| SAM.gov check    | sam_registration_status; sam_exclusion_status; sam_checked_date; sam_checked_by                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Checked separately from Do not use. Unchecked = Not verified (§0 Ethics). The check is done by a person on SAM.gov and recorded; the AI does not certify it. A SAM.gov exclusion on a mandatory seller triggers the §8 HOLD below.                                                                                                                                |
| Mode behaviour   | Any US vendor: suitable suppliers with verified US operations, list not limiting, Do not use honored. Prioritize: listed Use vendors first within scope, then other eligible US vendors only when the list cannot supply enough suitable offers. Vendors list only: listed Use vendors within scope; unfilled slots explained, never broadened.                                                                                                                                                                                                                                                                      | §7. Newly researched suppliers are never added to Vendors; they appear in Quotes as "Outside list – approval not established" (§7).                                                                                                                                                                                                                               |
| Fallback reasons | Quote.fallback_reason in {Not carried; Price unavailable; Too few suppliers; Delivery not met}                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Required on every outside-list quote under Prioritize mode (§7). Reported in the handoff summary as outside-list fallbacks (§15).                                                                                                                                                                                                                                 |

3\. Quotes: one record per Item ID, supplier offer and revision (§8–§10)

| **Field group**             | **Fields (in order)**                                                                                                                                                                                                                                                                                                                                                                                  | **Rules and source**                                                                                                                                                                                                                                                                                                                                                                                                                                           |
|-----------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Record control              | Quote ID (permanent); Item ID; Slot (1, 2, 3); Current/Archived; Keep this quote Yes/No                                                                                                                                                                                                                                                                                                                | At most one Current record per Item ID and slot. Revised offers get new Quote IDs and the predecessor is archived without breaking references. Locked slots are unchanged; new findings become proposed updates or exceptions. The sheet is confidential (§10, §0 Ethics).                                                                                                                                                                                     |
| Identity and contacts       | Item ID; Quote ID; slot; Vendor ID if listed; legal supplier name; listed/outside-list status; contact or department; email; telephone/extension; address; website; RFQ URL; US presence; SAM.gov status; evidence                                                                                                                                                                                     | Three distinct legal selling entities per item; branches, websites or listings of one seller count once (§9). Contacts captured for all three candidates even when priced (§10).                                                                                                                                                                                                                                                                               |
| Product and eligibility     | Manufacturer; full model/part number; seller SKU; configuration; condition; included accessories; exact/alternative match; deviations; seller authorization evidence; source restriction check; product origin; domestic-content and prohibited-source evidence; unresolved approvals                                                                                                                  | A US seller address does not establish origin (§0 Guards).                                                                                                                                                                                                                                                                                                                                                                                                     |
| Price and order basis       | Evidence type; quote number if present; quote date; expiration; date checked; currency; price per selling unit; selling unit; pack content; minimum order; price tier; required quantity; vendor order quantity; base-unit conversion; normalized unit price; extension; discounts; freight; tax; other charges; known subtotal; complete delivered cost when supportable; completeness and exclusions | Evidence type in {Formal supplier quotation (reference and date); Publicly listed price; Budgetary estimate (basis); Historical or expired quotation; Not verified – price unavailable, RFQ required; No eligible supplier located} (§9). Expiry Unknown unless provided. Missing price, tax, freight and fees are blank numeric inputs with status. Complete delivered cost only when every component is known or documented as zero or not applicable (§14). |
| Delivery and terms          | Stock; availability; lead time and when its clock starts; quoted delivery date if supplied; destination and assumptions; payment terms and retainage; warranty; return/restocking terms; source URL or uploaded quote reference                                                                                                                                                                        | §10.                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| Recommendation              | Eligibility status; ranking reason; fallback reason; missing evidence; next action; user notes                                                                                                                                                                                                                                                                                                         | Ranking: ability to meet the latest order date, then comparable delivered cost when known, then reliability of availability and evidence. Conditional where evidence is missing (§9).                                                                                                                                                                                                                                                                          |
| Mandatory seller (Quote 1)  | mandatory_seller Yes/No; requirement source (contract clause or approval record); identity, contacts, product, linked submittals                                                                                                                                                                                                                                                                       | A seller is mandatory only when the contract or a valid approval record requires it. A named manufacturer or model alone does not make a mandatory seller (§4, §8). Quote 1 is reserved even when the price is Unknown. If the contract permits only one seller, Quotes 2 and 3 read "Not applicable – contract source restriction". If only the manufacturer/model is restricted, permitted sellers of it are searched (§8).                                  |
| Mandatory-seller HOLD cases | hold_reason in {Excluded (Do not use); Absent from strict Vendors list; Outside US constraint; Excluded in SAM.gov; Approval conflict}                                                                                                                                                                                                                                                                 | In any of these cases the seller stays in Quote 1 as reference, the item goes to HOLD and an Exception is logged. Contract and user controls are never overridden, and unaffected items continue (§8).                                                                                                                                                                                                                                                         |

4\. Submittals: one row per package or deliverable and revision (§11)

| **Field group**          | **Fields (in order)**                                                                                                                                                                                                                                                                                                                                                               | **Rules and source**                                                                                                                                                                                                                                                                                                                                                                                                                                           |
|--------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Identity                 | Submittal ID; revision; current/superseded; affected Item IDs (derived); title; specification section and paragraph; drawing reference; required deliverable; contract SD designation; Government-approval or information-only; proposed manufacturer/model; supplier; responsible preparer/subcontractor; contractor QC reviewer; A/E/consultant or Government approving authority | Key = Submittal ID + Revision. Many items per submittal and many submittals per item through one authoritative item_submittal mapping table. That table holds item-specific exclusions, partial approvals and conditions; displayed lists are derived from it (§11).                                                                                                                                                                                           |
| Planned dates            | planned preparation date; planned submission date; required review period and calendar/working-day basis; approval-needed date; material-needed date; schedule activity                                                                                                                                                                                                             | Calculated only from documented or user-supplied durations and calendars, labeled "calculated", else Unknown (§11).                                                                                                                                                                                                                                                                                                                                            |
| Actual dates and history | contractor review date; actual submission date; receipt date; transmittal number; reviewer; referral and referral date; exact reviewer action/code; return date; comments and conditions; resubmission requirement, date and cycle count; actual approval date and authority when evidenced; approval record source; release conditions                                             | Each review cycle is a submittal_event row (submission → referral → action → return), so history is never overwritten. Prior revisions are retained. User-entered approvals are marked user-entered and Not verified unless there is evidence (§11). G712-aligned recordkeeping (receipt, referral, action, return, revision history), not an official AIA form (prompt introduction).                                                                         |
| Status                   | original disposition code (contract terminology); normalized status in {Not started, In preparation, SUBMITTED, Under review, Returned with conditions, Resubmission required, Approved as documented, Rejected, CLOSED}                                                                                                                                                            | Approval must match the item, configuration and current revision. "Approved as noted" does not clear every condition. Approval for purchasing is separate from approval for fabrication, installation or other events (§11). UFGS 01 33 00, an agency register or USACE ENG 4288 formats and codes apply only when the contract requires them; agency_register_required Yes/No and agency_system_name record any register this workbook does not replace (§2). |

5–8. Flowdowns, Sources, Exceptions, Changes (§12)

| **Field group** | **Fields (in order)**                                                                                                                                                                                                                                                                                             | **Rules and source**                                                                                                                                                                                                                                                                                                                          |
|-----------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Flowdowns       | Flowdown ID; package; recipient type (supplier, subcontractor, lower tier); clause number and title; version/date verified; source; trigger (dollar threshold, commercial item status, work type, CUI/FCI access, site work); applies Yes/No/Not verified with rationale; recipient acceptance evidence; reviewer | One row per clause per PO or subcontract package. Covers at least the §2 screens plus equal opportunity and incorporated agency clauses. Clause numbers and thresholds are Not verified until checked (§0).                                                                                                                                   |
| Sources         | Document ID; exact filename; title; revision/date; role; current/superseded; pages reviewed; readability/OCR status; gaps                                                                                                                                                                                         | Includes mapped takeoff Sheet Register entries. Requirements are cited by Document ID plus PDF page, printed page, spec paragraph or sheet/detail (§12). Shares the document register (T2).                                                                                                                                                   |
| Exceptions      | Issue ID; source ID (takeoff RFI, estimating RFI, or new); affected record IDs; category; description; evidence; consequence; priority; HOLD Yes/No; decision or action needed; owner; status; date                                                                                                               | Sourcing categories: Part located – price Unknown; Possible match – Not verified; Discontinued/obsolete – Not verified; Part not located; Fewer than three eligible suppliers; Search or source access unavailable. A part not located keeps its purchase row and records identifiers searched, channels checked, date and next action (§12). |
| Changes         | timestamp; record ID; field; previous value; new or proposed value; reason; source                                                                                                                                                                                                                                | Superseded quotes, submittal revisions and scope are marked, never deleted (§12).                                                                                                                                                                                                                                                             |

Tests for the guards above: AT-P3, Search_Mode blank or invalid: no
supplier search runs, an Exception is logged and existing research is
kept. AT-P4, single-seller contract: Quotes 2 and 3 read "Not applicable
– contract source restriction". AT-P5, mandatory seller excluded in
SAM.gov: the item is HOLD with an Exception and the seller stays in
Quote 1.

### 9.2b Keys, references and change rules for the Purchasing records

*Purchasing uses the same keying pattern as the rest of the design, for
the links from the Sources and Exceptions sheets to the document
register (T2) and the RFI log (T8) and for every other Purchasing
cross-reference (Item, Vendor, Quote, Submittal, Flowdown, package):
every record is keyed by bid_id plus its own stable ID, and every
reference carries bid_id, so a record can only point to records of the
same bid. bid_id here is the awarded bid the Purchasing workbook was
started from (4A: "one-click start of the Purchasing workbook"). IDs are
immutable (6.2) and nothing is deleted: references use ON DELETE
RESTRICT, and records leave use through a status change, as Purchasing
§12 requires ("Mark superseded … never delete them").*

Purchasing tables (illustrative DDL; the Django models are
authoritative, as in 7.4):

-- Purchasing records, keyed per bid. All FKs are ON UPDATE RESTRICT ON
DELETE RESTRICT.  
CREATE TABLE po_package (bid_id uuid NOT NULL REFERENCES bid, package_id
TEXT, -- PO or subcontract package  
kind TEXT NOT NULL CHECK (kind IN ('PO','Subcontract')), title TEXT,
recipient TEXT,  
status TEXT NOT NULL DEFAULT 'HOLD' CHECK (status IN ('HOLD','READY FOR
AUTHORIZED RELEASE','RELEASED','CLOSED','WITHDRAWN')),  
release_approval_id TEXT REFERENCES approval_record,
issuance_evidence_attachment_id TEXT,  
PRIMARY KEY (bid_id, package_id));  
  
CREATE TABLE vendor (bid_id uuid NOT NULL REFERENCES bid, vendor_id
TEXT, -- Vendors sheet  
use_flag TEXT CHECK (use_flag IN ('Use','Do not use')), -- blank = not
permission  
legal_name TEXT NOT NULL, approval_status TEXT, scope TEXT, approver
TEXT, approval_date date,  
sam_registration_status TEXT, sam_exclusion_status TEXT,
sam_checked_date date, sam_checked_by TEXT,  
-- remaining 9.2a Vendor fields omitted here  
PRIMARY KEY (bid_id, vendor_id));  
  
CREATE TABLE purchasing_item (bid_id uuid NOT NULL, item_id TEXT, --
Purchasing sheet row  
takeoff_rev TEXT, parent_item_id TEXT, active boolean NOT NULL DEFAULT
true,  
research_action TEXT CHECK (research_action IN
('Update','Keep','Exclude')),  
responsibility TEXT CHECK (responsibility IN
('Contractor','Subcontractor','Government/owner-furnished','Existing to
remain')),  
package_id TEXT, recommended_quote_id TEXT, selected_quote_id TEXT,
estimate_basis_quote_id TEXT,  
estimate_level_id TEXT, -- the bid record (T7) this buyout is compared
with  
mandatory_seller_req_id TEXT, -- contract requirement that makes a
seller mandatory (§8)  
purchase_status TEXT, hold boolean NOT NULL DEFAULT false,  
-- remaining 9.2a Purchasing fields omitted here  
PRIMARY KEY (bid_id, item_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES item(bid_id, item_id), --
takeoff ID, or a -PUR item (6.2)  
FOREIGN KEY (bid_id, parent_item_id) REFERENCES item(bid_id, item_id),  
FOREIGN KEY (bid_id, package_id) REFERENCES po_package(bid_id,
package_id),  
FOREIGN KEY (bid_id, estimate_level_id) REFERENCES quote_level(bid_id,
level_id),  
FOREIGN KEY (bid_id, mandatory_seller_req_id) REFERENCES
compliance_req(bid_id, req_id),  
CHECK (responsibility \<\> 'Subcontractor' OR package_id IS NOT NULL));
-- §2A: linked to its subcontract package  
  
CREATE TABLE quote (bid_id uuid NOT NULL, quote_id TEXT, item_id TEXT
NOT NULL, -- Quotes sheet  
slot INTEGER NOT NULL CHECK (slot IN (1,2,3)), is_current boolean NOT
NULL, keep_lock boolean NOT NULL DEFAULT false,  
vendor_id TEXT, -- NULL for outside-list suppliers  
listed_status TEXT CHECK (listed_status IN ('Listed','Outside list –
approval not established')),  
supersedes_quote_id TEXT, mandatory_seller boolean NOT NULL DEFAULT
false,  
fallback_reason TEXT CHECK (fallback_reason IN ('Not carried','Price
unavailable','Too few suppliers','Delivery not met')),  
evidence_type TEXT, slot_not_applicable_reason TEXT, -- 'Not applicable
– contract source restriction'  
-- remaining 9.2a Quote fields omitted here  
PRIMARY KEY (bid_id, quote_id),  
FOREIGN KEY (bid_id, item_id) REFERENCES purchasing_item(bid_id,
item_id),  
FOREIGN KEY (bid_id, vendor_id) REFERENCES vendor(bid_id, vendor_id),  
FOREIGN KEY (bid_id, supersedes_quote_id) REFERENCES quote(bid_id,
quote_id),  
CHECK (listed_status \<\> 'Listed' OR vendor_id IS NOT NULL));  
CREATE UNIQUE INDEX quote_one_current ON quote (bid_id, item_id, slot)
WHERE is_current; -- §10  
ALTER TABLE purchasing_item  
ADD FOREIGN KEY (bid_id, recommended_quote_id) REFERENCES quote(bid_id,
quote_id) DEFERRABLE INITIALLY DEFERRED,  
ADD FOREIGN KEY (bid_id, selected_quote_id) REFERENCES quote(bid_id,
quote_id) DEFERRABLE INITIALLY DEFERRED,  
ADD FOREIGN KEY (bid_id, estimate_basis_quote_id) REFERENCES
quote(bid_id, quote_id) DEFERRABLE INITIALLY DEFERRED;  
  
CREATE TABLE submittal (bid_id uuid NOT NULL REFERENCES bid,
submittal_id TEXT, revision TEXT, -- Submittals sheet  
is_current boolean NOT NULL, normalized_status TEXT, original_code
TEXT,  
-- remaining 9.2a Submittal fields omitted here  
PRIMARY KEY (bid_id, submittal_id, revision));  
CREATE UNIQUE INDEX submittal_one_current ON submittal (bid_id,
submittal_id) WHERE is_current;  
CREATE TABLE submittal_event (bid_id uuid, submittal_id TEXT, revision
TEXT, event_no INTEGER, -- review-cycle history  
event TEXT CHECK (event IN
('Submitted','Received','Referred','Action','Returned','Resubmitted')),  
event_date date, actor TEXT, action_code TEXT, transmittal_no TEXT,
attachment_id TEXT,  
PRIMARY KEY (bid_id, submittal_id, revision, event_no),  
FOREIGN KEY (bid_id, submittal_id, revision) REFERENCES
submittal(bid_id, submittal_id, revision));  
CREATE TABLE item_submittal (bid_id uuid, item_id TEXT, submittal_id
TEXT, revision TEXT, -- the single authority (§11)  
item_exclusions TEXT, partial_approval TEXT, conditions TEXT,  
PRIMARY KEY (bid_id, item_id, submittal_id, revision),  
FOREIGN KEY (bid_id, item_id) REFERENCES purchasing_item(bid_id,
item_id),  
FOREIGN KEY (bid_id, submittal_id, revision) REFERENCES
submittal(bid_id, submittal_id, revision));  
  
CREATE TABLE flowdown (bid_id uuid NOT NULL, flowdown_id TEXT,
package_id TEXT NOT NULL, -- Flowdowns sheet  
recipient_type TEXT CHECK (recipient_type IN
('Supplier','Subcontractor','Lower tier')),  
clause_number TEXT NOT NULL, clause_title TEXT, source_doc_id TEXT,
source_req_id TEXT,  
regulatory_check_id uuid REFERENCES regulatory_check, -- version/date
verified (4D.4 D)  
applies TEXT CHECK (applies IN ('Yes','No','Not verified')), rationale
TEXT,  
acceptance_evidence_attachment_id TEXT, reviewer TEXT,  
PRIMARY KEY (bid_id, flowdown_id),  
FOREIGN KEY (bid_id, package_id) REFERENCES po_package(bid_id,
package_id),  
FOREIGN KEY (bid_id, source_doc_id) REFERENCES document(bid_id,
doc_id),  
FOREIGN KEY (bid_id, source_req_id) REFERENCES compliance_req(bid_id,
req_id));  
  
-- Sources sheet = the bid's document register (T2, 7.4c) rows with a
purchasing role, plus mapped takeoff  
-- Sheet Register entries. There is no separate Sources table.
Requirement citations point at the register:  
CREATE TABLE source_citation (bid_id uuid NOT NULL, citation_id TEXT,
doc_id TEXT NOT NULL,  
pdf_page INTEGER, printed_page TEXT, spec_paragraph TEXT, sheet_detail
TEXT,  
record_type TEXT NOT NULL CHECK (record_type IN
('Item','Submittal','Flowdown','Quote','Exception')),  
record_id TEXT NOT NULL, -- integrity enforced per record_type by
trigger  
stale boolean NOT NULL DEFAULT false, -- set when the cited document is
superseded  
PRIMARY KEY (bid_id, citation_id),  
FOREIGN KEY (bid_id, doc_id) REFERENCES document(bid_id, doc_id));  
  
CREATE TABLE purchasing_exception (bid_id uuid NOT NULL, issue_id TEXT,
-- Exceptions sheet  
source_kind TEXT NOT NULL CHECK (source_kind IN ('Takeoff
RFI','Estimating RFI','New')),  
source_rfi_id TEXT, -- the ORIGINAL RFI ID, never renumbered (§2A)  
category TEXT, description TEXT NOT NULL, evidence TEXT, consequence
TEXT, priority TEXT,  
hold boolean NOT NULL DEFAULT false, action_needed TEXT, owner TEXT,  
status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','In
progress','Closed')),  
review_flag TEXT, -- set by the change rules below  
raised_on date NOT NULL,  
PRIMARY KEY (bid_id, issue_id),  
FOREIGN KEY (bid_id, source_rfi_id) REFERENCES rfi(bid_id, rfi_id),  
CHECK ((source_kind = 'New') = (source_rfi_id IS NULL)));  
CREATE TABLE exception_link (bid_id uuid, issue_id TEXT, -- affected
record IDs  
record_type TEXT NOT NULL CHECK (record_type IN
('Item','Quote','Submittal','Flowdown','Package','Vendor','Document')),  
record_id TEXT NOT NULL, -- integrity enforced per record_type by
trigger  
PRIMARY KEY (bid_id, issue_id, record_type, record_id),  
FOREIGN KEY (bid_id, issue_id) REFERENCES purchasing_exception(bid_id,
issue_id));  
  
-- Changes sheet = change_log rows (6.1) for this bid with module
'Purchasing'. change_log carries  
-- bid_id, record_type and record_id, checked by the same
per-record_type trigger.  
  
-- RFI status (T8 'Status' column, values fixed here; extension): Open
\| Answered \| Closed \| Withdrawn.

Polymorphic references. source_citation, exception_link and change_log
point at several record types, so no single foreign key can cover them.
A trigger checks on insert and update that (bid_id, record_id) exists in
the table for record_type: Item → purchasing_item, Quote → quote,
Submittal → submittal (current revision), Flowdown → flowdown, Package →
po_package, Vendor → vendor, Document → document. The same trigger
rejects a reference to another bid.

Change rules. When a referenced row is withdrawn, superseded or
reopened, the referring rows are never deleted or silently changed. They
are flagged, and the decision stays with a person (Purchasing §0 Guards,
§12, §13):

| **Referenced record**       | **Event**                                                | **Effect on referring records**                                                                                                                                                                                                                                                                                                                  |
|-----------------------------|----------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Document (T2)               | Superseded (superseded_by set) or changed by an addendum | Its Sources row shows superseded. Every source_citation to it gets stale = true. One Exception is opened ("source superseded – recheck"), linked to each affected Item, Submittal or Flowdown. Items whose requirement came only from the superseded document go to Conditional until reviewed. Nothing moves to the new document automatically. |
| Document (T2)               | Delete attempt                                           | Refused (RESTRICT). Documents leave use only by being superseded.                                                                                                                                                                                                                                                                                |
| RFI (T8)                    | Answered or Closed                                       | Linked Exceptions keep the original RFI ID. Each gets review_flag "source RFI answered – review" and stays Open until its owner closes it. HOLD is not cleared automatically.                                                                                                                                                                    |
| RFI (T8)                    | Withdrawn                                                | Linked Exceptions get review_flag "source RFI withdrawn – confirm whether issue remains". Status unchanged. Closing needs the owner's reason.                                                                                                                                                                                                    |
| RFI (T8)                    | Reopened (Answered/Closed → Open)                        | Linked Exceptions that were Closed reopen. HOLD is re-evaluated for every linked record, and a change_log row records the reopen.                                                                                                                                                                                                                |
| Item                        | Superseded (item.status = Superseded, 6.2)               | purchasing_item.active = false. Its quotes, submittal links and flowdowns are kept and marked superseded scope. A released package containing it raises an Exception.                                                                                                                                                                            |
| Quote                       | Revised (new Quote ID, predecessor archived)             | References to the old Quote ID are kept. If it was the Selected or estimate-basis quote, the item shows Not verified "selected quote superseded" and the selection is never switched automatically (§6, §13). A locked slot stays unchanged.                                                                                                     |
| Vendor                      | Set to Do not use, or SAM.gov exclusion found            | Quotes from that vendor are kept and flagged. If the vendor is the mandatory seller or holds the selected quote, the item goes to HOLD with an Exception (§8).                                                                                                                                                                                   |
| Submittal                   | New revision                                             | item_submittal rows for the old revision are kept as history. Release conditions are checked against the current revision only. "Approved" on an old revision no longer satisfies a release condition (§11).                                                                                                                                     |
| PO package                  | WITHDRAWN                                                | Items keep the package link, and an Exception asks the owner to move them. Flowdowns for the package stay as history.                                                                                                                                                                                                                            |
| Compliance requirement (T1) | Applicability changed                                    | Items with mandatory_seller_req_id pointing at it are re-checked. If the requirement no longer applies, the mandatory-seller flag is shown as Not verified pending review.                                                                                                                                                                       |

Import and export. The workbook carries only the IDs (Item ID, Vendor
ID, Quote ID, Submittal ID + revision, Flowdown ID, Document ID, RFI ID,
Issue ID). On re-upload (9.5), bid_id comes from the workbook's hidden
identification sheet. A reference to an ID that does not exist in this
bid is an import error, never a new record.

### 9.3 Cost and quantity rules

- Takeoff quantity, waste and purchase-unit rounding are used as
  delivered; rounding is never applied twice. Supplier pack and
  minimum-order rounding happen at the quote level.

- Known subtotal vs Complete delivered cost: the latter only when every
  component (price, freight, tax, fees) is known or documented as
  zero/not applicable. Tax exemption is never assumed for a government
  project.

- One estimate-basis quote per included item; base, options, alternates
  and other-party responsibilities totaled separately.

- Buyout-versus-estimate variance by Item ID and work package; variances
  above the threshold are flagged to the Pricing Approver.

- Latest order date is back-scheduled only from documented or
  user-entered durations, otherwise Unknown.

### 9.4 Compliance screens

Triggered by contract clauses only, each recorded with clause, version,
applicability rationale, evidence and reviewer: domestic content (Buy
American vs BABA vs TAA, tracked separately from seller location),
prohibited sources (including FAR Section 889 and DFARS restrictions on
defense work), cybersecurity flowdown and recipient CMMC status where
CUI/FCI is shared, Davis-Bacon for site work, small-business
subcontracting plan and eSRS reporting, prompt payment, retainage and
Miller Act. Every clause number, threshold or day count is Not verified
until a user checks it on Acquisition.gov, SAM.gov or eCFR and records
the check.

*When the contract's clauses call for them, the screens also cover:
specialty-metals restrictions; counterfeit and suspect-counterfeit
electronic parts (detection, and sourcing from authorized sources);
export control (ITAR or EAR registration, licences, and foreign-person
access to technical data). Each is a regulatory_check, Not verified
until checked. The SVC-01, PUR-01 and PUR-02 prompt templates (10.2a)
extract these clauses.*

*Cybersecurity eligibility. Release inputs (4D.4 E) include
sprs_assessment_date and the CMMC detail per business unit (4D.3, 4D.4
E). T12 check 9 also fails when the solicitation requires a NIST SP
800-171 assessment or CMMC status and the recorded one is missing or
older than the solicitation allows. For a subcontract that will receive
CUI or FCI, the purchasing release checklist (9.8, check 6) requires the
sub's recorded CMMC status and assessment evidence. DFARS 252.204-7019
(current assessment for award consideration) and 252.204-7025 (CMMC
status as a condition of award) are seeded as suggested checks, Not
verified until checked on the bid date.*

*Subcontracting plan tracking. When a plan applies, its goals by
category are entered from the plan. A report compares them with
committed subcontract dollars by vendor size and socioeconomic status
(Vendors table), and any shortfall shows on the purchasing control
block. Test AT-P19.*

*Supply-chain orders. When the solicitation or contract includes the
FASCSA provision or clause, the offeror representation is a T1 row
(release check 21) and each package's items are screened in Purchasing.
As checked on 2026-11-26, FAR 52.204-29 and 52.204-30 require a search
of SAM.gov for "FASCSA order" and, during performance, a review at least
once every three months; both are seeded as regulatory_checks. Each
search is recorded with date, who searched and the result, and open
packages are re-checked at the interval the clause states, in the same
way as the SAM.gov exclusion re-check. 9.8 check 15 requires a search
within that interval. Test AT-P22.*

### 9.5 Edit preservation

Because users edit inside the program, the Agent Baseline is the stored
last AI-generated value per field. On Excel re-import, the program diffs
by header and permanent ID: user-changed fields become user-owned;
Keep/Exclude and Keep this quote lock records; a user edit that
conflicts with contract evidence keeps both values, logs an Exception
and sets HOLD or Conditional.

### 9.6 Aerospace quality and contract data deliverables

Basis: Extension – the source company's website and design choice (not
in source documents); see 2.1.

The service provider's aerospace and defense customers impose
deliverables that cost money and gate payment, so the Submittals sheet
has deliverable types beyond construction submittals:

- **CDRL items (DD 1423):** one Submittals record per data item, with
  frequency and distribution from the form; priced in the estimate as a
  deliverable.

- **First Article Inspection (AS9102 Forms 1–3):** flagged when a
  customer PO requires FAI; links to the parts affected; effort priced
  in the service quote.

- **Certificates and test reports:** certificate of conformance,
  cleanliness/particulate reports, pressure test records, valve
  recertification records, each linked to the Item ID and the customer
  requirement row in T1.

- **Customer quality flowdowns:** AS9100-related PO clauses extracted
  into Flowdowns alongside FAR/DFARS clauses, so they pass to the
  company's own suppliers and outside processors.

- **Acceptance evidence:** WAWF receiving report or customer receiving
  record attached before a line is marked CLOSED.

Submittal check (PUR-08; decided by the design owner on 2026-11-26; see
2.1). For one supplier submittal (product data, certificates, test
reports) attached to a submittal record, AI task PUR-08 compares the
submittal with the accepted PUR-01 requirements for its Item IDs and
proposes a matrix: each requirement with Met, Not met or Cannot tell,
the requirement's citation and the submittal page that supports the
answer. Cannot tell is the answer whenever the submittal does not show
the requirement. The Quality Reviewer or the buyer accepts each row; the
matrix is kept with the submittal, and the submittal's status still
changes only by a person's action (5.3). PUR-08 sends only that
supplier's submittal. Test AT-P29.

### 9.7 Vendor and subcontractor qualification

Basis: Extension – user-accepted (U), decided 2026-11-24, from the
Contracting and Bid-Flow Design Review, finding F-04 (not in source
documents); see 2.1.

*Qualification evidence for every vendor and subcontractor that a
package will use.*

Each vendor gets qualification records, each with an evidence file,
issue and expiry dates, and checked_by:

- insurance certificates and endorsements, checked against the
  contract's requirements;

- contractor licence for the trade and state;

- safety record, where the contract or company policy requires it;

- sub bid, performance and payment bonds, where required;

- financial capacity, where company policy requires it;

- quality approval, including the service provider's approved-supplier
  status for outside processors under its AS9100 system;

- affidavits that state law or the contract requires, for example a
  subcontractor's E-Verify affidavit where state law requires one;

- SAM.gov registration and exclusion (existing fields, 9.2a).

Which records a package needs comes from its T1 rows and a company
setting, "qualification requirements by package type". Missing evidence
is Not verified; an expired record fails. Expiry notices go to the buyer
at the 11.6 notification intervals. Test AT-P14.

### 9.8 Award record, release checklist and approval authority

Basis: Extension – user-accepted (U), decided 2026-11-24, from the
Contracting and Bid-Flow Design Review, finding F-03, F-10, F-13, F-14
and F-21 (not in source documents); see 2.1.

*What must be true before a PO or subcontract reaches READY FOR
AUTHORIZED RELEASE (5.3).*

Award record (one per PO or subcontract package): the basis (lowest
evaluated price, best value, delivery, mandatory seller or sole source);
the competing quotes from the Quotes slots; the price-reasonableness
method (competition, comparison with the ROM, estimate basis or history,
or cost analysis where cost data was obtained); and a sole-source
justification when there are fewer valid quotes than the package's
expected number. The buyer prepares it, and AI task PUR-06 may draft it.

Approval authority and separation of duties. Company threshold tiers
(4D.3) include a kind "PO or subcontract release". The approver must
hold the designation for the tier that covers the package value. The
buyer who prepared the award record cannot approve it, and the person
who releases a package cannot record receipt for it.

Release checklist, seeded per package. Each check must pass, or be
marked Not applicable with a reason, before READY FOR AUTHORIZED RELEASE
(gate G-15):

- 1\. Scope matches the award setup (7.12) and the scope assignment
  (7.4f).

- 2\. Award record approved.

- 3\. SAM.gov exclusion re-checked within the company's re-check window
  before release (a company setting with no default, as accepted on
  2026-11-24; Unknown until the company sets it).

- 4\. Vendor qualification current (9.7).

- 5\. Flowdowns listed, with recipient acceptance evidence attached.

- 6\. For a sub that will receive CUI or FCI: CMMC status and assessment
  evidence recorded (9.4).

- 7\. Submittal release conditions met for the package's items.

- 8\. Buyout variance reviewed; flagged variances approved by the
  Pricing Approver (9.3).

- 9\. Bonds and insurance received, where required.

- 10\. Cost or pricing data received and analysed, where the prime
  contract requires it (7.5b).

- 11\. Approver within authority.

- 12\. Consent to subcontract or advance notification obtained where the
  prime contract's subcontracts clause requires it for this package
  (PUR-02 extracts the clause and its triggers; the consent letter or
  notice is the evidence).

- 13\. The limitations-on-subcontracting share stays within the cap
  after this release (7.4f, gate G-18).

- 14\. Package terms reviewed: each material difference from the prime's
  terms approved by the Contracts Lead, and the payment terms consistent
  with the prime's payment clauses (9.8a).

- 15\. FASCSA search made within the interval the clause states, where
  it applies (9.4).

Open subcontracts are also re-checked in SAM.gov at the company's
re-check interval, and an exclusion found then follows the 9.2b vendor
rule. Tests: AT-P13, AT-P15 to AT-P18.

*Check 3 cannot pass until the company has set the SAM.gov re-check
window (4D.3); until then gate G-15 lists "company setting missing"
rather than failing silently. Tests AT-P21, AT-LOS2, AT-P23, AT-P24,
AT-P22, AT-P26.*

### 9.8a Package terms and payment terms

Basis: Extension – user-accepted (U), decided 2026-11-26, from the
Contracting Design Review of v9, finding DR-11, DR-12 (not in source
documents); see 2.1.

*The 7.4h contract-terms checklist is carried from the bid to every PO
and subcontract package, so terms pass back to back.*

Each package gets a package_terms record:

- **Form used:** company PO terms, company subcontract form, the
  supplier's own terms, or a form the customer requires.

- **Supplier exceptions:** each exception a supplier or subcontractor
  takes, with the clause, a summary, the decision (accepted or rejected)
  and who decided.

- **Back-to-back checklist:** the 7.4h items (liquidated damages;
  indemnity; warranty; insurance limits and endorsements; payment terms,
  including pay-when-paid or pay-if-paid; retainage; lien rights and
  notices; termination; dispute resolution; consequential-damages
  waiver), plus changes and schedule. Each item shows the prime's value
  (from 7.4h or the prime's T1 rows), the package's value and a result:
  Match, Different, Not applicable or Unknown.

- **Payment terms:** payment days, retainage and its release conditions,
  compared with the prime's payment clauses recorded as T1 rows (on
  federal work, the prompt-payment and small-business subcontractor
  payment clauses the contract includes, each a regulatory_check). A
  conflict is flagged.

AI task PUR-07 proposes the comparison with citations; the Contracts
Lead accepts it. A material item that is Different or Unknown needs a
Contracts Lead approval with a reason and a T9 risk row before 9.8 check
14 passes. The payment obligations are added to the ERP export (4B) with
the package and line IDs. Tests AT-P23, AT-P24.

### 9.9 After release: records and the boundary with the ERP

Basis: Extension – user-accepted (U), decided 2026-11-24, from the
Contracting and Bid-Flow Design Review, finding F-15 (not in source
documents); see 2.1.

*What BidSuite keeps after a package is released, and what stays in the
ERP.*

BidSuite keeps the purchasing record through closeout. The ERP keeps the
accounting: invoice matching and payment stay there, and the ERP export
(4B) carries package and line IDs so the ERP can match them. BidSuite
records:

- PO and subcontract change orders, as Changes with a new package
  revision, re-released through the 9.8 checklist;

- receiving and inspection evidence per line, extending the 9.6
  acceptance-evidence rule to all work;

- on prevailing-wage work, receipt of each subcontractor's weekly
  certified payroll (record, file, owner, status);

- lien waivers and releases, where the contract or state law calls for
  them;

- retainage held and released per subcontract, as Tracked values.

A package closes only when every line is closed, the final waiver or
release is on file where required, and the final certified payroll has
been received where required. Test: AT-E11.

*Certified payrolls are reviewed, not just received. Each weekly payroll
gets a review record: every worker's classification mapped to the
governing wage decision (7.4d); the rate and fringe at or above the
decision; apprentice or trainee entries only with the program evidence
the contract requires (a regulatory_check); and the payroll signed. A
failed line raises an Exception to the subcontractor with a due date,
and the Contracts Lead records whether payment is withheld. A package on
prevailing-wage work closes only when the final payroll is received and
reviewed. Test AT-E27.*

### 9.10 Supplier quality and performance

Basis: Extension – user-accepted (U), decided 2026-11-26, from the
Contracting Design Review of v9, finding DR-09 (not in source
documents); see 2.1.

*The quality loop between receiving, the supplier and the next
purchase.*

- **Quarantine:** a receiving line can be marked Quarantined;
  quarantined material cannot be issued or returned until it is
  dispositioned.

- **Nonconformance report (NCR):** package, line, Item ID, supplier,
  description, quantity, where it was found (receiving, in process or at
  the customer) and evidence. Disposition: Use as is, Rework, Repair,
  Return to supplier or Scrap, decided by a material review with a
  Quality Reviewer approval. Use as is and Repair also need the
  customer's or Government's approval where the contract requires it (a
  T1 row).

- **Suspect counterfeit parts:** quarantined, never returned to the
  supplier until decided, and handled and reported as the contract's
  counterfeit-part clauses and the company's AS9100 system require (each
  a regulatory_check).

- **Supplier corrective action request:** issued from an NCR with a due
  date, the supplier's response and a verification record.

- **Supplier rating:** calculated in code when a package closes: quality
  (NCRs against lines received), delivery (receipts against promised
  dates) and documentation (certificates and reports complete). A rating
  below the company threshold (Unknown until set) flags the vendor's
  qualification (9.7) for review.

The Quality Reviewer is a designation (4A). Tests AT-SQA1, AT-SQA2.

### 9.11 Purchasing-system criteria map

Basis: Extension – user-accepted (U), decided 2026-11-26, from the
Contracting Design Review of v9, finding DR-10 (not in source
documents); see 2.1.

*The company can show how BidSuite's purchasing records support a
purchasing-system review.*

As checked on 2026-11-26, DFARS 244.302 has the administrative
contracting officer decide whether a purchasing system review is needed
when a contractor's expected sales to the Government exceed \$50 million
in the next 12 months; the company's figure is Unknown. A prime that
holds the system clause may also expect comparable controls from its
subcontractors. The Contracts Lead enters each criterion of the system
clause (DFARS 252.244-7001(c)) with its citation and baseline; the
design does not restate them. Each criterion is mapped to the BidSuite
records and reports that support it, or to a company policy outside
BidSuite; a criterion with neither is listed as a gap with an owner.

A report pack for a date range collects award records with competition
and price-reasonableness basis, sole-source justifications, approvals
within authority, flowdowns with acceptance evidence, SAM.gov, FASCSA
and consent records, vendor qualifications, supplier ratings and NCRs.
Test AT-P28.

## 10. AI integration layer

All AI calls pass through one AiGateway that enforces the data-handling
gate, builds the prompt from the task's template, demands a JSON-schema
response, and logs the call; modules never call an AI service directly.
The gateway reaches AI services through **connectors** (10.0): an
Administrator connects one or more of the ten connector types: OpenAI,
Azure OpenAI, Anthropic Claude, Google Gemini, Groq, Meta, Hugging Face,
a local LM Studio or Ollama server, or any other service with an
OpenAI-compatible API. Service addresses, model names and features
(structured output, image input) change often; each must be confirmed
against the provider's documentation at build start and by **Test
connection** at setup: **Not verified** in this design until then.

*The FedRAMP, IL4/IL5 and authorization statements below come from
vendor publications, not from the source documents. They are Not
verified until the Compliance Officer confirms each, with a date.*

### 10.0 AI connectors

A connector is one configured route to one AI service and model.
Administrators add, test, enable, disable and remove connectors on the
Administrator's AI page; every change is written to the connector change
log. One enabled connector is the install's default; a bid may choose
any enabled connector its information category allows (5.5), and the
choice is recorded on the bid version.

| Field                  | Meaning                                                                                                                                                                                                                                                                                                                                                                                      |
|------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Name                   | Shown to users, for example "Claude for drafting" or "Local Llama (Ollama)"                                                                                                                                                                                                                                                                                                                  |
| Service                | One of the services in the table below                                                                                                                                                                                                                                                                                                                                                       |
| Model                  | Typed exactly as the provider lists it; this design never chooses a model                                                                                                                                                                                                                                                                                                                    |
| Base URL               | Pre-filled for cloud services; required for LM Studio, Ollama and Other OpenAI-compatible                                                                                                                                                                                                                                                                                                    |
| Key header             | Optional: send the key in a named header (for example api-key) instead of Authorization: Bearer                                                                                                                                                                                                                                                                                              |
| Key                    | Write-only; encrypted as in 10.1; optional for local servers                                                                                                                                                                                                                                                                                                                                 |
| Structured output mode | schema (the provider enforces the task's JSON schema), json (valid JSON only) or prompt (schema in the prompt only). The gateway validates the answer in every mode (10.4)                                                                                                                                                                                                                   |
| Image input            | Yes or No; tasks that send page images (TKO-01 to TKO-04) refuse a connector marked No                                                                                                                                                                                                                                                                                                       |
| Where data goes        | Cloud (the provider's service) or On premises (a host the company runs). Free text for the data location the provider states                                                                                                                                                                                                                                                                 |
| CUI/ITAR mark          | Enclave profile only: the connector is approved for CUI and export-controlled data. Needs a written basis (for example the service's authorization, data residency, U.S.-person support, contract terms, company approval reference) and a confirmation by a person with the Compliance Officer designation. The program records the statement; it cannot verify that a service is compliant |
| Monthly token budget   | Optional per connector, inside the install budget (10.5)                                                                                                                                                                                                                                                                                                                                     |
| Enabled, Default       | On or off; one default                                                                                                                                                                                                                                                                                                                                                                       |

**Services.** Request shapes below come from each provider's public
documentation, checked on 2026-11-26; each is Not verified for this
build until a Test connection succeeds. The standalone app has tested
OpenAI live; the other request shapes are unit-tested only.

| Service                          | Request (default base URL; authentication)                                                                                                                                                                                                                 | Structured output (default mode)                                                                                                   | Images                                         | Data                                                 |
|----------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------|------------------------------------------------|------------------------------------------------------|
| OpenAI                           | Official openai library, Responses API; API key                                                                                                                                                                                                            | schema: strict JSON schema                                                                                                         | Yes                                            | Cloud                                                |
| Azure OpenAI                     | Through the Other OpenAI-compatible path with the deployment's URL and key header api-key, or the openai library's Azure client; choice Not verified until build                                                                                           | schema                                                                                                                             | Model-dependent                                | Cloud (commercial or Azure Government)               |
| Anthropic Claude                 | POST https://api.anthropic.com/v1/messages; headers x-api-key and anthropic-version                                                                                                                                                                        | schema: JSON outputs (output_config.format) or one forced tool whose input schema is the task schema; which one is chosen at build | Yes (base64 image blocks)                      | Cloud                                                |
| Google Gemini                    | Native generateContent with header x-goog-api-key, or the OpenAI-compatible base https://generativelanguage.googleapis.com/v1beta/openai/ with a Bearer key                                                                                                | json (responseMimeType); schema mode Not verified                                                                                  | Yes                                            | Cloud                                                |
| Groq                             | OpenAI-compatible POST https://api.groq.com/openai/v1/chat/completions; Bearer key                                                                                                                                                                         | json (json_object); schema (json_schema) only on the models Groq lists                                                             | Vision models only; up to 5 images per request | Cloud                                                |
| Meta                             | OpenAI-compatible. Meta Model API: https://api.meta.ai/v1 (public preview). Llama API: https://api.llama.com/compat/v1 (launched as a limited preview; its documentation now redirects to Meta Model API, so its availability is Not verified). Bearer key | prompt until tested; Meta documents structured output                                                                              | Model-dependent                                | Cloud                                                |
| Hugging Face Inference Providers | OpenAI-compatible POST https://router.huggingface.co/v1/chat/completions; Bearer Hugging Face token; model as org/model or org/model:provider                                                                                                              | prompt; json_schema where the routed provider supports it                                                                          | Model-dependent                                | Cloud (the routed provider)                          |
| LM Studio (local)                | OpenAI-compatible http://\<host\>:1234/v1 (1234 is LM Studio's default port); key optional                                                                                                                                                                 | schema (response_format json_schema)                                                                                               | Model-dependent                                | On premises                                          |
| Ollama (local)                   | OpenAI-compatible http://\<host\>:11434/v1; key required by OpenAI clients but ignored by a local server                                                                                                                                                   | schema (response_format); Ollama's cloud service does not support structured outputs                                               | Model-dependent                                | On premises (local server) or Cloud (Ollama's cloud) |
| Other OpenAI-compatible          | Any base URL serving /chat/completions; Bearer key or a named key header                                                                                                                                                                                   | prompt                                                                                                                             | Model-dependent                                | Entered by the Administrator                         |

**Local servers.** LM Studio and Ollama run on a company computer, often
one with a GPU, and the worker container calls them over the network:
the base URL names that host, never localhost (inside the container,
localhost is the container itself). The host must be inside the same
boundary as the BidSuite server for any bid whose category is FCI or
above; on the Enclave profile it is added to the SSP asset inventory
like any other CUI asset. Running a model locally does not by itself
make a connector approved for CUI: the CUI/ITAR mark still needs its
basis and Compliance Officer confirmation. Locally run models carry
their own licences (for example the Llama licences), recorded in 11.5
item 7.

**Network.** The worker is the only container with outbound access,
limited to the hosts of enabled connectors (an allowlist the installer
writes and the AI page updates). Web pages never call an AI service.

**CUI and export-controlled bids.** On the Enclave profile, a bid tagged
CUI or export-controlled may use only a connector with the CUI/ITAR
mark; removing the mark later blocks AI on those bids until another
marked connector is chosen. On the Standard profile the mark does not
exist and such bids cannot be created (1A). With no marked connector, AI
is unavailable on those bids. Candidates for a marked connector, each to
be confirmed by the Compliance Officer before it is entered:

| Candidate                                             | What is published                                                                                                                                                                                                                                    | Open question                                                                                             |
|-------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------|
| Azure OpenAI in Azure Government                      | Approved within Azure Government's FedRAMP High authorization and the DoD IL4/IL5 provisional authorization (Microsoft); Microsoft verifies eligibility before granting access; fits an Enclave-profile company's Microsoft government-cloud tenancy | Which models are offered there today; Not verified until build                                            |
| OpenAI API Platform, FedRAMP environment              | OpenAI announced FedRAMP 20x Moderate authorization for ChatGPT Enterprise and API Platform on 27 April 2026, framed for U.S. agencies (OpenAI)                                                                                                      | Whether a contractor can use that environment, and whether a standard API key reaches it, is Not verified |
| A local LM Studio or Ollama server inside the enclave | Data stays on company hardware inside the boundary                                                                                                                                                                                                   | Whether the company's SSP accepts it, and the model licence terms; Not verified                           |

A standard commercial key for any cloud service is treated as unmarked.

### 10.1 Gateway contract

from dataclasses import dataclass  
from typing import Generic, TypeVar  
from pydantic import BaseModel  
  
T = TypeVar("T", bound=BaseModel)  
  
@dataclass(frozen=True)  
class AiTask:  
task_id: str \# e.g. "EST-05"  
system_prompt_id: str \# versioned prompt asset  
schema: type\[BaseModel\] \# JSON schema the response must match  
allows_web_search: bool  
max_category: "InfoCategory" \# highest information category the task
may receive  
  
@dataclass(frozen=True)  
class AiProposal(Generic\[T\]):  
payload: T  
citations: list\["Citation"\]  
model: str  
request_hash: str  
marker: Marker = Marker.NOT_VERIFIED \# until a person accepts it  
  
class AiGateway:  
def run(self, task: AiTask, bid, ai_input: "AiInput", user) -\>
AiProposal:  
"""Runs in the background worker. Raises DataGateError (most restrictive
of install policy, bid record and AI connector wins; 5.5) when the bid
has no data-approval  
record, an input exceeds task.max_category, or the install-time CUI/FCI
policy forbids it.  
Logs the call, validates the response against task.schema and recomputes
all arithmetic."""

*The gateway calls the connector's provider client. Every client offers
the same two calls, so tasks and templates never depend on the service:*

class ProviderClient(Protocol):

def complete(self, connector: "Connector", system: str, user_text: str,

images: list\[bytes\], schema_name: str, schema: dict) -\> str: ... \#
JSON text

def chat(self, connector: "Connector", system: str,

messages: list\[dict\]) -\> str: ... \# plain text (Ask AI, 10.6)

AiGateway.run also takes the connector chosen for the bid, refuses it
when the bid's category needs the CUI/ITAR mark it lacks or the task
needs images it does not accept, and records connector, service and
model on the AiProposal and in ai_call_log. Provider libraries never
retry by themselves (the openai library's automatic retries are switched
off); the only retry is the one in 10.4.

**Key storage:** the key of each connector is encrypted with a key held
in a root-only secret file on the host and stored in the settings table;
it is decrypted only inside the worker when a call is made, never shown
again in the browser (Administrators see the last four characters),
never written to logs, exports or backups in clear. **Rotate AI key** on
the Administrator's AI page or bidsuite rotate-ai-key --connector
\<name\> replaces one connector's key and runs a test call. A local
server that needs no key may have none.

### 10.2 Prompt assets

The three source prompts are shipped as versioned prompt assets and
split into task-scoped system prompts (for example EST-05 uses
Estimating §3 step 2 plus §4 rules; TKO-03 uses Takeoff §3 counting
rules). Each task prompt ends with the shared rules: use only supplied
documents; return Unknown or Not verified rather than guessing; cite
document ID and page for every value; never output approvals, signatures
or statuses. Prompt asset versions are recorded on every result.

### 10.2a Dynamic prompt templates for every AI call

Basis: Extension – user-directed, decided 2026-11-24 (not in source
documents); see 2.1.

*Applies to every AI call the program makes; no module sends a
hand-written or fixed prompt string.*

Every AI call is assembled from an in-code dynamic prompt template
written for that one function. There is one template per task ID (EST-01
to EST-24, TKO-01 to TKO-06, PUR-01 to PUR-08, SVC-01, CFG-01, CHAT-01
and CHAT-02; TKO-02 and TKO-03 are at template version 1.1, 8.4b).
Templates are versioned source files reviewed like code, not text that
users edit. The 10.2 prompt assets supply each template's rules; the
template supplies the structure and the bid-specific data.

Each template follows good prompt-design practice for its function:

- **Clear task:** one task per template, with the task stated plainly
  and the role the model plays;

- **Labelled context:** named slots for the bid data the task needs,
  each labelled with what it is and where it came from (document ID,
  page, record);

- **Source material:** the supplied documents or page images, each with
  its document ID, revision and page;

- **Rules:** the shared rules from 10.2 and the missing-inputs rule from
  4D.7, plus any rules specific to the task (for example the counting
  rules of Takeoff §3);

- **Output format:** the task's JSON schema, so the response can be
  validated (10.4);

- **Examples:** where a task benefits from an example, a short example
  built from synthetic fixtures only, never from a real bid.

**Filling the template.** At run time the gateway fills each slot from
data collected during bid processing: the bid record and routing
answers, company settings copied into the bid, the document register
(T2), takeoff and estimate records, RFIs and addenda. A slot with no
value is filled with the Unknown marker as 4D.7 requires ({"value":
null, "marker": "Unknown"}); it is never dropped, guessed or set to 0. A
slot that is a gate input and is Unknown stops the call and raises the
Missing Inputs entry instead. The data-handling gate (5.5) and the
task's max_category still decide what may be placed in any slot.

**Recording.** The template ID and version, and a hash of every filled
slot, are written to ai_call_log (10.5) with the result, so any proposal
can be traced to the exact prompt that produced it.

**Worked example: takeoff (TKO-03 symbol count).** The template for one
drawing sheet is filled with:

- the PDF page itself (vector page or rendered image, with crops for
  detail areas, 10.3);

- the sheet register entry: sheet number, title, discipline, revision,
  date, and vector or raster;

- scaling: the scale stated on the sheet, the scale-check result with
  its tolerance, and, when the check failed or the sheet is not to
  scale, the instruction that only written dimensions may be used;

- the legend, symbol keys and schedules already extracted by TKO-02 for
  that sheet;

- the specification sections that govern the items on the sheet, with
  document ID and page;

- every addendum, SF 30 amendment or revised sheet that affects the
  sheet, and the precedence order from the document register (T2);

- the takeoff intake answers (Takeoff §1), with any unanswered defaults
  marked as assumptions, and the open takeoff RFIs for the sheet.

The response must match the TKO-03 schema: proposed counts per legend
entry, each with its bounding boxes and citations, plus missing_inputs.
The estimator then accepts or corrects each count in the Review panel
(10.4).

**Testing.** Each template has a unit test that fills it from synthetic
fixtures and fails if any slot is left unfilled or any required rule is
missing. Template tests belong to block B28 (12.4).

*Templates do not depend on the service. The provider client (10.1)
places the task's schema where the connector's structured-output mode
needs it: enforced by the provider (schema), JSON only (json), or
written into the prompt (prompt).*

### 10.3 Inputs

- Text-layer PDFs: extracted text by page, chunked per section, with
  document ID and page kept on each chunk.

- Drawings and raster pages: rendered page images (and crops for detail
  areas) sent as image input.

- Large sets: processed package by package with a progress bar and
  resumable queue, which replaces the prompts' "continue" staging.

- Supplier quotes for one supplier are never placed in the same request
  as another supplier's pricing.

*Each input above is placed into a named slot of the task's prompt
template (10.2a); nothing is sent to the model outside a template.*

### 10.4 Output validation

1.  Response must parse against the task's JSON schema; on failure, one
    retry, then the task is marked failed with no partial data written.

2.  Every numeric value without a citation is converted to Not verified.

3.  Arithmetic in the response is ignored; the program recomputes all
    extensions and totals.

4.  Results appear in a Review panel side by side with the cited page;
    the user accepts, edits or rejects each row. Acceptance records who
    and when.

*Validation is the same whatever the connector's mode or service: an
answer wrapped in code fences or prose is reduced to its one JSON object
and then checked against the schema; nothing is trusted because a
provider says it enforced the schema. The takeoff checks in 8.4b run
after this. Test AT-AI3.*

### 10.5 Cost, limits and audit

- Per-project token budget and a pre-run estimate shown before large
  jobs.

- **When a budget runs out:** at 80% of the monthly budget (4B) or of a
  project's budget (80% is an accepted default, Appendix B PD-16,
  changeable on the Defaults page), BidSuite warns the user who starts a
  task and notifies the Administrators. At 100%, new AI tasks are
  refused with a message naming the budget that is used up; a job
  already running finishes the chunk in progress, then pauses and can be
  resumed (11.6). Manual work is not affected. Only an Administrator can
  raise a budget, with a reason and an audit entry. Built in block B27;
  test AT-E26; requested by the design owner on 2026-11-25 (origin U).

- ai_call_log stores task, connector, service, model, prompt version,
  input hashes, output, user and timestamp; raw documents are not
  duplicated into the log. Budgets count tokens for every connector,
  local ones included, and may also be set per connector.

- No enabled connector, or none the bid's category allows: every AI
  action is disabled with a tooltip; all manual entry, calculations, QA
  and exports still work.

### 10.6 Ask AI

Basis: Extension – user-directed (requested for the standalone app on
2026-11-25; carried into the suite 2026-11-26); see 2.1.

**Ask AI** (top bar) is a chat for any question about takeoff,
estimating, purchasing or the program, through task **CHAT-01** and its
template (10.2a).

1.  A conversation belongs to the user who started it; nobody else,
    Administrators included, sees it in a list. Conversations can be
    deleted by their owner (the call log keeps only hashes).

2.  A conversation uses the connector picked when it starts, else the
    linked bid's connector, else the default.

3.  Each message needs a tick. With an unmarked connector the tick says
    the message has no CUI, classified or export-controlled information;
    with a marked connector it says nothing is classified and any CUI or
    export-controlled content is approved to go to that connector.

4.  A conversation can be linked to a bid the user can open. Message by
    message, the user can choose to send that bid's summary as context:
    project data, packages, up to 200 active takeoff lines with their
    package, the line count per package, open RFIs, assumptions, and the
    QA label and blockers. This is allowed only when the data-handling
    gate clears AI for that bid and connector (5.5).

5.  The template tells the model not to invent facts and to answer
    Unknown or Not verified when it cannot confirm something. Every
    answer is labelled **Not verified** and changes no data; nothing in
    a chat answer can be accepted into a bid.

6.  Each call is logged in ai_call_log as task CHAT-01 with hashes of
    the prompt and history, not the text, and counts against the budgets
    (10.5). A failed call shows the provider's error, keeps the user's
    text in the box and stores nothing.

Test AT-AI5.

### 10.6a Help assistant

Basis: Extension – user-decided (U), decided by the design owner on
2026-11-26 (not in source documents); see 2.1.

The Help panel on every page has a Help assistant, AI task CHAT-02 with
its own template (10.2a), that answers questions about using BidSuite
from the in-program Help and glossary only.

- It sends only the person's question, the name of the page they are on,
  and the Help and glossary text. It sends no bid data, files or
  records, so it may use any enabled connector, including one without
  the CUI/ITAR mark, and it does not need a bid's data-approval record.

- The message tick of 10.6 item 3 still applies to the person's own
  typed text.

- Each answer names the Help topics it used and links to them; when the
  Help does not cover the question, the answer says so. Answers change
  no data.

- Calls are logged in ai_call_log as task CHAT-02 with hashes only,
  count against the budgets (10.5), and are not kept as conversations.
  With no enabled connector, Help works without the assistant.

Test AT-AI7.

### 10.7 AI evaluation kit

Basis: Extension – user-directed (built for the standalone app on
2026-11-25); see 2.1.

Before a connector is used on live bids, an Administrator grades it with
bidsuite manage ai_eval --connector "\<name\>". The kit runs TKO-01,
TKO-02, TKO-03 for every legend symbol, TKO-04 where easy-to-miss items
are planted, and four Ask AI questions on ten **synthetic** SAMPLE
drawings with known answers, through the normal gateway, then writes a
graded Markdown and JSON report to the Documents area of a SAMPLE
evaluation bid. A full run makes about 43 billed calls; --only,
--no-tko04 and --no-chat narrow it. It never runs on real drawings. Test
AT-T23.

| Sample | What it tests                                                                       |
|--------|-------------------------------------------------------------------------------------|
| S01    | One symbol type on a clean sheet                                                    |
| S02    | Look-alike tags V1 and V10 on the same shape                                        |
| S03    | Three symbol types; symbols drawn in the legend must not be counted; general notes  |
| S04    | Plumbing fixtures; keynotes that change scope (owner-furnished, existing, blocking) |
| S05    | Fixture schedule says 12, plan shows 10                                             |
| S06    | Not-to-scale riser diagram; testing note                                            |
| S07    | Metric 1:100 sheet, revision letter, sleeves and firestopping notes                 |
| S08    | Dense tabloid sheet: 30 untagged sprinkler heads, grid lines, clutter               |
| S09    | Scanned (raster) sheet with noise, no text layer                                    |
| S10    | 6 new valves plus 3 existing marked (E) and dashed; addendum note                   |

**Evidence from the standalone app (2026-11-25, OpenAI only).** The
final run with one model completed 43 of 43 calls; every graded item was
correct: title-block fields 70/70, legend tags 17/17, notes and keynotes
12/12, counts 17/17 (S10 left the existing valves out), marks within 1/2
inch 131/131, planted easy-to-miss items 11/11, Ask AI answers 4/4. An
earlier, smaller model got counts right but placed marks up to 120 pt
away and quoted its inputs as drawing text. These are clean
computer-drawn sheets, so the result does **not** show that any model
will do as well on real drawings; the other services in 10.0 have not
been evaluated.

## 11. Security, pages, testing and delivery

### 11.1 Security

- **Network:** the server sits inside the company network or CMMC
  enclave; only HTTPS (443) is exposed, port 80 redirects; remote staff
  reach it through the company VPN; an optional IP allow-list is set at
  install.

- **Transport and browser:** TLS by Caddy; HSTS; secure, HTTP-only
  session cookies; CSRF protection; a Content Security Policy using
  Django's built-in CSP support ([Django 6.0
  notes](https://docs.djangoproject.com/en/6.0/releases/6.0/)).

- **Access:** two roles and per-bid designations (4A); every page, API
  call and download checks the user's access to that bid;
  Administrators' bid views are read-only and logged.

- **Files:** uploads are malware-scanned, stored outside the web root
  and served only through a permission-checked download view; CUI-tagged
  files carry a marking banner.

- **Data at rest:** host disk encryption (Ubuntu 26.04 offers TPM-backed
  full-disk encryption,
  [Canonical](https://canonical.com/blog/2026/04/23/canonical-releases-ubuntu-26-04-lts-resolute-raccoon/));
  backups encrypted before they leave the host.

- **Audit:** change log, approval records, AI call log, download log and
  Administrator actions; exportable, not deletable by Administrators.

- **Supply chain:** signed release manifest and images, SBOM, refusal of
  end-of-life components (4.3).

- **CUI and FCI:** on an Enclave-profile instance the server is inside
  the company's CMMC Level 2 boundary and may store and process CUI and
  FCI. It must be added to the SSP asset inventory and boundary diagram
  as a CUI asset and inherit the enclave's controls (access, logging to
  the SIEM, endpoint protection, backups, patching). On a
  Standard-profile instance the installer sets "may AI receive FCI or
  CUI" to No, refuses to tag uploads or bids as CUI or FCI, and hides
  the CUI/ITAR mark on AI connectors; such data must not be stored on
  it. A cloud AI service is a separate external service: under DFARS
  252.204-7012 a cloud service that stores, processes or transmits
  covered defense information must meet the FedRAMP Moderate baseline or
  equivalent, so CUI-tagged bids may only call a connector that
  qualifies and carries the CUI/ITAR mark (10.0). This reading of DFARS
  252.204-7012 is not in the source documents and is Not verified; the
  Compliance Officer checks it on Acquisition.gov.

**Deployment (Generic Edition):** one instance per company. The source
design ran one instance per company, each in its own GCC High enclave
and configured identically (decided by the design owner, 2026-11-23);
that is the Enclave-profile pattern. Every instance has its own
database, files, Administrators, company settings and backups, and no
bid data is shared between instances. Each instance exports awarded
estimates, purchasing lines and vendors in the ERP format chosen at its
install.

**Sign-in:** Enclave profile: single sign-on (OpenID Connect) against
the enclave's identity provider. For a Microsoft Entra ID tenant in GCC
High, the installer asks for the cloud type and tenant and uses that
cloud's endpoints, which are separate from commercial Entra ID (exact
endpoints confirmed at build, Not verified here). Standard profile:
single sign-on through any OpenID Connect provider the company names
(for example commercial Entra ID), or local BidSuite accounts (4B). In
both profiles, department security groups (Estimating, Purchasing,
Quality, Project Management, Officers) map to BidSuite designations;
BidSuite Administrators are a separate, named group.

**Account controls on an Enclave-profile (CUI) instance** (enforced by
the installer when the profile is Enclave):

- **Multi-factor sign-in for everyone:** enforced by the tenant's
  sign-in policy for SSO users; BidSuite also checks the sign-in token
  for MFA where the tenant supplies that claim (mechanism **Not
  verified** until build) and refuses sign-in without it.

- **Break-glass accounts:** two local BidSuite Administrator accounts
  for use when SSO is down, each with its own authenticator-app MFA,
  credentials sealed under the enclave's emergency-access procedure;
  every use raises an alert and an audit entry.

- **Lifecycle from the tenant:** disabling a user in Entra ID ends their
  BidSuite access at next sign-in; BidSuite accounts are created on
  first sign-in from group membership, disabled (never deleted) when the
  user leaves the groups, and flagged after a set period without
  sign-in.

- **Sessions:** idle session lock and session end after times set at
  install to match the SSP; local break-glass accounts also get lockout
  after repeated failed sign-ins and passwords stored only as salted,
  iterated hashes.

- **Evidence:** sign-in, failed sign-in, break-glass use and
  account-change events go to the audit log and the enclave's log
  collector; a quarterly account-review report (active accounts, last
  sign-in, designations) is exportable for the SSP.

**Account controls on a Standard-profile instance:** multi-factor
sign-in for every Administrator (local accounts) or the provider's MFA
(SSO); the same session, lockout, audit and download rules as above; no
break-glass procedure is required, but two local Administrator accounts
are recommended (proposed default). Tests AT-G1 and AT-G5.

Which NIST SP 800-171 requirements these settings satisfy is for the SSP
author to map; the program records the configured values so they can be
cited as evidence.

### 11.2 Pages

| Area           | Pages                                                                                                                                                                                                                                                                               | Who                                |
|----------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|------------------------------------|
| Home           | My Bids, Approvals inbox, Notifications, Practice bids, Reports (management reports and schedules, 7.9b)                                                                                                                                                                            | Users; Reports for Bid Managers    |
| Bid            | Overview and status (with what changed), Routing, Compliance, Calendar, Estimate, Quotes, Risks, Bid Form, Package, Release, Documents, Sent messages, Reports, Closeout                                                                                                            | Bid team                           |
| Service quote  | Requirements, Process plan, Cost build-up, Trials, Quote letter, Documents                                                                                                                                                                                                          | Bid team                           |
| Takeoff        | Intake (with waste factors), Sheet register, Viewer and measure, Manual entry (form and grid), Legends, Specification sections, Sheet changes, AI review, Assemblies, Easy-to-miss checklist, Detail, Download / Upload takeoff workbook, Import review, Quote packages, QA, Export | Bid team                           |
| Purchasing     | Purchasing, Vendors, Quotes, Submittals, Flowdowns, Sources, Exceptions, Changes                                                                                                                                                                                                    | Bid team after award               |
| Library        | Master Library (read-only, Copy into bid), Form library                                                                                                                                                                                                                             | Users read; Administrators publish |
| Ask AI         | Conversations (private to each user), optional bid summary                                                                                                                                                                                                                          | Users                              |
| Help           | Page help, glossary, walkthroughs and the Help assistant (10.6a); the search box on every page (11.2a)                                                                                                                                                                              | Users                              |
| Administration | Users and designations, Company settings (including takeoff intake defaults), AI connectors and evaluation reports, Form mapper, Backups, Audit log, System and versions, Email                                                                                                     | Administrators                     |

Unknown cells show amber, Not verified cells a dotted outline; HOLD
reasons are one click from every bid page; human-only actions open a
confirm dialog that records the approver's designation and an evidence
file.

### 11.2a Interface standards

Basis: Extension – user-accepted (U), decided 2026-11-26 (not in source
documents); see 2.1.

The program is used by whole bid teams, not only by specialists. Every
page follows these rules; the proposed interface mock-up shows them.

- **One home page:** My Bids lists each open bid on one row with its
  name, bid type, due date and countdown in the bid's time zone, current
  step, status and the one next thing needed from the person signed in.
  Items waiting on that person come first.

- **Status in words first:** every status and gate result is shown in
  plain words with the official name in small type beside it (for
  example "On hold · 4 items" with HOLD). Every bid page lists its HOLD
  reasons at the top, each with its owner and one link to the place
  where it is cleared.

- **One map of the work:** the Bid Map shows steps 0 to 11 as one strip,
  and the open step's page starts with what is needed to finish it. A
  service quote shows its own shorter list of steps (7.11).

- **Plain labels:** field labels and buttons use plain words or a
  question; a form number, clause, field name or code appears only as
  secondary text beside the plain label. The same thing has the same
  name on every page, and Help holds a glossary.

- **Only what applies:** checks, screens, forms and fields that the bid
  type or the solicitation makes not applicable are collapsed into one
  group, "Not applicable to this bid (n)", at the end of the list, each
  with its reason. They are not deleted: one click opens the group, and
  the release record lists every N/A check with its reason. A
  requirement recorded in T1 from the solicitation is never placed in
  this group.

- **Only what the person can do:** an action the person's designation
  does not allow on this bid is shown disabled with the reason;
  human-only actions open the confirm dialog described above.

- **One main action per page:** each page has one primary button;
  wizards ask a few questions per screen, show where the person is, and
  offer Save and finish later. The bid-start wizard explains each
  routing question in plain words with an example and shows the derived
  bid type for the Contracts Lead to confirm.

- **AI kept apart:** AI results appear in the Review panel marked Not
  verified, and nothing changes the bid until a person accepts them.

- **Help on every page:** a Help link opens the help for that page.

- **Find anything:** a search box (Ctrl+K) on every page finds a bid,
  page, Item ID, RFI, supplier, document or form number and opens it.
  Results are permission-checked: a person sees only what they may open,
  and a CUI or export-controlled bid is found only by its team (7.9b).

- **What changed:** each bid shows what changed since the person last
  opened it (new addenda, accepted AI rows, approvals, comments, status
  changes and sent messages), read from the change log, each with a
  link.

- **How to clear a hold:** each HOLD reason also says in one sentence
  what will clear it; the sentence is written with its gate (4D.5).

- **Grids:** each person can save views (columns, filters, sort), and an
  Administrator can share views by designation. Header rows and the key
  column stay in view, a switch sets compact or comfortable spacing, and
  keyboard movement, copy and paste work as in a spreadsheet.

- **Autosave and undo:** forms and grids save drafts as the person works
  and show Saved. Undo reverses the person's own last ordinary edits in
  the session by writing a new logged change; nothing is removed from
  the logs. Approvals, status changes, sent messages and issued Item IDs
  cannot be undone this way.

- **Errors that say the fix:** a validation message sits next to the
  field and says in plain words what is wrong and what to enter, for
  example "Raw quantity must be a number above 0, or Unknown with an
  RFI".

- **Split view:** takeoff, quote leveling and compliance pages can show
  the document or drawing beside the grid.

- **Same layout on every page:** title and status, then HOLD reasons,
  then the one main action, then the content.

- **Visual system:** one typeface, a neutral palette with one accent
  colour, status shown by icon, word and colour together, and the same
  spacing everywhere. Each person chooses a light or a dark theme. The
  release record, reports and form previews have print layouts.

- **Notifications:** each person chooses how notifications arrive. The
  default is one daily digest; deadline notifications (11.6) and items
  waiting on that person are sent at once.

- **Accessibility:** as 11.6 states (WCAG 2.2 level AA, markers never
  shown by colour alone, keyboard use).

- **Practice bids:** any User can start a practice bid built from a
  SAMPLE bid of the example content pack (1A), which is available for
  practice even when the company did not load the pack into its library.
  A practice bid is marked PRACTICE on every page and file, cannot be
  submitted, released or used to send supplier messages, and is left out
  of reports, cost history and other people's notifications. AI on it
  follows the data-handling gate (5.5) like any other bid.

- **First-time tips:** the first three times a person opens a page, a
  short tip explains it, with Don't show again; tips are remembered per
  person.

- **Pages that teach when empty:** an empty page says what belongs
  there, why it matters and the one action that starts it.

- **Walkthroughs:** Help has a step-by-step walkthrough, run on a
  practice bid, for each main task: start a bid, take off a sheet, enter
  takeoff lines by hand, level quotes, send supplier invitations,
  release the bid and release a PO.

- **Usability measure:** after the bid-team task test (AT-UI4), each
  participant completes the System Usability Scale questionnaire. The
  scores are kept with the release; the target is Unknown until the
  company sets one.

Tests: AT-UI1 to AT-UI11.

### 11.3 Testing

| Test                                                 | Source                                  | Pass condition                                                                                                                                                                                                                                                                                                                                                                                                                                             |
|------------------------------------------------------|-----------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| AT-I1 One-command install                            | 4.2                                     | On a barebones install (4.2) of Ubuntu Server 26.04 LTS and of 24.04 LTS, with nothing added but Ubuntu's updates, the command ends with a healthy stack, sign-in page and seeded Master Library, and the install log lists every package the installer added                                                                                                                                                                                              |
| AT-I2 End-of-life refusal                            | 4.3                                     | A manifest listing a component past its supported-until date stops install and update                                                                                                                                                                                                                                                                                                                                                                      |
| AT-I3 Offline bundle                                 | 4.2                                     | On the same barebones install, the install succeeds with networking disabled                                                                                                                                                                                                                                                                                                                                                                               |
| AT-I4 Backup and restore                             | 4.4                                     | Restore on a second host reproduces bids, files and audit logs                                                                                                                                                                                                                                                                                                                                                                                             |
| AT-W1 Role separation                                | 4A                                      | Users cannot open Administration; Administrators cannot approve without a designation                                                                                                                                                                                                                                                                                                                                                                      |
| AT-W2 Download control                               | 4C                                      | A user outside a bid team receives 403 on that bid's files; the attempt is logged                                                                                                                                                                                                                                                                                                                                                                          |
| AT-W3 Template copy                                  | 4C                                      | Copying into a bid leaves the master unchanged and stamps the version                                                                                                                                                                                                                                                                                                                                                                                      |
| AT-W4 Upload scan                                    | 4C                                      | The standard anti-virus test file is rejected and logged                                                                                                                                                                                                                                                                                                                                                                                                   |
| AT-E1 Federal unit-price bid, amended wage decision  | A5 WT-1 (Product 4)                     | Wage modification reopens steps 3 and 6 (and 2 for the affected compliance rows) and clears the Pricing Approver approval; affected lines re-priced; HOLD until the Contracts Lead determination and re-approval are recorded; every line on the superseded wage decision is flagged                                                                                                                                                                       |
| AT-E2 Two-phase defense design-build                 | A5 WT-2 (Product 4)                     | Phase 1 and Phase 2 are separate bid versions; the Phase 1 package index has no price item; Phase 2 technical and price volumes are separate; with the bid tagged CUI and no CUI/ITAR-marked connector, every AI task is disabled even when a data-approval record exists (Product 4 WT-2;)                                                                                                                                                                |
| AT-E3 Commercial GMP, incomplete design              | A5 WT-3 (Product 4)                     | GMP = sum of five components; any Unknown component, unresolved scope without owner or allowance/exclusion, allowance total not equal to the GMP Allowances line, unstated contingency owner or missing design basis keeps HOLD                                                                                                                                                                                                                            |
| AT-F1 SF 1442 offer fill                             | 7.10                                    | Offeror fields match the approved bid; every SF 30 acknowledged; signature left blank                                                                                                                                                                                                                                                                                                                                                                      |
| AT-F2 Bid bond check                                 | 7.10, Appendix A check 6                | A bid guarantee below the amount computed from the solicitation's rule, or a rule left Unknown, blocks READY FOR AUTHORIZED SUBMISSION on any bid whose solicitation requires a bid guarantee (SF 24, AIA A310 or the owner's form); SF 24 principal and bid data match the final offer                                                                                                                                                                    |
| AT-F3 Form fill review                               | 7.10                                    | Every blank fillable field other than the signature, certification and bond-execution fields is listed with its bid field and stays a warning until it is filled or marked Not applicable with a reason                                                                                                                                                                                                                                                    |
| AT-S1 service quote                                  | 7.11                                    | An RFQ requiring FAI and oxygen cleaning yields T1 rows, an FAI deliverable and priced steps; missing spec stays Unknown                                                                                                                                                                                                                                                                                                                                   |
| AT-T1 Takeoff never-zero                             | 8                                       | Unmeasurable item exports "Unknown" + RFI, never 0                                                                                                                                                                                                                                                                                                                                                                                                         |
| AT-T2 Scale failure                                  | 8                                       | Scaled measuring disabled on a failed sheet                                                                                                                                                                                                                                                                                                                                                                                                                |
| AT-P1 Search_Mode                                    | 9                                       | Vendors list only never yields an outside-list quote                                                                                                                                                                                                                                                                                                                                                                                                       |
| AT-P2 Edit preservation                              | 9                                       | Workbook re-upload keeps user-changed fields and locked quotes                                                                                                                                                                                                                                                                                                                                                                                             |
| AT-P3 Search_Mode guard                              | 9.2a                                    | Blank or invalid Vendors!B2: no supplier search, Exception logged, existing research preserved, mode never broadened                                                                                                                                                                                                                                                                                                                                       |
| AT-P4 Single-seller restriction                      | 9.2a                                    | Contract permits one seller: Quote 1 reserved; Quotes 2–3 read Not applicable – contract source restriction                                                                                                                                                                                                                                                                                                                                                |
| AT-P5 Mandatory-seller HOLD                          | 9.2a                                    | Mandatory seller excluded in SAM.gov, outside the US constraint or absent from a strict list: stays in Quote 1, item HOLD, Exception logged                                                                                                                                                                                                                                                                                                                |
| AT-P6 Cross-bid reference rejected                   | 9.2b                                    | A Quote, citation or Exception that names an ID from another bid is rejected by the database and on workbook import                                                                                                                                                                                                                                                                                                                                        |
| AT-P7 RFI carried with original ID                   | 9.2b                                    | A takeoff RFI mapped into Exceptions keeps its original RFI ID. Answering the RFI flags the Exception for review but leaves it Open and leaves HOLD in place.                                                                                                                                                                                                                                                                                              |
| AT-P8 RFI reopened                                   | 9.2b                                    | Reopening an answered RFI reopens its closed Exceptions and re-evaluates HOLD on the linked records                                                                                                                                                                                                                                                                                                                                                        |
| AT-P9 Superseded source                              | 9.2b                                    | Superseding a document marks its citations stale and opens one "source superseded – recheck" Exception linked to the affected records. Nothing is re-pointed automatically.                                                                                                                                                                                                                                                                                |
| AT-P10 Quote revision keeps selection                | 9.2b                                    | Revising the selected quote archives the old record, keeps the selection, and shows it Not verified until the user chooses                                                                                                                                                                                                                                                                                                                                 |
| AT-P11 No deletes                                    | 9.2b                                    | Deleting a document, RFI, item, quote, submittal revision or vendor that is referenced is refused                                                                                                                                                                                                                                                                                                                                                          |
| AT-P12 Do-not-use vendor                             | 9.2b                                    | Setting the selected or mandatory vendor to Do not use puts the item on HOLD with an Exception and keeps the quote                                                                                                                                                                                                                                                                                                                                         |
| AT-SC1 Sub exclusion picked up                       | 7.4f                                    | An item excluded by the selected sub and not reassigned blocks step 6                                                                                                                                                                                                                                                                                                                                                                                      |
| AT-SC2 No double pricing                             | 7.4f                                    | An item with self-performed labor and a selected sub quote is flagged and blocks step 6 until split or explained                                                                                                                                                                                                                                                                                                                                           |
| AT-SC3 Every bid item covered                        | 7.4f                                    | A bid item with no priced line and no disclosed exclusion blocks READY                                                                                                                                                                                                                                                                                                                                                                                     |
| AT-SC4 Exclusions only where permitted               | 7.4f                                    | A solicitation that permits no exclusions fails release check 15 when one is disclosed                                                                                                                                                                                                                                                                                                                                                                     |
| AT-SC5 Out-of-scope disclosed                        | 7.4f, 8.4a                              | An easy-to-miss Out of scope answer appears on the exclusion list                                                                                                                                                                                                                                                                                                                                                                                          |
| AT-SC6 Service line has no contractor labor          | 7.4f, 8.6                               | A service cleaning or test line cannot carry contractor labor cost                                                                                                                                                                                                                                                                                                                                                                                         |
| AT-SC7 Carried to Purchasing                         | 7.4f, 9.1                               | Initial Build sets responsibility Subcontract and the package for sub-assigned items                                                                                                                                                                                                                                                                                                                                                                       |
| AT-SC8 Sample bids classified                        | 7.4f                                    | WT-1 to WT-3 fixtures have every scope item assigned                                                                                                                                                                                                                                                                                                                                                                                                       |
| AT-ROM1 No invented rates                            | 7.4g                                    | A ROM line without a rate source shows Unknown; the AI task cannot fill it                                                                                                                                                                                                                                                                                                                                                                                 |
| AT-ROM2 Formulas                                     | 7.4g                                    | ROM labor hours, labor cost and totals use the T5 formulas; a missing input gives Unknown                                                                                                                                                                                                                                                                                                                                                                  |
| AT-ROM3 Range                                        | 7.4g                                    | Low/likely/high come from the rate sources; an R2 range with fewer than two history records is Unknown                                                                                                                                                                                                                                                                                                                                                     |
| AT-ROM4 Quote flag                                   | 7.4g                                    | A quote below the ROM low is flagged possible missing scope; selecting it requires a reason                                                                                                                                                                                                                                                                                                                                                                |
| AT-ROM5 Plug gate                                    | 7.4g                                    | A plug needs the quote cutoff (or Bid Manager approval), a Pricing Approver record, a risk row and an open item                                                                                                                                                                                                                                                                                                                                            |
| AT-ROM6 Plug not a quote                             | 7.4g                                    | A plug never appears as a quotation; after award its evidence type is Budgetary estimate, with basis                                                                                                                                                                                                                                                                                                                                                       |
| AT-ROM7 Stale ROM                                    | 7.4g                                    | Changing a takeoff quantity marks the ROM stale and blocks its use as a plug until recomputed                                                                                                                                                                                                                                                                                                                                                              |
| AT-ROM8 Internal only                                | 7.4g                                    | ROM lines never appear in a buyer package, scope letter or release export                                                                                                                                                                                                                                                                                                                                                                                  |
| AT-ROM9 Release check 16                             | 7.4g                                    | A bid with an unapproved plug fails release check 16                                                                                                                                                                                                                                                                                                                                                                                                       |
| AT-X1 Item ID permanence                             | 6                                       | Any attempt to change an Item ID is rejected by the database                                                                                                                                                                                                                                                                                                                                                                                               |
| AT-X3 Item ID per bid                                | 6.2                                     | The same Item ID (for example 23-0001) is accepted on two different bids; a duplicate within one bid is rejected; a parent from another bid is rejected                                                                                                                                                                                                                                                                                                    |
| AT-S6 Bid-form reconciliation                        | 7.3, 7.7                                | Zero difference passes; an allowed-category difference with explanation and Pricing Approver approval passes; an unexplained, unapproved or Unknown difference fails                                                                                                                                                                                                                                                                                       |
| AT-V1 Bid versions and primes                        | 7.4                                     | A negotiated revision creates a new bid_version with its own status and approvals; two primes on one subcontract bid keep separate versions; a price-cut request cannot be decided without a Pricing Approver record                                                                                                                                                                                                                                       |
| AT-E4 Addendum rework                                | 7.3, A1, A3                             | An SF 30 addendum reopens steps 2, 4, 5 and 6 for the affected rows and clears their approvals and the Pricing Approver approval                                                                                                                                                                                                                                                                                                                           |
| AT-X2 Status evidence                                | 5.3                                     | SUBMITTED, RELEASED or AWARDED impossible without an uploaded evidence file; WITHDRAWN impossible without an Authorized Official approval record                                                                                                                                                                                                                                                                                                           |
| AT-T3 Hand takeoff round trip                        | 8.7                                     | Download, add rows, edit rows and delete a row in Excel, upload: new rows get permanent IDs, edits show in review, the deleted row is offered Keep or Mark superseded, change log records the file hash                                                                                                                                                                                                                                                    |
| AT-T4 Workbook validation                            | 8.7                                     | A blank or 0 quantity, a bad unit, an overwritten formula, or a workbook from another bid is caught; errors block import and return a highlighted copy                                                                                                                                                                                                                                                                                                     |
| AT-T5 Edit conflict                                  | 8.7                                     | A line changed in the program after download is shown beside the uploaded value and is not overwritten without the user's choice                                                                                                                                                                                                                                                                                                                           |
| AT-C1 Thresholds absent                              | 4D.5 G-1                                | No thresholds: a cost change gives materiality Unknown and the bid stays HOLD                                                                                                                                                                                                                                                                                                                                                                              |
| AT-C2 Role not assigned                              | 4D.5 G-2                                | Step 3 cannot be accepted with no Contracts Lead assigned                                                                                                                                                                                                                                                                                                                                                                                                  |
| AT-C3 Qualifications-only phase                      | 4D.5 G-3                                | A qualifications-only version reaches READY with no price; adding a price item fails                                                                                                                                                                                                                                                                                                                                                                       |
| AT-C4 Pricing inputs                                 | 4D.5 G-4, 7.5a                          | For each payment type, removing one required input keeps step 6 and price approval blocked                                                                                                                                                                                                                                                                                                                                                                 |
| AT-C5 Wage classification                            | 4D.5 G-5                                | An unmapped classification makes labor cost Unknown and step 6 fails                                                                                                                                                                                                                                                                                                                                                                                       |
| AT-C6 Regulatory check                               | 4D.5 G-6                                | One material Not verified T1 row blocks READY                                                                                                                                                                                                                                                                                                                                                                                                              |
| AT-C7 Release inputs                                 | 4D.5 G-7                                | Each T12 pre-loaded check fails when its input is missing                                                                                                                                                                                                                                                                                                                                                                                                  |
| AT-C8 Closeout deadlines                             | 4D.5 G-8                                | An unverified day count shows Not verified and notifies the owner and Contracts Lead                                                                                                                                                                                                                                                                                                                                                                       |
| AT-C9 Redaction                                      | 4D.5 G-9                                | A redacted upload without authorization is refused by the AI gateway                                                                                                                                                                                                                                                                                                                                                                                       |
| AT-C10 Company default change                        | 4D.5 G-10                               | Changing a rate card does not alter an open bid until refresh; refresh clears affected approvals                                                                                                                                                                                                                                                                                                                                                           |
| AT-C11 New bid version                               | 4D.5 G-11                               | A new version inherits pricing inputs but needs a new price approval                                                                                                                                                                                                                                                                                                                                                                                       |
| AT-E5 Step 5 start gate                              | 7.3b                                    | Step 5 cannot start before a scope map exists                                                                                                                                                                                                                                                                                                                                                                                                              |
| AT-E6 Price approval gate                            | 7.3b                                    | The Pricing Approver cannot approve before steps 2–6 are accepted and a Second Reviewer record exists                                                                                                                                                                                                                                                                                                                                                      |
| AT-E7 Step 7 failure                                 | 7.3b                                    | A step 7 failure reopens steps 4–6 and clears their approvals                                                                                                                                                                                                                                                                                                                                                                                              |
| AT-E8 JOC book edition                               | 7.5a                                    | A JOC line priced against an unverified book edition keeps HOLD                                                                                                                                                                                                                                                                                                                                                                                            |
| AT-E9 T&M ceiling                                    | 7.5a                                    | A T&M estimate above its ceiling raises a Pricing Approver finding                                                                                                                                                                                                                                                                                                                                                                                         |
| AT-E10 Wage classification                           | 7.4d                                    | A line with a classification not in the governing decision shows labor cost Unknown                                                                                                                                                                                                                                                                                                                                                                        |
| AT-A1 Award setup                                    | 7.12                                    | Initial Build cannot start until the award setup is accepted; an unapproved difference between the award and the submitted version keeps it open                                                                                                                                                                                                                                                                                                           |
| AT-A2 Purchasing for every award                     | 9.1                                     | A commercial award starts Purchasing; federal-only screens read Not applicable with a reason                                                                                                                                                                                                                                                                                                                                                               |
| AT-E11 Bid to released PO                            | 7.12, 9.8, 9.9                          | WT-1 runs intake, release, AWARDED, award setup, Initial Build and sourcing, and one PO is released with issuance evidence                                                                                                                                                                                                                                                                                                                                 |
| AT-E12 Preliminary scope map                         | 7.3b                                    | Step 5 starts from a step 2 preliminary scope map; a new package revision flags quotes against the old revision                                                                                                                                                                                                                                                                                                                                            |
| AT-E13 Late-addendum escalation                      | 7.3                                     | An addendum inside the late-change window creates a Bid Manager decision; the re-review covers only the reopened rows                                                                                                                                                                                                                                                                                                                                      |
| AT-C12 Regulation baseline                           | 4D.4 D                                  | A regulatory check with no baseline stays Not verified                                                                                                                                                                                                                                                                                                                                                                                                     |
| AT-C13 Thresholds before production                  | 4D.3                                    | Production mode cannot be switched on while any business unit lacks threshold tiers                                                                                                                                                                                                                                                                                                                                                                        |
| AT-C14 Bid labor rates                               | 4D.3                                    | A new bid copies the company rates; a rate changed on the bid changes that bid only, shows the company value beside it, and keeps the bid value through a refresh                                                                                                                                                                                                                                                                                          |
| AT-E14 Copy resets progress                          | 7.3c                                    | A bid copied from a SUBMITTED or AWARDED bid starts at step 0, HOLD, with no approvals, every gate re-evaluated, and no AI call or upload until its own data-handling approval                                                                                                                                                                                                                                                                             |
| AT-E15 What is copied                                | 7.3c                                    | Selected groups copy as Not verified with provenance CopiedFromBid; documents, T1–T3, quantities, quotes, prices, wage decisions and approvals never copy; the source bid is unchanged                                                                                                                                                                                                                                                                     |
| AT-E16 Copy keeps markings                           | 7.3c                                    | A copy cannot lower information categories while copied records carry FCI, CUI or export markings, and needs access to the source bid                                                                                                                                                                                                                                                                                                                      |
| AT-E17 Bid Raw Data export                           | 7.9a                                    | The export has every sheet listed in 7.9a with the bid's current values and markers; Unknown is not zero; signature fields are blank; the download is logged; CUI bids carry the banner                                                                                                                                                                                                                                                                    |
| AT-E18 My Bids                                       | 7.9                                     | My Bids shows each open bid's status with its HOLD reasons, the due-date countdown in the bid's time zone, the current step and each open material item with its owner, deadline and effect                                                                                                                                                                                                                                                                |
| AT-E19 Approvals inbox                               | 7.9, 11.2                               | An item appears only for a user who holds its designation; approving records the person's name, designation, date and an evidence file                                                                                                                                                                                                                                                                                                                     |
| AT-E20 Deadline notifications                        | 11.6                                    | A T3 calendar event notifies its owner at lead_days before, 24 hours before and 1 hour before, in the bid's time zone, in-app, and by email when SMTP is set                                                                                                                                                                                                                                                                                               |
| AT-E21 Documents page                                | 7.9, 4C                                 | Every upload and output is listed with its version and date and downloads singly or as one zip; each download is permission-checked and logged; CUI-tagged files carry the marking banner                                                                                                                                                                                                                                                                  |
| AT-E22 Outputs per bid version                       | 7.9                                     | Each output listed under Outputs in 7.9 is generated for one bid version and records that version                                                                                                                                                                                                                                                                                                                                                          |
| AT-E23 Closeout records                              | 4D.4 F                                  | A validity extension is refused unless its approver holds an authorized designation; a lesson without an owner is refused; recording the result with a closeout deadline that has no regulatory_check shows that day count Not verified                                                                                                                                                                                                                    |
| AT-E24 CFG-01 company setup draft                    | 7.2                                     | CFG-01 sends only company settings fields; its proposals change nothing until the Administrator accepts each; a blank field stays Unknown                                                                                                                                                                                                                                                                                                                  |
| AT-E25 AI tasks start only on a user action          | 7.8                                     | No AI call runs without a recorded user action; a new addendum shows an offer to run EST-13 but makes no AI call                                                                                                                                                                                                                                                                                                                                           |
| AT-E26 AI budget reached                             | 10.5                                    | At 80% a warning shows; at 100% a new task is refused and a running job pauses after its current chunk; only an Administrator can raise the budget, with an audit entry                                                                                                                                                                                                                                                                                    |
| AT-CP1 Cost-proposal elements                        | 7.5b                                    | A cost proposal with an Unknown indirect rate or rate source stays on HOLD                                                                                                                                                                                                                                                                                                                                                                                 |
| AT-CP2 Data certification                            | 7.5b                                    | When the regulatory check says certified data is required, release fails without a data-currency date and the Authorized Official's certificate record                                                                                                                                                                                                                                                                                                     |
| AT-ST1 State prevailing wage                         | 7.4h                                    | A state-issued wage determination can govern; its applicability stays Not verified until a regulatory check exists                                                                                                                                                                                                                                                                                                                                         |
| AT-ST2 Participation goals                           | 7.4h                                    | Commitments below the goal with no good-faith-effort record fail release check 18                                                                                                                                                                                                                                                                                                                                                                          |
| AT-ST3 Contract-terms checklist                      | 7.4h                                    | An unanswered material contract-terms item keeps step 3 open on non-federal work                                                                                                                                                                                                                                                                                                                                                                           |
| AT-E28 Bid type                                      | 4D.4 A, 7.3                             | The bid type is derived from the routing (Defense when the buyer or the prime's customer is the Department of Defense or a defense agency, or DFARS clauses are incorporated; otherwise Federal, State and local or Commercial from funding_source); the Contracts Lead confirms it at step 1; a change from the derived value needs a reason; a change reopens step 3 and re-evaluates the release checks; a T1 requirement applies whatever the bid type |
| AT-E29 State public bid, end to end                  | 7.4h, 7.12, 9.1                         | A SAMPLE state public works bid with a state wage determination, a state certification, a participation goal and an owner bid-bond form runs from intake to release, AWARDED, award setup with the contract's bond forms, and Initial Build; release checks 6 and 18 and the contract-terms checklist are evaluated; checks 7 to 9 show N/A with reasons                                                                                                   |
| AT-E30 Defense subcontract                           | 4D.4 A, 4D.4 E, 9.4, 7.11               | A SAMPLE service quote to a defense prime (funding_source FederalSubcontract, DFARS clauses in the prime's RFQ) gets bid type Defense; the CMMC release inputs and the T12-S CMMC item apply; the prime's flowdowns become T1 rows and, at award, reach the Flowdowns sheet in Purchasing                                                                                                                                                                  |
| AT-E31 Wage determination read                       | 7.8, 7.4d                               | EST-18 proposes classifications, base rates and fringes, each citing its page; nothing enters wage_rate until the Contracts Lead accepts each row; the program, not the model, computes totals; gate G-5 still decides which determination governs                                                                                                                                                                                                         |
| AT-E32 RFI draft                                     | 7.8, T8                                 | EST-19 drafts an RFI only from a recorded conflict, Unknown or missing input, cites its documents, and creates no RFI until the Estimator or Bid Coordinator accepts it                                                                                                                                                                                                                                                                                    |
| AT-E33 Meeting notes                                 | 7.8                                     | EST-20 proposes RFIs, assumptions, calendar events and compliance rows from uploaded notes, each citing the notes; each enters the bid only when the Bid Coordinator accepts it                                                                                                                                                                                                                                                                            |
| AT-E34 Cost codes                                    | 7.8                                     | EST-21 proposes only codes from the bid's cost-code list; a code outside the list fails the schema check; a line it cannot match stays Unknown                                                                                                                                                                                                                                                                                                             |
| AT-E35 Qualifications draft                          | 7.8                                     | Every EST-22 item cites an accepted assumption, exclusion, RFI or scope-map record; an item with no record is rejected; the draft changes nothing until the Bid Manager accepts it                                                                                                                                                                                                                                                                         |
| AT-E36 Supplier message sending                      | 7.9c                                    | No message is sent until an estimator on the bid team presses Send; each message goes to one supplier; every sent or scheduled message is stored with its bid, with hashed attachments, and the invitation is updated; a reminder stops when the invitation is marked responded or declined; without SMTP, Send is disabled                                                                                                                                |
| AT-E37 Supplier message content                      | 7.9c, 5.6                               | A message holding another supplier's price, quote number or name from the bid is refused; a CUI or Export-controlled file cannot be attached; an FCI file needs the Contracts Lead's allowance; on a CUI or Export-controlled bid, Send needs the no-CUI tick                                                                                                                                                                                              |
| AT-E38 Debrief summary                               | 7.8, 4D.4 F                             | Every EST-24 lesson cites the debrief, the award document or the variance report; nothing enters the lessons until the Bid Manager accepts it                                                                                                                                                                                                                                                                                                              |
| AT-E39 Addendum and duplicate detection              | 7.8a                                    | An identical file is shown as a duplicate and not registered twice; a file naming an addendum, amendment or SF 30, or a new revision of a registered document, is proposed as such and offers EST-13; nothing is registered until the Bid Coordinator confirms                                                                                                                                                                                             |
| AT-E40 Quote validity                                | 7.8a                                    | A quote that expires before the bid's due date or before the end of the validity period is flagged and notifies the estimator at the 11.6 intervals; a quote with no Expiration shows Unknown                                                                                                                                                                                                                                                              |
| AT-R4 Independent price                              | 5.6                                     | Release check 17 fails without the Authorized Official's record                                                                                                                                                                                                                                                                                                                                                                                            |
| AT-SQ1 Service-quote release                         | 7.11                                    | A service quote above the threshold cannot generate its quote letter without a second review by someone other than the preparer                                                                                                                                                                                                                                                                                                                            |
| AT-ROM10 Estimate class shown                        | 7.4g                                    | Outputs show the mapped estimate class; with no mapping set the class reads Unknown                                                                                                                                                                                                                                                                                                                                                                        |
| AT-P13 Release checklist                             | 9.8                                     | One failed check keeps a package from READY FOR AUTHORIZED RELEASE                                                                                                                                                                                                                                                                                                                                                                                         |
| AT-P14 Qualification expiry                          | 9.7                                     | An expired insurance certificate fails release check 4                                                                                                                                                                                                                                                                                                                                                                                                     |
| AT-P15 Award record                                  | 9.8                                     | Fewer valid quotes than expected and no sole-source justification fail release check 2                                                                                                                                                                                                                                                                                                                                                                     |
| AT-P16 Authority and separation                      | 9.8                                     | A buyer approving their own award record, or an approver below the package's tier, is refused                                                                                                                                                                                                                                                                                                                                                              |
| AT-P17 SAM.gov re-check                              | 9.8                                     | An exclusion check older than the re-check window fails release check 3                                                                                                                                                                                                                                                                                                                                                                                    |
| AT-P18 CUI subcontract                               | 9.8                                     | A sub that will receive CUI with no recorded CMMC status fails release check 6                                                                                                                                                                                                                                                                                                                                                                             |
| AT-P19 Subcontracting plan                           | 9.4                                     | Plan goals are compared with committed dollars by category; a shortfall shows on the control block                                                                                                                                                                                                                                                                                                                                                         |
| AT-P20 Purchasing extraction tasks                   | 9.1                                     | PUR-01 to PUR-04 results land only on their own records (item requirements, Flowdowns, Submittals, Sources and Exceptions), each Not verified with citations, and change nothing until accepted                                                                                                                                                                                                                                                            |
| AT-R1 Submission snapshot                            | 7.4e                                    | A submission snapshot cannot be modified or purged                                                                                                                                                                                                                                                                                                                                                                                                         |
| AT-R2 Independent review                             | 7.4e                                    | A review record by the preparer is rejected                                                                                                                                                                                                                                                                                                                                                                                                                |
| AT-R3 Per-duration markup                            | 7.4e                                    | A T6 Per-Duration line follows the activity-schedule duration and is Unknown when the duration is Unknown                                                                                                                                                                                                                                                                                                                                                  |
| AT-T6 Easy-to-miss gate                              | 8.4a                                    | An unanswered category keeps the workbook at DRAFT with the blocker listed                                                                                                                                                                                                                                                                                                                                                                                 |
| AT-T7 Keynote disposition                            | 8.4a                                    | A keynote with no disposition fails the legend check                                                                                                                                                                                                                                                                                                                                                                                                       |
| AT-T8 Revision reset                                 | 8.4a                                    | A revised sheet resets that package's answers to ReReview and the label to DRAFT                                                                                                                                                                                                                                                                                                                                                                           |
| AT-T9 Hand workbook                                  | 8.4a                                    | An OutOfScope row with no reason is rejected; the workbook keeps seven sheets                                                                                                                                                                                                                                                                                                                                                                              |
| AT-T10 AI proposal-only                              | 8.4a                                    | A TKO-04 proposal changes nothing until accepted                                                                                                                                                                                                                                                                                                                                                                                                           |
| AT-Q1 Qualifications-only READY                      | 7.3a                                    | A Prequalification version reaches READY with Unknown estimate lines                                                                                                                                                                                                                                                                                                                                                                                       |
| AT-Q2 No price item                                  | 7.3a                                    | Adding a price item where price is not required is rejected                                                                                                                                                                                                                                                                                                                                                                                                |
| AT-Q3 Unsupported claim                              | 7.3a                                    | A qualification claim with no evidence keeps HOLD (T12 check 14)                                                                                                                                                                                                                                                                                                                                                                                           |
| AT-Q4 Phase confirmation                             | 7.3a                                    | Step 2 cannot be accepted until a T1 row confirms whether price is required                                                                                                                                                                                                                                                                                                                                                                                |
| AT-Q5 Carry forward                                  | 7.3a                                    | Start next phase copies draft pricing, not approvals, and re-enables T12 check 5                                                                                                                                                                                                                                                                                                                                                                           |
| AT-Q6 Not short-listed                               | 7.3a                                    | A written notice of non-selection moves the version to NOT AWARDED                                                                                                                                                                                                                                                                                                                                                                                         |
| AT-G1 Security profile (Generic Edition)             | 1A, 11.1, 4B                            | A Standard-profile install refuses to tag a bid or upload as CUI or FCI and has no AI connector with the CUI/ITAR mark; an Enclave-profile install refuses to finish until the 11.1 account controls are set                                                                                                                                                                                                                                               |
| AT-G2 Work types (Generic Edition)                   | 1A, 4B                                  | With only one work type on, the bid-start wizard offers only that path and the other path's templates, AI tasks and forms are hidden; turning it on later needs an Administrator and leaves an audit entry                                                                                                                                                                                                                                                 |
| AT-G3 Business units from settings (Generic Edition) | 1A, 4B, 4D.3                            | Units, locations and Item ID prefixes entered at install appear in every business_unit list; a unit code not in company settings is refused                                                                                                                                                                                                                                                                                                                |
| AT-G4 Example content pack (Generic Edition)         | 1A, 4C                                  | Skipping the pack leaves no example items; loading it adds the example catalog, assemblies, units and sample bids, each labelled EXAMPLE                                                                                                                                                                                                                                                                                                                   |
| AT-G5 Standard-profile sign-in (Generic Edition)     | 1A, 11.1                                | Sign-in works through a configured OpenID Connect provider and through local accounts; an Administrator cannot sign in without MFA                                                                                                                                                                                                                                                                                                                         |
| AT-T11 Intake defaults                               | 8.1, 8.3b                               | An unanswered question with a company default is written to Assumptions by Use defaults for the rest; with no default and no answer, intake cannot be completed                                                                                                                                                                                                                                                                                            |
| AT-T12 Waste factors                                 | 8.3b                                    | A new line with a blank waste takes the most specific table row; Fill blank waste leaves a typed waste unchanged                                                                                                                                                                                                                                                                                                                                           |
| AT-T13 Metric bid                                    | 8.2                                     | Lengths, areas and volumes are measured in m, m² and m³; a written dimension in mm checks the scale; M, M2, M3, KG and TONNE are allowed units                                                                                                                                                                                                                                                                                                             |
| AT-T14 Not-to-scale detection                        | 8.1                                     | "NTS = NOT TO SCALE" in an abbreviation list and "PLANTS" do not mark a sheet not to scale; a note "NTS" does and locks the scaled tools                                                                                                                                                                                                                                                                                                                   |
| AT-T15 Schedule cross-check                          | 8.3                                     | A sheet with a schedule title and no schedule rows fails; a count difference fails until an RFI names the tag, then warns; a row marked Out of scope with a reason is listed as not counted                                                                                                                                                                                                                                                                |
| AT-T16 Cross-sheet legend                            | 8.1                                     | A legend row on M-001 is offered on a plan sheet as "(legend on M-001)"; a tag with a legend row and a schedule row appears once                                                                                                                                                                                                                                                                                                                           |
| AT-T17 Package choice                                | 8.1                                     | On a bid with two packages, accepting an AI count with no package chosen is refused                                                                                                                                                                                                                                                                                                                                                                        |
| AT-T18 Deductions and typical copies                 | 8.3a                                    | An area with one opening stores both outlines and the net quantity; three typical copies get three new Item IDs marked typical of the original                                                                                                                                                                                                                                                                                                             |
| AT-T19 Double-count check                            | 8.3a                                    | Two count marks on one spot, one shape measured twice, or two identical lines in the same or in different packages give a QA warning                                                                                                                                                                                                                                                                                                                       |
| AT-T20 Citation and repeat flags                     | 8.4b                                    | Cited text that is not on a vector page is flagged; a TKO-02 row repeating a recorded RFI is flagged; neither is accepted automatically                                                                                                                                                                                                                                                                                                                    |
| AT-T21 Count position check                          | 8.4b                                    | A TKO-03 mark more than 1/2 inch from its tag is flagged; the check is skipped when tags are not printed beside every symbol and on raster sheets; items marked (E) are left out by template 1.1                                                                                                                                                                                                                                                           |
| AT-T22 Text-layer tag count                          | 8.3a                                    | Searching V1 finds V1 but not V10; the result enters AI review as a proposal and changes nothing until accepted                                                                                                                                                                                                                                                                                                                                            |
| AT-T23 Evaluation kit                                | 10.7                                    | With a fake client, a run on the SAMPLE drawings writes a graded report; the command refuses to run for a User and never opens a non-SAMPLE bid                                                                                                                                                                                                                                                                                                            |
| AT-T24 Standalone workbook import                    | 8.7                                     | A workbook from the standalone app needs the target bid confirmed; every row gets a new BidSuite Item ID and keeps its original ID as the source reference                                                                                                                                                                                                                                                                                                 |
| AT-T25 Manual entry                                  | 8.7a                                    | A manual line saved from the form or the grid gets a permanent Item ID and appears in Takeoff Detail, QA and the workbook; a Scaled line is refused unless its sheet passed the scale check; a missing quantity is accepted only as Unknown with an RFI                                                                                                                                                                                                    |
| AT-T26 Dimension calculator                          | 8.7a                                    | Feet-and-inch, decimal-foot and metric expressions give the right quantity with Decimal arithmetic; a volume converts to CY or m³; the expression is stored and worked out again on save; an unreadable expression is refused; an Unknown dimension makes the quantity Unknown                                                                                                                                                                             |
| AT-T27 Manual source and grid                        | 8.7a                                    | A manual line with neither a sheet nor another document and reason is refused; a line with no drawing sheet is capped at Medium confidence; on the grid, rows with errors stay marked and unsaved while correct rows save                                                                                                                                                                                                                                  |
| AT-T28 Specification sections                        | 8.3c                                    | TKO-05 section rows each cite their page and enter the register only when the Estimator accepts them; the specification slot of TKO-03 and TKO-04 is filled from accepted sections and is Unknown otherwise                                                                                                                                                                                                                                                |
| AT-T29 Sheet change list                             | 8.3c                                    | On a vector sheet the text comparison lists added, removed and changed text without AI; TKO-06 rows cite locations on the new sheet; on a raster sheet the list is marked image only; lines on the revised sheet stay flagged for re-measure                                                                                                                                                                                                               |
| AT-AI1 Provider request shapes                       | 10.0                                    | With the network replaced, each service sends the documented request (URL, authentication header, image part and structured-output field) and the key never appears in a log                                                                                                                                                                                                                                                                               |
| AT-AI2 CUI/ITAR mark and approval staleness          | 10.0, 5.5                               | A CUI bid cannot use an unmarked connector; removing a mark blocks AI on such bids; changing the bid's connector makes the data approval stale; the Standard profile shows no mark                                                                                                                                                                                                                                                                         |
| AT-AI3 Validation and retries                        | 10.4                                    | An answer in code fences is parsed; an answer that fails the schema is retried once, then the task fails with nothing written; provider libraries make no retries of their own                                                                                                                                                                                                                                                                             |
| AT-AI4 Local connector                               | 10.0                                    | An LM Studio or Ollama connector with a host base URL and no key passes Test connection with a fake server; a base URL of localhost is refused with an explanation                                                                                                                                                                                                                                                                                         |
| AT-AI5 Ask AI                                        | 10.6                                    | A message without the tick is refused; the bid summary is sent only when the gate clears; answers are labelled Not verified and change no data; another user cannot see the conversation; the call log holds hashes only                                                                                                                                                                                                                                   |
| AT-AI6 Default and per-bid connector                 | 10.0                                    | A bid with no connector chosen uses the default; a TKO task refuses a connector marked No for image input; every connector change is in the connector change log                                                                                                                                                                                                                                                                                           |
| AT-AI7 Help assistant                                | 10.6a                                   | CHAT-02 sends only the question, the page name and the Help text; it works with any enabled connector and needs no data-approval record; each answer names its Help topics; nothing is stored but the hashed call log                                                                                                                                                                                                                                      |
| AT-SB1 Set-aside eligibility                         | 4D.3, 4D.4 A, G-17                      | A set-aside bid with the company's size status for its NAICS Unknown, or a needed certification expired, cannot reach READY; recording a current status and certification clears release check 19                                                                                                                                                                                                                                                          |
| AT-SB2 Subcontracting plan                           | 4D.4 A, T11                             | With subcontracting_plan_required = Yes and no plan in T11, release check 20 fails; at award the plan's goals appear in the subcontracting-plan report                                                                                                                                                                                                                                                                                                     |
| AT-LOS1 Limitations on subcontracting at bid         | 7.4f, G-18                              | A services bid whose selected quotes to non-similarly-situated subcontractors exceed the recorded cap, or with a performer's status Unknown, cannot accept step 6; a cap that is Not verified also holds                                                                                                                                                                                                                                                   |
| AT-LOS2 Limitations on subcontracting at release     | 9.8 check 13                            | Releasing a package that would take the committed share over the cap fails check 13; the control block shows the share against the cap                                                                                                                                                                                                                                                                                                                     |
| AT-TM1 Teaming record                                | 7.14                                    | A partner's workshare from its teaming record enters the LOS share; an agreement that expires while the bid is open is flagged on the bid                                                                                                                                                                                                                                                                                                                  |
| AT-NP1 Past performance and review stages            | 7.14                                    | A cited past-performance record appears in T11; with a review stage set, step 8 cannot be accepted until a reviewer other than the preparer approves it; with none set, step 8 needs no added review                                                                                                                                                                                                                                                       |
| AT-NP2 Discussion log                                | 7.14                                    | An evaluation notice on a NegotiatedRevision version has a due date that notifies its owner; a final proposal revision is a new bid version                                                                                                                                                                                                                                                                                                                |
| AT-CP3 CAS, accounting system and data threshold     | 7.5b, 4D.4 D                            | G-16 holds while CAS applicability or accounting-system adequacy is Unknown on a cost-type proposal; the data threshold used is the table row for the bid's baseline and expected award date                                                                                                                                                                                                                                                               |
| AT-C15 Threshold table                               | 4D.4 D                                  | Two bids with different baselines or award dates pick different rows for the same threshold key; a row with no check stays Not verified                                                                                                                                                                                                                                                                                                                    |
| AT-CY1 CMMC level type                               | 4D.4 E, Appendix A check 9, 9.8 check 6 | A solicitation requiring Level 2 (C3PAO) fails check 9 against a recorded Level 2 (Self); a lapsed affirmation fails; the same rule applies to a subcontractor receiving CUI                                                                                                                                                                                                                                                                               |
| AT-CC1 Contract change and notice deadline           | 7.13                                    | A recorded change shows the clause's notice deadline and notifies the owner; Disputed or claim puts the contract on legal hold                                                                                                                                                                                                                                                                                                                             |
| AT-CC2 Change flows to packages                      | 7.13, 9.9                               | A package revision caused by a change cannot reach READY FOR AUTHORIZED RELEASE until the change is Executed or an at-risk release is approved; flowdowns are re-reviewed when a clause changes                                                                                                                                                                                                                                                            |
| AT-A3 Prime closeout                                 | 7.12a, 11.6                             | Closeout cannot be approved with an open package; recording the final payment date starts the retention clock                                                                                                                                                                                                                                                                                                                                              |
| AT-RET1 Retention clock and legal hold               | 11.6                                    | Purge of a retained record before its clock ends is refused; a legal hold stops the clock until released with a reason                                                                                                                                                                                                                                                                                                                                     |
| AT-P21 Consent to subcontract                        | 9.8 check 12                            | A subcontract package under a prime that requires consent fails check 12 until the consent letter is attached                                                                                                                                                                                                                                                                                                                                              |
| AT-P22 FASCSA screen                                 | 9.4, 9.8 check 15, Appendix A check 21  | Where the provision applies, release check 21 fails without the representation and search record; an open package not re-checked within the interval fails check 15                                                                                                                                                                                                                                                                                        |
| AT-P23 Package terms back to back                    | 9.8a, check 14                          | A package whose indemnity or liquidated-damages term differs from the prime fails check 14 until the Contracts Lead approves the difference with a reason and a risk row                                                                                                                                                                                                                                                                                   |
| AT-P24 Payment terms                                 | 9.8a                                    | Sub payment terms that conflict with the prime's payment clauses are flagged; the obligations reach the ERP export with package and line IDs                                                                                                                                                                                                                                                                                                               |
| AT-P25 Ethics concern                                | 5.6                                     | An open Ethics concern on a package blocks its release; only the raiser, the Ethics Reviewer and the audit log can see it                                                                                                                                                                                                                                                                                                                                  |
| AT-P26 SAM.gov re-check setting                      | 4D.3, 9.8 check 3                       | With the re-check window unset, gate G-15 lists "company setting missing" and no package can be released                                                                                                                                                                                                                                                                                                                                                   |
| AT-P27 At-risk purchase                              | 9.1, G-14                               | Before award setup, only an approved at-risk package can be released, within its cap; at award it converts and check 1 runs; without award it closes with the cancellation cost                                                                                                                                                                                                                                                                            |
| AT-SQA1 Nonconformance and quarantine                | 9.10                                    | Quarantined material cannot be issued or returned; Use as is on a contract that requires customer approval needs that approval recorded                                                                                                                                                                                                                                                                                                                    |
| AT-SQA2 Supplier rating                              | 9.10, 9.7                               | Closing a package calculates the supplier rating; a rating below the company threshold flags the vendor's qualification for review                                                                                                                                                                                                                                                                                                                         |
| AT-P28 Purchasing-system report                      | 9.11                                    | Every criterion entered is mapped to a record, report or policy or listed as a gap; the report pack lists the records for the date range                                                                                                                                                                                                                                                                                                                   |
| AT-P29 Submittal check                               | 9.6                                     | PUR-08 answers each requirement Met, Not met or Cannot tell with both citations; it sends only that supplier's submittal; the submittal's status changes only by a person's action                                                                                                                                                                                                                                                                         |
| AT-E27 Certified payroll review                      | 9.9                                     | A payroll line below the wage decision rate raises an Exception to the subcontractor; the package cannot close until the final payroll is received and reviewed                                                                                                                                                                                                                                                                                            |
| AT-UI1 My Bids at a glance                           | 11.2a, 7.9                              | Each open bid's row shows its name, bid type, due date with the countdown in the bid's time zone, current step, status in words with the official status name beside it, and the one next action for the person signed in                                                                                                                                                                                                                                  |
| AT-UI2 Not applicable group                          | 11.2a                                   | On a Commercial bid, every check, screen and form the bid type makes not applicable appears only in the collapsed "Not applicable to this bid" group, each with its reason; the group count matches; the release record still lists each N/A check with its reason; a T1 requirement from the solicitation is never placed in the group                                                                                                                    |
| AT-UI3 Plain labels and help                         | 11.2a                                   | Every field label and button reads in plain words; a form number, clause or field name appears only as secondary text; every page has a Help link that opens the help for that page                                                                                                                                                                                                                                                                        |
| AT-UI4 Bid-team task test                            | 11.2a, 11.4                             | At the pilot, bid-team members who did not build the program complete a SAMPLE bid of each bid type from start to release, and a SAMPLE service quote, using the in-program Help only; every place a person gets stuck is recorded and fixed or logged as an open item before go-live; the Bid Manager accepts the result                                                                                                                                  |
| AT-UI5 Practice bids                                 | 11.2a                                   | A practice bid is marked PRACTICE on every page and file, cannot be submitted, released or used to send supplier messages, and does not appear in reports, cost history or other people's notifications                                                                                                                                                                                                                                                    |
| AT-UI6 Search                                        | 11.2a                                   | The search box finds bids, pages, Item IDs, RFIs, suppliers, documents and form numbers; it returns only records the person may open; a CUI or export-controlled bid is found only by its team                                                                                                                                                                                                                                                             |
| AT-UI7 What changed and hold help                    | 11.2a                                   | Changes since the person's last visit are listed from the change log with links; every HOLD reason shows its clearing sentence                                                                                                                                                                                                                                                                                                                             |
| AT-UI8 Autosave and undo                             | 11.2a                                   | Drafts save without a button; Undo writes a new logged change and removes no log entry; approvals, status changes, sent messages and issued Item IDs cannot be undone                                                                                                                                                                                                                                                                                      |
| AT-UI9 Notification digest                           | 11.2a, 11.6                             | With the default setting, ordinary notifications arrive in one daily digest while deadlines and items waiting on the person arrive at once; a person's own setting is honoured                                                                                                                                                                                                                                                                             |
| AT-UI10 Themes and print                             | 11.2a, 11.6                             | The light and dark themes both meet WCAG 2.2 AA contrast; status is never shown by colour alone in either theme; print layouts of the release record and reports keep every column and marker                                                                                                                                                                                                                                                              |
| AT-UI11 Learning aids                                | 11.2a                                   | First-time tips stop after three visits or Don't show again; every empty page shows its explanation and main action; Help has a walkthrough for each listed task; System Usability Scale scores are stored with the release after AT-UI4                                                                                                                                                                                                                   |
| AT-RP1 Report access                                 | 7.9b, 4A                                | A User without the Bid Manager designation cannot open a management report or a report schedule; a Bid Manager can; every run is logged                                                                                                                                                                                                                                                                                                                    |
| AT-RP2 Restricted bids                               | 7.9b                                    | A CUI or export-controlled bid appears in a management report only for a person on its team; for anyone else only the restricted-bid count changes                                                                                                                                                                                                                                                                                                         |
| AT-RP3 Report markers                                | 7.9b, 5.1                               | Every report keeps Unknown and Not verified markers; a total with an Unknown shows the known subtotal and the Unknown count; nothing is filled in                                                                                                                                                                                                                                                                                                          |
| AT-RP4 Scheduled email                               | 7.9b                                    | A schedule sends on time to Users of the install only, each copy holding only the bids that recipient may see; the file is attached only when no bid is FCI, CUI or export-controlled, otherwise a sign-in link is sent; without SMTP a schedule cannot be turned on                                                                                                                                                                                       |
| AT-RP5 Excel and PDF                                 | 7.9b                                    | Every report downloads as Excel and as PDF with the same figures                                                                                                                                                                                                                                                                                                                                                                                           |
| AT-RP6 Bid log and workload                          | 7.9b A1, A3                             | The bid log lists every bid in the period with its status and result; the workload calendar lists every T3 event, step 10 deadline and pending approval in the window by owner                                                                                                                                                                                                                                                                             |
| AT-RP7 Win/loss                                      | 7.9b A2                                 | The hit rate counts awarded against released bids; bids with no result are listed and left out of the rate; a competitor result cannot be saved without an attached public award document                                                                                                                                                                                                                                                                  |
| AT-RP8 Bonding and expiring items                    | 7.9b A4, A5                             | Remaining bonding capacity is Unknown when capacity or backlog is not entered; records lapsing in the window are listed with owner; a record with no date shows Unknown                                                                                                                                                                                                                                                                                    |
| AT-RP9 Variance and cost history                     | 7.9b A6, A7                             | Variance by cost code matches each job's buyout-versus-estimate variance; cost history uses only the company's own historical_cost records, with source and date                                                                                                                                                                                                                                                                                           |
| AT-RP10 Bid summary and versions                     | 7.9b B1, B2                             | The bid summary matches the bid version's estimate, T9 and T12; the version comparison lists every added, removed and changed line with old and new values                                                                                                                                                                                                                                                                                                 |
| AT-RP11 Coverage and outreach                        | 7.9b B3                                 | Every invitation recorded for a package appears with its response and any quote received; outreach categories are shown as recorded                                                                                                                                                                                                                                                                                                                        |
| AT-RP12 Addenda, labor and long lead                 | 7.9b B4 to B6                           | Each addendum shows its acknowledgment, reopened steps and later changes; labor hours total to the estimate by classification; lead-time gaps are Unknown where dates are missing                                                                                                                                                                                                                                                                          |
| AT-RP13 Award handoff pack                           | 7.9b B7, 7.12                           | The handoff pack is made only from an accepted award-setup record and matches its scope, budget, quotes, risks and deliverables                                                                                                                                                                                                                                                                                                                            |
| AT-RP14 Bid record pack                              | 7.9b B8, 4C, 11.6                       | The manifest lists every file of the bid with a hash that matches the file and its retention end date; the download is permission-checked and logged                                                                                                                                                                                                                                                                                                       |
| AT-C16 Defaults register                             | Appendix B, 4D.3                        | Every Appendix B default appears on the Defaults page with its kind, value and reset value; a change to a setting needs a reason and is logged; a change to a protected setting takes effect only after the Compliance Officer or another Administrator approves it, and a request and approval by the same person are refused; a started bid keeps its value until refreshed; build rules are read-only; values with no default show Unknown              |

Unit tests cover Tracked arithmetic, every pricing strategy, the
reconciliation algorithm and each acceptance-test class; browser tests
cover the bid-start wizard and approvals; AI tasks are tested against a
fixed corpus of public sample documents with recorded expected outputs.

### 11.4 Delivery plan

1.  **Phase 0 – Platform (B01–B06):** repository, container images,
    release manifest and signing, installer and offline bundle, bidsuite
    command, backups.

2.  **Phase 1 – Core (B07–B16):** rules engine, accounts and
    designations, sign-in, audit, files, Master Library, Administrator
    pages, Item ID service.

3.  **Phase 2 – Estimating (B17–B26, B50, B54, B55, B57–B63):**
    bid-start wizard, step engine, T1–T12 grids, pricing strategies,
    reconciliation, release, estimate workbook round trip.

4.  **Phase 3 – AI (B27–B30, B56, B65, B66):** AI gateway, connectors
    and provider clients, prompt assets, review panel, Ask AI, AI tasks
    EST-01 to EST-14 and EST-15.

5.  **Phase 4 – Forms and service quotes (B31–B33, B51):** form library
    fill for SF 1442, SF 24, SF 30, SF 18 and SF 1449, the form mapper,
    and the service-quote path.

6.  **Phase 5 – Takeoff (B34–B41, B64, B67–B69):** intake defaults and
    waste factors, sheet register, viewer and measuring, takeoff aids,
    piping assemblies, QA, workbook export and hand-takeoff round trip,
    TKO tasks, AI result checks and the evaluation kit.

7.  **Phase 6 – Purchasing (B42–B46, B49, B52, B53):** eight sheets,
    Search_Mode, quote slots, submittals with CDRL and FAI types,
    flowdowns, edit preservation, ERP export.

8.  **Phase 6b – Contracting additions (B70–B77):** size status,
    certifications and set-aside eligibility, limitations on
    subcontracting, past performance and proposal review stages, the
    threshold table, CMMC detail and FASCSA screen, contract changes,
    prime closeout and EST-17, the retention clock, purchasing release
    additions and PUR-07, supplier quality, and the purchasing-system
    criteria map.

9.  **Phase 6c – Assist and ease of use (B78–B83):** AI assist tasks
    EST-18 to EST-24, TKO-05, TKO-06 and PUR-08, supplier invitations
    and sent messages, program checks, the Help assistant and practice
    bids, and the ease-of-use standards of 11.2a.

10. **Phase 7 – Hardening (B47–B48):** all acceptance tests, security
    review inside the CMMC boundary, pilot on one closed construction
    bid and one closed service quote, and the bid-team task test on a
    SAMPLE bid of each bid type (AT-UI4).

Durations and staffing are **Unknown** until the build team sizes them.

Each phase is built as the numbered blocks in Section 12, one AI coding
session per block.

*Phase 6b – Contracting additions (B70 to B77) and Phase 6c – Assist and
ease of use (B78 to B83) are built after Phase 6 and before Phase 7, so
the build has 83 steps. Phase 6b blocks extend earlier ones: B25
(release checks 6, 9 and 19 to 21 through B70 and B73), B29 (EST-04
proposes NAICS, size standard, set-aside type and plan requirement), B49
(G-14 allows approved at-risk packages) and B52 (9.8 checks 12 to 15
through B71 and B75). Phase 6c blocks extend the AI, takeoff, purchasing
and page blocks they depend on; B83 may start as soon as B62 and B12 are
merged. B48 also runs the contracting-addition and Phase 6c tests and
depends on B70 to B83.*

### 11.5 Open items

The deployment pattern is one instance per company, with its security
profile and sign-in chosen at install (1A, 11.1); releases are hosted on
GitHub and pulled directly by the servers (4.5). Questions answered at
install or at bid start are in 4B. What remains open:

| \#  | Open item                                                                                                                                                                                                                                                                                                                                                                                    | Owner                               |
|-----|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------------|
| 1   | Choose and license the packages marked Not verified in 4.1 (task backend, OIDC sign-in add-on, PDF viewer, OCR, malware scanner). Signing method decided 2026-11-25 (Sigstore cosign keyless, verified offline; 4.5); the Compliance Officer still confirms the public transparency-log entry is acceptable                                                                                  | Build team                          |
| 2   | Choose the AI connector for CUI-tagged bids and confirm it meets FedRAMP Moderate or equivalent for the company's use, or that a local server inside the enclave is acceptable (10.0); until then no connector carries the CUI/ITAR mark and the installer's answer to "may AI receive CUI" stays No                                                                                         | Compliance Officer                  |
| 3   | Server sizing (CPU, memory, disk) from a load test, for the company's server                                                                                                                                                                                                                                                                                                                 | Build team                          |
| 4   | Which aerospace customer forms to map first in the form mapper                                                                                                                                                                                                                                                                                                                               | Sales / Estimating                  |
| 5   | Licensing: record the licence of every component chosen in 4.1 and item 1 (Ubuntu Server, Docker Engine and Compose, Caddy, Python, Django, Gunicorn, PostgreSQL, the openai and requests libraries, uv, openpyxl, pypdfium2, and the five packages still to choose) in each release's SBOM; confirm that ClamAV, run as its own container, places no licence obligations on BidSuite's code | Build team                          |
| 6   | Licensing: carry the licence and notice files required by every component redistributed in the signed offline bundle (Docker packages and all images)                                                                                                                                                                                                                                        | Build team                          |
| 7   | Licensing: confirm the contract and data-use terms of every AI connector's service (OpenAI, Azure OpenAI, Anthropic, Google, Groq, Meta, Hugging Face and its routed providers) before any AI call on a live bid, and the licence of every model run on an LM Studio or Ollama server (for example the Llama licences)                                                                       | Compliance Officer                  |
| 8   | Licensing: confirm the GitHub plan covers the private repository, container registry, Actions minutes, secret scanning on a private repository (4.5) and the signing method chosen in item 1                                                                                                                                                                                                 | Build team                          |
| 9   | Licensing: on the Enclave profile, confirm the GCC High Entra ID licences cover BidSuite's app registration and the MFA policy it relies on (11.1)                                                                                                                                                                                                                                           | Administrator (IT)                  |
| 10  | Licensing: hold a current AIA Contract Documents licence and upload the company's licensed copies of A310, A312, G702 and G703 to the Licensed forms library slot (4C); until then those forms are data export only                                                                                                                                                                          | Contracts Lead                      |
| 11  | Licensing: confirm the company holds the SAE AS9102 standard before any First Article Inspection form layout is used; until then FAI stays a tracked requirement (7.10)                                                                                                                                                                                                                      | Contracts Lead                      |
| 12  | Licensing: license CSI MasterFormat before loading its numbers and titles as cost codes (4D.3), or use a company cost-code list                                                                                                                                                                                                                                                              | Administrator (IT)                  |
| 13  | Licensing: map and fill a customer's RFQ or PO form only within that customer's terms, and only for that customer                                                                                                                                                                                                                                                                            | Sales / Estimating                  |
| 14  | Licensing: confirm the company's Acumatica licence permits imports from an outside system before the Acumatica template is chosen at install (4B)                                                                                                                                                                                                                                            | Administrator (IT)                  |
| 15  | Licensing: enter the company's state contractor licences (state, type, number, holder, expiry) in company settings (4D.3); until then eligibility is Unknown                                                                                                                                                                                                                                 | Administrator (IT)                  |
| 16  | Licensing: record ITAR or EAR registration and any export licences in the regulatory checks (9.4) before bidding work whose contract requires them                                                                                                                                                                                                                                           | Compliance Officer                  |
| 17  | Licensing: if the Inter font from the interface mock-up is used in the product, ship its licence file with the release                                                                                                                                                                                                                                                                       | Build team                          |
| 18  | If an LM Studio or Ollama connector is used, size and place its host (GPU, memory) and add it to the SSP asset inventory when it serves bids at FCI or above (10.0)                                                                                                                                                                                                                          | Build team / Administrator (IT)     |
| 19  | Before go-live, the company enters what the contracting checks need: size status by NAICS code and any socioeconomic certifications (4D.3), the SAM.gov re-check window (9.8 check 3), the supplier-rating threshold (9.10), any proposal review stages (7.14) and the purchasing-system criteria with their citations (9.11); until then each stays Unknown                                 | Contracts Lead / Administrator (IT) |
| 20  | Decide how release checks 15 to 21 apply to a qualifications-only version (7.3a.4); until then their treatment there is Unknown                                                                                                                                                                                                                                                              | Contracts Lead                      |

*Items 5 to 17 form the licensing register (decided by the design owner,
2026-11-25). Items 1 and 2 also concern licensing. Owners for items 5 to
17 are proposed and can be reassigned. Each item stays open, and
anything it governs stays Not verified, until its owner records the
outcome with a date. Items 5 to 10 and 15 must be closed before go-live;
items 11 to 14, 16 and 17 before the feature they govern is used.*

### 11.6 Non-functional requirements

Basis: Mixed – each row states whether it is sourced or a default; see
2.1.

| **NFR**                | **Requirement**                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | **Basis**                                                                                                                                                                                                                                                           |
|------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Concurrent editing     | Every editable record carries a row version. A save against a stale version is refused and shows the same side-by-side conflict screen as a workbook import (8.7); nothing is overwritten silently. Approval, status and Item ID changes take a row lock. Two users may edit different rows of one grid at the same time.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             | Accepted default (Appendix B, PD-04). Rule from Purchasing §13 and design 8.7: never overwrite user edits silently, keep both on conflict.                                                                                                                          |
| Retention and purge    | The exact submitted package, receipt evidence, estimate, basis of estimate, decision record, approval records, change log and superseded records are exempt from Administrator purge until their retention clock ends. DR-05: for a bid that leads to a contract, the clock starts on the final-payment date recorded at prime closeout (7.12a) and runs for the period recorded as a regulatory_check against the contract's regulation baseline. FAR 4.703 is the starting point: generally 3 years after final payment, shorter for certain records listed in FAR 4.705, and longer where a contract clause or the other conditions in 4.703(b) require it. BidSuite applies the longer of that period and the company retention period. For a bid with no contract, the clock starts at archive and runs for the company period. A protest, claim, dispute, audit, investigation or a hold set by the Contracts Lead puts a legal hold on the bid that stops every clock until it is released with a reason. Purge of anything else needs an Administrator action, a reason and an audit entry. The company period is 25 years by default (Appendix B Q33) and can be changed on the Defaults page. Test AT-RET1. | Source: Estimating §3.9 ("Retain the exact submitted package and evidence of timely receipt"; "Preserve the estimate and decision record"); Purchasing §12 (superseded records marked, never deleted). Period: 25 years, decided by the design owner on 2026-11-26. |
| Deadline notifications | Every T3 calendar event and step 10 deadline (protest, mistake claim, withdrawal, bid validity) notifies its owner at lead_days before, 24 hours before and 1 hour before, in the bid's time zone, in-app and by email when SMTP is set, and always at once, whatever the person's notification setting (11.2a). A deadline whose day count is Not verified is shown as Not verified and notifies the Contracts Lead.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 | Source: Estimating §3.1 (calendar back from deadline), §3.10 (deadlines, Not verified unless checked); User Guide §4 (time zones). Intervals: accepted default (Appendix B, Q37, PD-05).                                                                            |
| Backup targets         | Recovery point objective 24 hours (the nightly backup default in 4B); recovery time objective 8 hours on a second host; quarterly restore test (AT-I4). Encrypted backups, as in 4.4 and 11.1.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Accepted default (Appendix B, PD-01). On the Enclave profile it must be aligned with the SSP contingency plan.                                                                                                                                                      |
| Performance            | Interactive pages respond at p95 under 2 s for grids of up to 5,000 lines; a 200-row workbook import validates in under 60 s; AI work runs in the background with progress shown.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Accepted default (Appendix B, PD-02); confirmed by the load test in 11.5 item 3, Unknown until then.                                                                                                                                                                |
| Accessibility          | WCAG 2.2 level AA for all pages, in both the light and the dark theme. Markers are never shown by colour alone: an amber Unknown cell also reads "Unknown", and a dotted Not verified cell also reads "Not verified". All grids and dialogs work from the keyboard.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | Accepted default (Appendix B, PD-03). Not in the sources.                                                                                                                                                                                                           |
| AI failure recovery    | Large jobs are split by package or chunk (10.3). Each chunk is checkpointed. A failed chunk is retried once and then listed as failed with its inputs, and the job resumes from the next chunk. Results already accepted are never lost; a failed chunk writes no partial data (10.4). A stopped job can be resumed by the user.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Source basis: Estimating §1 and §5 (complete the supported work, list what remains); Takeoff §7 and Purchasing §1 (work package by package). Mechanism: proposed default.                                                                                           |
| Permission matrix      | The designation that may accept each step and the evidence it records are set out in the table below. A user cannot accept a step they prepared where the source requires independence.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               | Source: Product 2 §C (accountable role and approval evidence per step).                                                                                                                                                                                             |

Permission matrix (from Product 2 §C):

| **Step**                                    | **Designation that may accept**                          | **Approval evidence recorded**                 |
|---------------------------------------------|----------------------------------------------------------|------------------------------------------------|
| 0 Data-handling approval                    | Compliance Officer                                       | Approver name and date                         |
| 1 Intake and bid/no-bid                     | Bid Manager                                              | Recorded decision with name and date           |
| 2 Read the solicitation                     | Bid Coordinator                                          | Coordinator sign-off                           |
| 3 Legal and contract checks                 | Contracts Lead (Quality for aerospace quality flowdowns) | Reviewer, authority, effective date            |
| 4 Scope and takeoff                         | Estimator                                                | Estimator sign-off                             |
| 5 Quotes and leveling                       | Estimator                                                | Selected quote and reason                      |
| 6 Estimate and reconcile                    | Estimator                                                | Estimator sign-off                             |
| 7 Challenge price and plan                  | Second Reviewer (not the preparer); Pricing Approver     | Reviewer and Pricing Approver names            |
| 8 Buyer's package                           | Bid Coordinator                                          | Package checklist sign-off                     |
| 9 Release and receipt                       | Authorized Official                                      | Signatures; bid security; portal receipt       |
| 10 Closeout and lessons                     | Bid Manager                                              | Result document                                |
| WITHDRAWN (any time)                        | Authorized Official                                      | Withdrawal evidence (User Guide §6)            |
| Conflict or improperly received information | Ethics Reviewer                                          | Decision before use in pricing (Estimating §4) |

## 12. Build plan in AI-sized blocks

Basis: Extension – design choice (not in source documents); see 2.1.

The system is coded as 83 small, numbered blocks, each finished in one
AI chat session with only the context it needs, so no session has to
hold the whole design or the whole codebase. Each block has fixed
inputs, a frozen interface to code against, its own tests, and a short
note that hands off to the next block in place of the code itself.

### 12.1 Rules every block follows

1.  **One block, one chat.** Start a fresh session for each block; never
    continue a long session into the next block.

2.  **Size limits (targets):** about 6 new or changed source files and
    about 400 lines of new application code per block, plus its tests. A
    block that will exceed this is split (for example B20a, B20b) before
    coding starts, not extended mid-chat.

3.  **Context pack only:** give the session the block prompt (12.3), the
    design sections listed for that block (copied text, not this whole
    doc), the repository tree, the frozen contract files it depends on,
    and the BLOCKNOTES entries of the blocks it depends on. Never paste
    whole source files from earlier blocks; their contracts and notes
    are enough.

4.  **Contracts first:** the first block of each module writes
    contracts.py (typed Protocols, dataclasses, function signatures, no
    logic). Later blocks import those contracts and may not change them;
    a needed change becomes its own small contract block, reviewed by a
    person.

5.  **Edits, not reprints:** the AI returns new files whole and changes
    to existing files as small patches; it does not echo unchanged code
    back into the chat.

6.  **Done means:** tests for the block pass, linting passes, migrations
    are generated if models changed, and a BLOCKNOTES.md entry (15 lines
    or fewer: what was built, public functions and URLs, known gaps) is
    committed. The next block reads that note instead of the code.

7.  **No real data in coding chats:** blocks use synthetic fixtures
    only; no bid documents, CUI, FCI, customer files or API keys are
    pasted into an AI coding session.

8.  **Human review:** every block ends in a pull request reviewed by a
    person before merge; the installer, sign-in and rules-engine blocks
    need a second reviewer.

### 12.2 Repository layout (each block lives in one or two folders)

bidsuite/  
installer/ install.sh, offline bundle builder  
deploy/ compose.yaml, Caddyfile, release manifest tooling  
app/  
config/ Django settings, URLs  
rules/ Tracked values, markers, status machines, gates (Section 5)  
core/ accounts, designations, audit, files, library, admin pages  
estimating/ bids, step engine, T1–T12, pricing, reconciliation (Section
7)  
forms/ form library, fillers, form mapper (7.10)  
servicequote/ service quotes (7.11)  
takeoff/ register, viewer, detail, QA, workbook round trip (Section 8)  
purchasing/ eight-sheet buyout workbook (Section 9)  
ai/ gateway, prompt assets, task schemas (Section 10)  
exports/ Excel and PDF writers shared by all modules  
library/ master templates and forms shipped at install (4C)  
tests/ acceptance tests (11.3) and synthetic fixtures  
BLOCKNOTES.md one short entry per finished block

### 12.3 Block prompt (paste at the start of each coding chat)

You are coding block \<ID\> – \<name\> of BidSuite Web.  
Goal: \<one sentence from the block table\>.  
Allowed folders: \<folders\>. Do not edit files outside them.  
Design text: \<paste only the listed sections\>.  
Contracts you must use unchanged: \<paste contracts.py files listed\>.  
Notes from earlier blocks: \<paste their BLOCKNOTES entries\>.  
Repository tree: \<paste output of a tree listing, no file contents\>.  
Limits: about 6 files and 400 lines of new code; if the work needs more,
stop and propose a split.  
Deliver: new files in full, changes as patches, pytest tests, migrations
if models change,  
and a BLOCKNOTES entry of 15 lines or fewer.  
Use synthetic data only. Mark anything you cannot confirm from the
design as Unknown.

### 12.4 The blocks

Blocks run in order within a phase; a block may start once every block
in its "Depends on" column is merged. Blocks in different phases with no
shared dependency can run in parallel by different people.

| Block                                  | Name                                                                                                                                                                                                 | Depends on              | Design sections to paste                                                                       | Done when                                                                               |
|----------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------|------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------|
| **Phase 0 – Platform**                 |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B01                                    | Repository skeleton, uv project, Django settings, CI lint and test                                                                                                                                   | –                       | 4.1, 4.5, 12.2                                                                                 | Empty app boots; CI green                                                               |
| B02                                    | Container images and compose file (proxy, web, worker, db, scan)                                                                                                                                     | B01                     | 4.4                                                                                            | Stack starts locally; health check passes                                               |
| B03                                    | Release manifest, end-of-life check, image signing in GitHub Actions                                                                                                                                 | B02                     | 4.3, 4.5                                                                                       | Manifest with an expired component fails the check (AT-I2)                              |
| B04                                    | install.sh part 1: preflight, Docker from apt, release check, image pull                                                                                                                             | B03                     | 4.2 steps 1–4, 4.5                                                                             | Barebones 26.04 install (4.2) reaches image pull                                        |
| B05                                    | install.sh part 2: config wizard, secrets, start, seed, first Administrator                                                                                                                          | B04, B10, B14           | 4.2 steps 5–8, 4B install rows, 1A, 11.1                                                       | AT-I1 and AT-G1 pass                                                                    |
| B06                                    | bidsuite command: status, update, backup, restore, versions, rotate-ai-key                                                                                                                           | B05                     | 4.2, 4.4                                                                                       | AT-I4 backup and restore passes                                                         |
| **Phase 1 – Core**                     |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B07                                    | Rules: Tracked, markers, tracked database field (contracts first)                                                                                                                                    | B01                     | 5.1, 11.6 Concurrent editing                                                                   | Unknown never becomes zero in tests                                                     |
| B08                                    | Rules: status machines, approval records, material test                                                                                                                                              | B07                     | 5.2, 5.3, 5.4                                                                                  | AT-X2 passes                                                                            |
| B09                                    | Rules: information categories and data-handling gate                                                                                                                                                 | B07                     | 5.5                                                                                            | AI call blocked without data approval                                                   |
| B10                                    | Accounts: User and Administrator roles, designations, bid teams, permission checks                                                                                                                   | B01                     | 4A                                                                                             | AT-W1 passes                                                                            |
| B11                                    | Sign-in: OIDC (Entra ID GCC High or another provider), MFA check, break-glass accounts, session policy                                                                                               | B10                     | 11.1 deployment and account controls, 1A                                                       | SSO and break-glass tests and AT-G5 pass                                                |
| B12                                    | Audit log, change log, download log, log forwarding                                                                                                                                                  | B10                     | 6.1, 11.1                                                                                      | Every write and download logged                                                         |
| B13                                    | Files: upload scan, hash, category, revisions; checked downloads and zip                                                                                                                             | B12, B09                | 4C uploads and downloads                                                                       | AT-W2 and AT-W4 pass                                                                    |
| B14                                    | Master Library: seed, browse, Copy into bid, versions, Administrator publish                                                                                                                         | B13                     | 4C, 1A                                                                                         | AT-W3 and AT-G4 pass                                                                    |
| B15                                    | Administrator pages: company settings, AI settings, backups, system and versions; Defaults page with setting changes and second-person approval of protected settings (Appendix B)                   | B10, B14                | 4A, 4B, 4.3, 4D.3, 7.2, 11.6 Retention and purge, 1A, Appendix B                               | All 4B install settings editable and logged; AT-G3 passes; AT-C16 passes                |
| B16                                    | Item ID service, item table and immutability trigger                                                                                                                                                 | B07                     | 6.2                                                                                            | AT-X1 passes                                                                            |
| **Phase 2 – Estimating**               |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B17                                    | Bid model, bid-start wizard, routing Q1–Q4 (contracts first)                                                                                                                                         | B16, B10, B09           | 4B bid-start rows, A2, 7.4 bid tables, 7.3c, 1A, 4D.4 A bid type                               | New bid created with team and categories; AT-G2 and AT-E28 pass                         |
| B18                                    | Step engine, A3 step seed, acceptance-test framework                                                                                                                                                 | B17, B08                | 7.3, 7.3b, A3, 11.6 Permission matrix                                                          | Steps reopen on addendum event                                                          |
| B19                                    | T1 compliance, T2 document register, T3 calendar and T8 RFI log grids                                                                                                                                | B18, B13                | 7.4, 7.4c T1–T3 and T8, A4 T1–T3, T8                                                           | Grids edit and export                                                                   |
| B20                                    | T5 estimate lines and calculations                                                                                                                                                                   | B18                     | 7.4, 7.4b T5, 7.6, A4 T5                                                                       | Labor, equipment, material math tested                                                  |
| B21                                    | T6 indirects and markups, T9 risk log                                                                                                                                                                | B20                     | 7.4, 7.4b T6, 7.4c T9, 7.6, A4 T6, T9                                                          | Markup vs margin and double-recovery checks tested                                      |
| B22                                    | T7 quote leveling with separate adjustments; invitation records for the quote coverage log                                                                                                           | B20, B13                | 7.4, 7.4b T7, A4 T7, 7.9b B3 (sub_invitation)                                                  | Original quotes unchanged after leveling; invitations recorded per package              |
| B23                                    | Pricing strategies (eight payment types)                                                                                                                                                             | B20                     | 7.5, A2 pricing branches                                                                       | Each strategy unit-tested                                                               |
| B24                                    | T10 bid-form reconciliation and AT-S6                                                                                                                                                                | B23, B21                | 7.7, A4 T10                                                                                    | AT-S6 passes                                                                            |
| B25                                    | T11 package index, T12 release checklist, status transitions                                                                                                                                         | B24, B08                | 7.4, 7.4c T11–T12, 5.3, 5.6 release check 17, A4 T11–T12                                       | SUBMITTED needs receipt file                                                            |
| B26                                    | Estimate workbook export and import (T1–T12)                                                                                                                                                         | B25                     | 7.9, 7.9a, 7.4b, 7.4c, A4                                                                      | Round trip keeps Item IDs                                                               |
| B50                                    | CostProposal strategy, data certification, gate G-16                                                                                                                                                 | B23, B21                | 7.5b                                                                                           | AT-CP1 and AT-CP2 pass                                                                  |
| B54                                    | Scope assignment, trade packages and coverage, gate G-12, release check 15                                                                                                                           | B20, B22, B25           | 7.4f, 7.3b                                                                                     | AT-SC1 to AT-SC8 pass                                                                   |
| B55                                    | ROM per package, estimate classes, quote-vs-ROM flags, plug numbers, gate G-13, release check 16                                                                                                     | B54, B21, B15           | 7.4g, 4D.3 ROM settings                                                                        | AT-ROM2 to AT-ROM10 pass                                                                |
| B57                                    | Capture registry, bid-time fields, Missing Inputs panel; gates G-1, G-2, G-10                                                                                                                        | B18, B15, B20           | 4D.2, 4D.4 A and G, 4D.5 G-1, G-2, G-10, 4D.6                                                  | AT-C1, AT-C2 and AT-C10 pass                                                            |
| B58                                    | Regulatory checks, regulation baseline and release inputs; gates G-6, G-7                                                                                                                            | B57, B25                | 4D.4 D and E, 4D.5 G-6, G-7                                                                    | AT-C6, AT-C7 and AT-C12 pass                                                            |
| B59                                    | Wage decisions and pricing inputs by payment type; gates G-4, G-5, G-11                                                                                                                              | B57, B23                | 7.4d, 7.5a, 4D.4 B and C, 4D.5 G-4, G-5, G-11                                                  | AT-C4, AT-C5, AT-C11 and AT-E8 to AT-E10 pass                                           |
| B60                                    | Bid records (versions, primes, joint ventures, reviews, submission snapshot) and ethics guards                                                                                                       | B25, B22                | 7.4e, 5.6                                                                                      | AT-R1 to AT-R3 and AT-V1 pass                                                           |
| B61                                    | Qualifications-only bids; gate G-3                                                                                                                                                                   | B25, B57                | 7.3a, 4D.5 G-3                                                                                 | AT-Q1 to AT-Q6 and AT-C3 pass                                                           |
| B62                                    | My Bids, Approvals inbox, Documents page and deadline notifications; Reports pages, report framework, report schedules and email; reports A1 and A3                                                  | B25, B19, B57           | 7.9, 7.9b, 11.2, 11.2a, 11.6 Deadline notifications                                            | AT-E18 to AT-E21, AT-UI1 to AT-UI3 and AT-RP1 to AT-RP6 pass                            |
| B63                                    | Bid outputs and closeout; gate G-8; reports A2, B1 to B6 and B8                                                                                                                                      | B26, B60, B62           | 7.9 Outputs, 7.9b, 4D.4 F, 4D.5 G-8                                                            | AT-C8, AT-E22, AT-E23, AT-RP7, AT-RP10 to AT-RP12 and AT-RP14 pass                      |
| **Phase 3 – AI**                       |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B27                                    | AI gateway, connector registry and contract, key storage per connector, call log (contracts first)                                                                                                   | B09, B15, B57           | 10, 10.0, 10.1, 10.3, 10.4, 10.5, 11.6 AI failure recovery, 4D.4 G, 4D.5 G-9, 10.5 budget rule | Gate, schema check and logging tested with a fake client; AT-C9, AT-E26 and AT-AI3 pass |
| B28                                    | Prompt assets, AI review panel and user-started AI tasks                                                                                                                                             | B27                     | 10.2, 10.2a, 10.4, 4D.7, 7.8 task-start rule                                                   | Proposals accepted or rejected row by row; AT-E25 passes                                |
| B29                                    | AI tasks EST-01 to EST-05 and CFG-01 company setup draft                                                                                                                                             | B28, B19                | 7.8 rows EST-01–05, 7.2 CFG-01                                                                 | Fixture corpus results match; AT-E24 passes                                             |
| B30                                    | AI tasks EST-06 to EST-14                                                                                                                                                                            | B29, B24                | 7.8 rows EST-06–14                                                                             | Fixture corpus results match                                                            |
| B56                                    | AI task EST-15 ROM draft and its prompt template                                                                                                                                                     | B28, B55                | 7.4g item 9, 7.8 row EST-15, 10.2a                                                             | AT-ROM1 passes; fixture corpus results match                                            |
| B65                                    | Provider clients: OpenAI, Anthropic, Gemini and OpenAI-compatible (Groq, Meta, Hugging Face, LM Studio, Ollama, other); Test connection; CUI/ITAR mark                                               | B27                     | 10.0, 10.1, 5.5                                                                                | AT-AI1, AT-AI2, AT-AI4 and AT-AI6 pass                                                  |
| B66                                    | Ask AI (CHAT-01) and its template                                                                                                                                                                    | B28, B65                | 10.6, 10.2a                                                                                    | AT-AI5 passes                                                                           |
| **Phase 4 – Forms and service quotes** |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B31                                    | Form library, SF 1442, SF 24 and SF 30 fill                                                                                                                                                          | B25, B14                | 7.10                                                                                           | AT-F1 and AT-F2 pass                                                                    |
| B32                                    | SF 18 and SF 1449 fill; Administrator form mapper                                                                                                                                                    | B31                     | 7.10, 4C form mapper                                                                           | Uploaded fillable PDF maps and fills                                                    |
| B33                                    | Service-quote path, catalog, trials, quote letter, AI task SVC-01                                                                                                                                    | B20, B23, B28           | 7.11, 7.4b T5-S, 4D.4 G service-quote intake rows, 9.6, 10.2a                                  | AT-S1 passes; SVC-01 fixture results match                                              |
| B51                                    | State, local and commercial requirements; release check 18                                                                                                                                           | B20, B19, B32           | 7.4h                                                                                           | AT-ST1 to AT-ST3 pass                                                                   |
| **Phase 5 – Takeoff**                  |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B34                                    | Sheet register, PDF analyzer (not-to-scale and abbreviation rules, sheet labels), scale check (contracts first)                                                                                      | B16, B13                | 8.0, 8.1 steps 2–4, 8.3                                                                        | AT-T2 and AT-T14 pass                                                                   |
| B35                                    | Browser viewer and measuring tools (keyboard aids, deductions, metric)                                                                                                                               | B34                     | 8.1 step 6, 8.2, 8.3a rows 1–3                                                                 | Count, length, area saved with geometry; AT-T13 passes                                  |
| B36                                    | Takeoff Detail model, assemblies, mechanical piping templates                                                                                                                                        | B34                     | 8.2, 8.6, 7.4b T4                                                                              | Assembly expands to linked component lines                                              |
| B37                                    | QA runner (fourteen checks) and READY FOR QUOTING label                                                                                                                                              | B36                     | 8.4, 8.5 label rules                                                                           | AT-T1 passes                                                                            |
| B38                                    | Takeoff workbook export (seven sheets, protected, \_bidsuite sheet)                                                                                                                                  | B37                     | 8.5, 8.7 downloaded workbook                                                                   | Workbook opens in Excel with live formulas                                              |
| B39                                    | Hand-takeoff upload: file checks, row checks, server recalculation, error report; manual takeoff entry (form, grid, dimension calculator)                                                            | B38                     | 8.7 upload and validation, 8.7a                                                                | AT-T4 and AT-T25 to AT-T27 pass                                                         |
| B40                                    | Import review, conflicts, Item ID issuance, fresh download                                                                                                                                           | B39                     | 8.7 review and after import                                                                    | AT-T3 and AT-T5 pass                                                                    |
| B41                                    | AI tasks TKO-01 to TKO-03 (templates 1.1), cross-sheet legend list, package choice                                                                                                                   | B28, B36                | 8.1, 8.4b, 10.2a                                                                               | Fixture drawings results match; AT-T16 and AT-T17 pass                                  |
| B64                                    | Takeoff easy-to-miss checklist and AI task TKO-04                                                                                                                                                    | B40, B41                | 8.4a, 10.2a                                                                                    | AT-T6 to AT-T10 pass                                                                    |
| B67                                    | Takeoff intake defaults, waste-factor table, metric units                                                                                                                                            | B36, B15                | 8.1 step 1, 8.2, 8.3b                                                                          | AT-T11, AT-T12 and AT-T13 pass                                                          |
| B68                                    | Takeoff aids: typical copies, sheet revisions, schedule cross-check, double-count check, sheet progress, text-layer tag count                                                                        | B37, B35                | 8.3, 8.3a, 8.4                                                                                 | AT-T15, AT-T18, AT-T19 and AT-T22 pass                                                  |
| B69                                    | Checks on takeoff AI results; AI evaluation kit; standalone workbook import                                                                                                                          | B41, B64, B65, B40      | 8.4b, 10.7, 8.7                                                                                | AT-T20, AT-T21, AT-T23 and AT-T24 pass                                                  |
| **Phase 6 – Purchasing**               |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B42                                    | Purchasing models and Initial Build mapping (contracts first)                                                                                                                                        | B40, B26                | 9.1, 9.2, 9.2a, 9.2b                                                                           | Takeoff and estimate carried by Item ID                                                 |
| B43                                    | Vendors, Search_Mode, quote slots                                                                                                                                                                    | B42                     | 9.2, 9.2a, 9.2b                                                                                | AT-P1 passes                                                                            |
| B44                                    | Submittals (with CDRL and FAI types), flowdowns, exceptions, changes                                                                                                                                 | B42                     | 9.2, 9.2a, 9.2b, 9.4, 9.6                                                                      | Item–submittal mapping is the single authority                                          |
| B45                                    | Cost rules; purchasing workbook export and import with edit preservation                                                                                                                             | B43, B44                | 9.3, 9.5, 9.2b                                                                                 | AT-P2 passes                                                                            |
| B46                                    | AI tasks PUR-01 to PUR-05; ERP export                                                                                                                                                                | B45, B28                | 9.1, 4B ERP row, 9.1 task split                                                                | Export matches the chosen format; AT-P20 passes                                         |
| B49                                    | Award and contract setup, EST-16, gate G-14; award handoff pack (B7)                                                                                                                                 | B25, B31, B28, B62      | 7.12, 5.3, 7.9b B7                                                                             | AT-A1 and AT-RP13 pass                                                                  |
| B52                                    | Vendor qualification, award record, PUR-06, release checklist and authority, gate G-15                                                                                                               | B43, B44, B49           | 9.7, 9.8                                                                                       | AT-P13 to AT-P18 pass                                                                   |
| B53                                    | After-release records and subcontracting-plan report; variance and cost history reports (A6, A7)                                                                                                     | B52, B62                | 9.9, 9.4, 7.9b A6, A7                                                                          | AT-P19, AT-E11 and AT-RP9 pass                                                          |
| **Phase 6b – Contracting additions**   |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B70                                    | Size status, certifications, set-aside eligibility, subcontracting plan, teaming records; gate G-17; release checks 19 and 20; bonding capacity and company expiring-items reports (A4, A5)          | B57, B58, B60, B15, B62 | 4D.3, 4D.4 A, 4D.5 G-17, 7.14 teaming, Appendix A, 7.9b A4, A5                                 | AT-SB1, AT-SB2, AT-TM1 and AT-RP8 pass                                                  |
| B71                                    | Limitations-on-subcontracting calculator; gate G-18; 9.8 check 13                                                                                                                                    | B54, B43, B70           | 7.4f, 4D.5 G-18, 9.8                                                                           | AT-LOS1 and AT-LOS2 pass                                                                |
| B72                                    | Past performance, proposal review stages, discussion log; CAS, accounting-system and data-threshold checks                                                                                           | B60, B50, B58           | 7.14, 7.5b                                                                                     | AT-NP1, AT-NP2 and AT-CP3 pass                                                          |
| B73                                    | Threshold table, CMMC detail, FASCSA screen; release checks 6, 9 and 21                                                                                                                              | B58, B25, B43           | 4D.4 D and E, 9.4, 7.10, Appendix A                                                            | AT-C15, AT-CY1, AT-P22 and AT-F2 pass                                                   |
| B74                                    | Contract changes, prime closeout, EST-17; retention clock and legal hold                                                                                                                             | B49, B28, B15, B12      | 7.12a, 7.13, 7.8, 11.6 Retention and purge                                                     | AT-CC1, AT-CC2, AT-A3 and AT-RET1 pass                                                  |
| B75                                    | Purchasing release additions: consent, package and payment terms, PUR-07, Ethics concern, SAM.gov setting, at-risk purchases; checks 12, 14 and 15                                                   | B52, B28, B60, B73      | 9.1, 9.8, 9.8a, 5.6, 4D.3                                                                      | AT-P21, AT-P23 to AT-P27 pass                                                           |
| B76                                    | Supplier quality and ratings; Quality Reviewer; certified payroll review                                                                                                                             | B53, B52                | 9.9, 9.10, 9.7, 4A                                                                             | AT-SQA1, AT-SQA2 and AT-E27 pass                                                        |
| B77                                    | Purchasing-system criteria map and report pack                                                                                                                                                       | B75, B76                | 9.11                                                                                           | AT-P28 passes                                                                           |
| **Phase 6c – Assist and ease of use**  |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B78                                    | AI tasks EST-18 to EST-22 and EST-24: wage determination read, RFI draft, meeting notes, cost codes, qualifications draft, debrief summary                                                           | B28, B59, B19           | 7.8 rows EST-18 to EST-22 and EST-24, 7.4d, 4D.4 C and F, 10.2a                                | AT-E31 to AT-E35 and AT-E38 pass                                                        |
| B79                                    | Supplier invitations and reminders: EST-23 drafts, approved sending, scheduled reminders, sent messages kept per bid                                                                                 | B22, B28, B60, B62      | 7.9c, 7.9b B3 and B8, 5.6, 10.2a                                                               | AT-E36 and AT-E37 pass                                                                  |
| B80                                    | Specification register (TKO-05), revised-sheet change lists (TKO-06), double-count check across packages                                                                                             | B68, B41                | 8.3, 8.3a, 8.3c, 10.2a                                                                         | AT-T19, AT-T28 and AT-T29 pass                                                          |
| B81                                    | Submittal check (PUR-08); program checks: addendum and duplicate detection, quote validity, form fill review                                                                                         | B44, B46, B19, B22, B31 | 7.8a, 7.10, 9.6, 10.2a                                                                         | AT-E39, AT-E40, AT-P29 and AT-F3 pass                                                   |
| B82                                    | Help and learning: Help assistant (CHAT-02), practice bids, first-time tips, teaching empty pages, walkthroughs, usability measure                                                                   | B66, B62, B14           | 10.6a, 11.2a (practice bids to usability measure), 1A                                          | AT-AI7, AT-UI5 and AT-UI11 pass                                                         |
| B83                                    | Ease of use: search, what changed, hold help, saved grid views, autosave and undo, error messages, split view, page layout, visual system, light and dark themes, print layouts, notification digest | B62, B12                | 11.2, 11.2a, 11.6 Accessibility and Deadline notifications                                     | AT-UI6 to AT-UI10 pass                                                                  |
| **Phase 7 – Hardening**                |                                                                                                                                                                                                      |                         |                                                                                                |                                                                                         |
| B47                                    | Platform acceptance tests AT-I1 to AT-I4, AT-W1 to AT-W4 on barebones Ubuntu installs (4.2)                                                                                                          | B06, B15                | 11.3, 11.6 Backup targets, Performance, Accessibility                                          | All pass on 26.04 and 24.04                                                             |
| B48                                    | Business acceptance tests: every test family in 11.3 except AT-I and AT-W                                                                                                                            | B46, B33, B32, B49–B83  | 11.3, A5                                                                                       | All pass, including AT-E28 to AT-E30; pilot bids ready for AT-UI4                       |

If a block's design sections plus contracts and notes would themselves
be too long for one session, the block is split before it starts; the
table is a plan to keep each session small, not a fixed count.

## Appendix A. Workflow Design products (source documents)

*These are the Estimating prompt's Workflow Design outputs for the
source design's example companies, and the A1–A5 references throughout
this design point here. All are dated 24 November 2026. The design is
kept in step with these files.*

| **Ref** | **Product**                                                                                                                                                                                                        | **File**                                                                                                      | **Used in**                                                                            |
|---------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|
| A1      | Product 1 of 4: Process Map (swimlanes, parallel work, addendum rework loop, release decision, receipt, closeout; editable Mermaid source)                                                                         | Estimating_Workflow_Product1_Process_Map.docx                                                                 | 7.1 Bid Map; 7.3 reopen rules; parallel steps                                          |
| A2      | Product 2 of 4: Contract Routing and Operating Tables, §A Contract-routing table (Q1–Q4) and §B Pricing branches                                                                                                   | Estimating_Workflow_Product2_Routing_and_Operating.docx                                                       | 4B routing fields; 7.4 bid_routing; 7.5 pricing strategies; 7.11 service-quote pricing |
| A3      | Product 2 of 4: §C Step-by-step operating table (steps 0–10), parallel work, gates, reopening and roles to confirm (p.3)                                                                                           | Estimating_Workflow_Product2_Routing_and_Operating.docx                                                       | 7.3 StepDefinition seed, acceptance tests, reopen_rule; 4A designations                |
| A4      | Product 3 of 4: Takeoff and Estimate Workbook (Read Me, T4 Takeoff Detail, T5 Estimate, T5-S Service Quote, T6 Indirects and Markups, T7 Quote Leveling, Lists) and Copy-Ready Templates, Word set (T1–T3, T8–T12) | Estimating_Workflow_Product3_Takeoff_Estimate_Workbook.xlsx; Estimating_Workflow_Product3_Templates_Word.docx | 7.4 schema and crosswalk; 7.6 formulas; 7.9 grids; 8.2 takeoff line; 4C Master Library |
| A5      | Product 4 of 4: Workflow Tests WT-1 federal sealed unit-price bid with amended wage decision; WT-2 two-phase defense design-build; WT-3 commercial GMP with incomplete design                                      | Estimating_Workflow_Product4_Workflow_Sample_Bids.docx                                                        | 11.3 AT-E1 to AT-E4; 7.5 GMP and unit-price rules; 7.4 versions, allowances            |

A4 T12 pre-loaded release checks (Product 3 Word set), seeded as
release_check rows for every new bid: (1) every SF 30 amendment or
addendum acknowledged; (2) official posting rechecked within the last
day before release; (3) no material Not verified rows in the compliance
matrix; (4) second review done by someone other than the preparer; (5)
final price approved by the Pricing Approver; (6) bid guarantee (SF 24
penal sum or other form) at least the amount the solicitation's
bid-guarantee rule requires for the final offer; (7) legal name, UEI and
SAM.gov registration current and matching; (8) representations and
certifications current in SAM.gov; (9) required CMMC level, NIST SP
800-171 assessment and flowdowns confirmed for the solicitation; (10)
form editions match those the solicitation requires; (11) format, page
limits and copies checked; (12) delivery method, deadline and time zone
confirmed; (13) signed by the Authorized Official; (14) every
qualification, past-performance and capability claim has cited evidence
(7.3a); (15) exclusions, qualifications and substitutions only where the
solicitation permits them (7.4f); (16) every plug approved, its exposure
carried in the risk log, and none hidden as a quote (7.4g); (17) price
arrived at independently (Authorized Official record, 5.6); (18)
required state and local certifications signed, participation goals met
or good-faith efforts documented (7.4h); (19) offeror eligible for the
set-aside and NAICS size standard, with the representation and any
certification current (4D.4 A, G-17); (20) subcontracting plan included
where the solicitation requires one (T11); (21) FASCSA representation
completed and SAM.gov searched for FASCSA orders where the solicitation
includes the provision (9.4).

*DR-16, DR-01, DR-08, DR-07. Check 6 is computed in code from the
bid-guarantee rule recorded in its T1 row (a percentage of the bid
price, a fixed sum, or a capped percentage) and the final offer; a rule
left Unknown fails the check, and the percentage or cap is a
regulatory_check, never assumed. Check 9 compares the CMMC level type
the solicitation requires with the recorded type (4D.4 E). Check 6
applies to every bid whose solicitation requires a bid guarantee; checks
7 to 9 apply to Federal and Defense bids, and check 9 also wherever the
solicitation requires CMMC or an assessment; on any other bid each is
marked N/A with a written reason that the Contracts Lead confirms
(Q22).*

Still Unknown in the products: dollar approval thresholds; service labor
rates by process; the company's cost-code system (CSI divisions
assumed); the Contracts Lead, Ethics Reviewer and Bid Coordinator
assignments. Every regulation, clause number or deadline the products
name is Not verified until checked on the bid date (Product 4).

## Appendix B. Accepted defaults register

Basis: Decision of the design owner (U), 2026-11-26: use the defaults in
"BidSuite Web – Open Questions and Assumptions" (questionnaire sections
2 and 3) and list them in one place where they can be changed.

*Every default below was accepted on 2026-11-26, and every one except
the build rules can be changed within the app on Administration →
Company settings → Defaults (4D.3). Where the design text elsewhere
states a rule or value listed here, it gives the accepted value; the
value in force is the one on the company's Defaults page. Questions Q1
to Q55 are the flow-chart questions; their full wording is in the
separate "BidSuite Documents" file, and the wording here is the
questionnaire's summary.*

**How a default is changed. Each entry is one of three kinds:**

- **Setting:** stored as a company setting on the Defaults page (4D.3).
  An Administrator, or the designation named in 4D.3 for that setting,
  changes it with a reason; the old value, new value, person, date and
  reason go to the change log. A new value applies to new bids. A bid
  already started keeps its value until someone refreshes it (Q3, gate
  G-10), and a refresh that loosens a control needs the approval G-10
  requires. The questionnaire value is kept as the reset value.

- **Protected setting:** a setting that protects a control: approvals
  and approval limits, separation of duties, release checks, reopening
  after a change, records retention, and the rules that keep values from
  being invented. It is changed on the Defaults page in the same way,
  but the change takes effect only after a second person approves it:
  the Compliance Officer, or an Administrator other than the one who
  asked for it. The request, the approval, both names, the dates and the
  reason go to the change log. A request and an approval by the same
  person are refused.

- **Build rule:** a default that fixes how the program is built (the
  source basis, data model, numbering, and performance and accessibility
  targets). It is shown on the Defaults page read-only with the design
  section that owns it, and it is changed by a new design revision
  recorded in the revision history, then by the build block that owns
  it.

**B.1 Flow-chart questions Q1 to Q55**

| ID  | Question                                                                 | Accepted default                                                                                                                                                                                                                                         | Where it applies              | Design           | Kind              |
|-----|--------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|-------------------------------|------------------|-------------------|
| Q1  | May a Bid Manager change company approval limits for one bid?            | Yes: the Bid Manager may override limits for one bid, with a reason                                                                                                                                                                                      | Company settings              | 4D.2, 4D.3       | Protected setting |
| Q2  | May a bid use approval limits lower than the company's own?              | No: never approve below company limits                                                                                                                                                                                                                   | Copy settings into bid        | 4D.2, 4D.5 G-10  | Protected setting |
| Q3  | Does a bid keep its starting company values or always follow the latest? | A bid keeps its starting values until someone presses refresh                                                                                                                                                                                            | Company settings              | 4D.2, G-10       | Setting           |
| Q4  | Which price differences may pass bid-form reconciliation?                | Four kinds: base vs evaluated total, evaluated total vs maximum value, buyer rounding, owner vs internal quantity                                                                                                                                        | AT-S6 differences             | 7.7              | Protected setting |
| Q5  | Steps reopened by an addendum                                            | Steps 2, 4, 5 and 6, plus 3                                                                                                                                                                                                                              | Addendum                      | 7.3              | Protected setting |
| Q6  | Steps reopened by a revised drawing                                      | Steps 2, 4, 5 and 6                                                                                                                                                                                                                                      | Revised drawing               | 7.3              | Protected setting |
| Q7  | Steps reopened by a late quote                                           | Steps 2, 4, 5 and 6                                                                                                                                                                                                                                      | Late quote                    | 7.3              | Protected setting |
| Q8  | Steps reopened by a wage change                                          | Steps 3 and 6, plus 2                                                                                                                                                                                                                                    | Wage change                   | 7.3, 7.4d        | Protected setting |
| Q9  | How early may quote packages go to suppliers?                            | After the scope map or the preliminary scope map                                                                                                                                                                                                         | Quote packages                | 7.3b             | Setting           |
| Q10 | What must be finished before price approval?                             | Steps 2 to 6 and the second review                                                                                                                                                                                                                       | Price approval                | 7.3b             | Protected setting |
| Q11 | How is a qualifications-only round recorded?                             | As an outcome of the bid, not a new status                                                                                                                                                                                                               | Qualifications-only round     | 7.3a             | Setting           |
| Q12 | A company not short-listed is recorded as                                | NOT AWARDED                                                                                                                                                                                                                                              | Qualifications-only round     | 7.3a             | Setting           |
| Q13 | What does moving to the next phase copy?                                 | Draft work, never approvals                                                                                                                                                                                                                              | Qualifications-only round     | 7.3a             | Protected setting |
| Q14 | May quotes be gathered in a qualifications-only round?                   | Only with the Bid Manager's OK                                                                                                                                                                                                                           | Qualifications-only round     | 7.3a             | Setting           |
| Q15 | Release check 14 (every qualification claim has evidence)                | Added                                                                                                                                                                                                                                                    | Release checks (T12)          | 7.3a, Appendix A | Protected setting |
| Q16 | Where are easy-to-miss categories EM-10 to EM-15 handled?                | On the scope map                                                                                                                                                                                                                                         | Scope map (step 4)            | 8.4a             | Setting           |
| Q17 | Are easy-to-miss items required?                                         | Items found in the source documents are required; trade-based items are hints                                                                                                                                                                            | Easy-to-miss checklist        | 8.4a             | Protected setting |
| Q18 | Highest confidence for quantities from scanned drawings                  | Medium                                                                                                                                                                                                                                                   | Confidence and QA             | 8.2              | Protected setting |
| Q19 | How many takeoff lists per bid?                                          | One shared takeoff list                                                                                                                                                                                                                                  | Step 4 Takeoff                | 8                | Build rule        |
| Q20 | Basis for the workflow                                                   | Products 1 to 4 dated 24 November                                                                                                                                                                                                                        | Whole flow                    | Appendix A       | Build rule        |
| Q21 | Template numbering                                                       | Product 3 template numbers T1 to T12 on all pages                                                                                                                                                                                                        | Whole flow                    | 7.4              | Build rule        |
| Q22 | Which federal release checks may be Not applicable on non-federal bids?  | Release checks 7 to 9 on bids that are not Federal or Defense (check 9 still applies where the solicitation requires CMMC); check 6 only when the solicitation requires no bid guarantee; each N/A with a written reason confirmed by the Contracts Lead | Release checks (T12)          | 7.4c T12, 7.4h   | Protected setting |
| Q23 | Extra forms found in a solicitation                                      | Kept in the buyer's package                                                                                                                                                                                                                              | Step 8 Buyer's package        | 7.10, T11        | Setting           |
| Q24 | Names and spellings                                                      | Follow the Word templates                                                                                                                                                                                                                                | Whole flow                    | 7.4c             | Build rule        |
| Q25 | Price-item flag on the package index                                     | Kept on T11                                                                                                                                                                                                                                              | Step 8 Buyer's package        | 7.4c T11         | Protected setting |
| Q26 | Import actual job costs at closeout for cost history?                    | Yes                                                                                                                                                                                                                                                      | Step 10 Closeout              | 7.4e             | Setting           |
| Q27 | Tolerance for comparing an estimate with history                         | Blank: the second reviewer judges                                                                                                                                                                                                                        | Step 7 Second review          | 7.4e             | Setting           |
| Q28 | Do bid estimates feed the cost history?                                  | Yes                                                                                                                                                                                                                                                      | Step 6 Estimate               | 7.4e             | Setting           |
| Q29 | Purchasing workbooks per awarded bid                                     | One                                                                                                                                                                                                                                                      | Initial Build                 | 9.1              | Build rule        |
| Q30 | Approved vendor list scope                                               | Kept per job                                                                                                                                                                                                                                             | Vendors and Search_Mode       | 9.2a             | Setting           |
| Q31 | Status of a source until re-checked                                      | Conditional                                                                                                                                                                                                                                              | Sources and Exceptions        | 9.2b             | Protected setting |
| Q32 | Exception statuses                                                       | Open, Answered, Closed, Withdrawn                                                                                                                                                                                                                        | Sources and Exceptions        | 9.2b             | Setting           |
| Q33 | How long records are kept                                                | 25 years (no default in the questionnaire; set by the design owner on 2026-11-26). BidSuite keeps the longer of this and the period the contract's regulation baseline requires (11.6)                                                                   | Step 10 Closeout              | 11.6             | Protected setting |
| Q34 | Backup targets                                                           | Lose at most 1 day of data; running again within 8 hours                                                                                                                                                                                                 | Whole flow                    | 11.6             | Setting           |
| Q35 | Speed target                                                             | Screens under 2 seconds for up to 5,000 lines                                                                                                                                                                                                            | Whole flow                    | 11.6             | Build rule        |
| Q36 | Accessibility standard                                                   | WCAG 2.2 AA                                                                                                                                                                                                                                              | Whole flow                    | 11.6             | Build rule        |
| Q37 | Deadline reminders                                                       | At the lead time, 24 hours and 1 hour before                                                                                                                                                                                                             | Step 1 Intake                 | 11.6, 4D.3       | Setting           |
| Q38 | May two people edit one bid at once?                                     | Yes                                                                                                                                                                                                                                                      | Whole flow                    | 11.6             | Setting           |
| Q39 | Earlier open item 4 (not recorded)                                       | Dropped                                                                                                                                                                                                                                                  | Whole flow                    | 11.5             | Build rule        |
| Q40 | Item numbering                                                           | Numbers restart within each bid                                                                                                                                                                                                                          | Whole flow                    | 6.2              | Build rule        |
| Q41 | When install settings and bid approvals disagree on AI use               | The strictest answer wins                                                                                                                                                                                                                                | Step 0 Data-handling approval | 5.5              | Protected setting |
| Q42 | May AI fill in missing values?                                           | Never; it reports them as missing                                                                                                                                                                                                                        | AI proposals                  | 4D.7, 10         | Protected setting |
| Q43 | Wage decisions per bid                                                   | Several allowed, for different parts of the work                                                                                                                                                                                                         | Governing wage decision       | 7.4d             | Setting           |
| Q44 | Exclusions                                                               | Not allowed unless the solicitation permits them                                                                                                                                                                                                         | Step 2; release checks        | 7.4f             | Protected setting |
| Q45 | May furnish, install, test and warranty be split?                        | Yes                                                                                                                                                                                                                                                      | Scope assignment; G-12        | 7.4f             | Setting           |
| Q46 | Who approves make-or-buy?                                                | The Bid Manager                                                                                                                                                                                                                                          | Trade packages                | 7.4f             | Protected setting |
| Q47 | Which packages get a ROM before quotes arrive?                           | Every subcontract, supplier or service-quote package                                                                                                                                                                                                     | Pre-quote ROM                 | 7.4g             | Protected setting |
| Q48 | Where do ROM ranges come from?                                           | Entered inputs only (rates, history), never invented                                                                                                                                                                                                     | Pre-quote ROM                 | 7.4g             | Protected setting |
| Q49 | Subcontractor overhead and profit percentages                            | Set by trade                                                                                                                                                                                                                                             | Pre-quote ROM                 | 7.4g             | Setting           |
| Q50 | Quotes outside the ROM range                                             | Flagged                                                                                                                                                                                                                                                  | Step 5 Quote leveling         | 7.4g             | Protected setting |
| Q51 | Selected quote outside the ROM range                                     | Needs a reason                                                                                                                                                                                                                                           | Step 5 Quote leveling         | 7.4g             | Protected setting |
| Q52 | When may a plug number be used?                                          | After the quote cutoff, or earlier with the Bid Manager's OK                                                                                                                                                                                             | Early plug approval           | 7.4g             | Protected setting |
| Q53 | Who approves plug numbers?                                               | The Pricing Approver                                                                                                                                                                                                                                     | Approve plug                  | 7.4g             | Protected setting |
| Q54 | Does a late quote replace an approved plug?                              | No, not automatically                                                                                                                                                                                                                                    | Selected quote or plug        | 7.4g             | Protected setting |
| Q55 | Are service quotes checked against a ROM?                                | Yes                                                                                                                                                                                                                                                      | Pre-quote ROM                 | 7.4g, 7.11       | Protected setting |

**B.2 Proposed defaults (questionnaire section 3)**

| ID    | Default                       | Accepted value                                                                                                                                        | Design     | Kind              |
|-------|-------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------|------------|-------------------|
| PD-01 | Backup targets                | Lose at most 24 hours of data; restore within 8 hours on a second host; quarterly restore test                                                        | 11.6       | Setting           |
| PD-02 | Performance                   | Pages within 2 seconds (95% of the time) for grids up to 5,000 lines; a 200-row workbook import checked within 60 seconds; confirmed by the load test | 11.6       | Build rule        |
| PD-03 | Accessibility                 | WCAG 2.2 AA; markers never shown by colour alone; everything works from the keyboard                                                                  | 11.6       | Build rule        |
| PD-04 | Concurrent editing            | Each record carries a version; a save over a newer change is refused and shown side by side; nothing is overwritten silently                          | 11.6       | Protected setting |
| PD-05 | Deadline reminders            | At the lead time, 24 hours and 1 hour before, in the bid's time zone (same as Q37)                                                                    | 11.6, 4D.3 | Setting           |
| PD-06 | Retention period              | 25 years (same as Q33)                                                                                                                                | 11.6, 4D.3 | Protected setting |
| PD-07 | Threshold override            | The Bid Manager approves a bid-level change to approval thresholds (same as Q1)                                                                       | 4D.2       | Protected setting |
| PD-08 | Extra record fields           | Version IDs on T9, T11 and T12; price-item flag on T11; checked-by differs from prepared-by; a reason for each N/A on T12; document marking on T2     | 7.4, 6.1   | Build rule        |
| PD-09 | Cost-history tolerance        | Blank: the reviewer judges (same as Q27)                                                                                                              | 7.4e       | Setting           |
| PD-10 | Wage-rate floor               | On: a bid rate below the governing wage decision is flagged and must be fixed or explained before step 6                                              | 4D.3       | Protected setting |
| PD-11 | ROM and plug rules            | Classes R1 to R3, accuracy bands, out-of-range flags and plug rules as in 7.4g; the accuracy bands stay Unknown until entered                         | 7.4g       | Protected setting |
| PD-12 | Scope assignment              | Performer choices, gate G-12 and release check 15 as in 7.4f                                                                                          | 7.4f       | Protected setting |
| PD-13 | Service-quote costing         | The cost elements in 7.11 as written; no rates or durations assumed                                                                                   | 7.11       | Setting           |
| PD-14 | Step order and price approval | The reconciliation of Products 1 and 2 in 7.3b as written                                                                                             | 7.3b       | Protected setting |
| PD-15 | Allowed price differences     | The four kinds in Q4                                                                                                                                  | 7.7        | Protected setting |
| PD-16 | AI budget warning             | Warn at 80% of a monthly or project budget; stop new AI tasks at 100%                                                                                 | 10.5       | Setting           |

**B.3 Values the questionnaire gives no default for.** These stay
Unknown, never zero, until the company enters them, and the steps that
need them stay blocked: approval thresholds, labor and service process
rates, bonding capacity, cost codes, the SAM.gov re-check window,
estimate classes and accuracy bands, state licences, and the contracting
inputs in open item 19 (11.5). They are listed on the same Defaults page
as "No default – enter a value". Test AT-C16.
