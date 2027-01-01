# Design sections

One file per section of `docs/design/SDD_v10.1.md`. Open only the files a block prompt names; never open the whole design document.

| Section | Title | File | Size (KB) |
|---|---|---|---|
| 00_front | Title page and document control | 00_front.md | 1.3 |
| 1 | 1. Purpose, scope and status | 1.md | 67.1 |
| 1A | 1A. Work types, company setup and example content (Generic Edition) | 1A.md | 7.9 |
| 2 | 2. Source traceability | 2.md | 7.0 |
| 2.1 | 2.1 Extensions register (R-15) | 2.1.md | 38.1 |
| 3 | 3. Architecture | 3.md | 0.6 |
| 4 | 4. Platform, one-command install and dependency currency | 4.md | 0.8 |
| 4.1 | 4.1 Components and version lines | 4.1.md | 17.1 |
| 4.2 | 4.2 The one command | 4.2.md | 3.5 |
| 4.3 | 4.3 Keeping every dependency current | 4.3.md | 1.0 |
| 4.4 | 4.4 Runtime layout | 4.4.md | 1.1 |
| 4.5 | 4.5 Release hosting on GitHub (decided 2026-11-23) | 4.5.md | 2.8 |
| 4A | 4A. Users, administrators and access | 4A.md | 4.8 |
| 4B | 4B. Install-time and bid-start configuration | 4B.md | 14.8 |
| 4C | 4C. Master library, uploads and downloads | 4C.md | 6.7 |
| 4D | 4D. Bid-time and company capture | 4D.md | 0.8 |
| 4D.1 | 4D.1 Classification of open items | 4D.1.md | 9.4 |
| 4D.2 | 4D.2 Capture model | 4D.2.md | 2.2 |
| 4D.3 | 4D.3 Company settings screen (Administrator → Company) | 4D.3.md | 11.3 |
| 4D.4 | 4D.4 Bid-time field specifications | 4D.4.md | 22.5 |
| 4D.5 | 4D.5 Gating rules | 4D.5.md | 11.6 |
| 4D.6 | 4D.6 Data model | 4D.6.md | 5.2 |
| 4D.7 | 4D.7 AI prompt handling of missing inputs | 4D.7.md | 2.8 |
| 5 | 5. Cross-cutting rules engine | 5.md | 0.3 |
| 5.1 | 5.1 Values that can be Unknown | 5.1.md | 11.7 |
| 5.2 | 5.2 Evidence classes | 5.2.md | 0.4 |
| 5.3 | 5.3 Status machines | 5.3.md | 3.2 |
| 5.4 | 5.4 Material test and human gates | 5.4.md | 0.8 |
| 5.5 | 5.5 Data-handling gate | 5.5.md | 2.0 |
| 5.6 | 5.6 Ethics guards | 5.6.md | 1.5 |
| 6 | 6. Shared data model and Item ID scheme | 6.md | 0.3 |
| 6.1 | 6.1 Core shared tables | 6.1.md | 2.4 |
| 6.2 | 6.2 Item ID rules | 6.2.md | 4.4 |
| 6.3 | 6.3 Interface, help and draft tables | 6.3.md | 1.7 |
| 7 | 7. Estimating module (coded from Appendix A, Products 1–4) | 7.md | 0.5 |
| 7.1 | 7.1 Derivation map | 7.1.md | 1.8 |
| 7.2 | 7.2 Company setup (install wizard and Administrator settings) | 7.2.md | 1.4 |
| 7.3 | 7.3 Step engine | 7.3.md | 6.2 |
| 7.3a | 7.3a Qualifications-only bids | 7.3a.md | 17.1 |
| 7.3b | 7.3b Step parallelism and the price-approval gate (R-3) | 7.3b.md | 4.1 |
| 7.3c | 7.3c Start a new bid from a past bid | 7.3c.md | 4.0 |
| 7.4 | 7.4 Schema (from templates T1–T12) | 7.4.md | 14.6 |
| 7.4b | 7.4b Product 3 workbook columns (T4–T7, T5-S, Lists) | 7.4b.md | 20.3 |
| 7.4c | 7.4c Product 3 Word templates T1–T3, T8, T9, T11, T12 (aligned) | 7.4c.md | 31.6 |
| 7.4d | 7.4d Wage decisions (R-10) | 7.4d.md | 3.1 |
| 7.4e | 7.4e Bid records (R-11) | 7.4e.md | 6.6 |
| 7.4f | 7.4f Scope assignment, trade packages and coverage | 7.4f.md | 8.1 |
| 7.4g | 7.4g Independent package estimates (ROM) and plug numbers | 7.4g.md | 25.6 |
| 7.4h | 7.4h State, local and commercial contract requirements | 7.4h.md | 2.4 |
| 7.5 | 7.5 Pricing strategies (from A2) | 7.5.md | 3.1 |
| 7.5a | 7.5a Pricing inputs by payment type (R-5) | 7.5a.md | 5.1 |
| 7.5b | 7.5b Cost proposals for negotiated and sole-source pricing | 7.5b.md | 2.7 |
| 7.6 | 7.6 Estimate calculations | 7.6.md | 2.3 |
| 7.7 | 7.7 Bid-form reconciliation algorithm | 7.7.md | 1.4 |
| 7.8 | 7.8 AI tasks in the estimating module | 7.8.md | 10.1 |
| 7.8a | 7.8a Program checks that need no AI | 7.8a.md | 1.6 |
| 7.9 | 7.9 Web pages and outputs | 7.9.md | 1.7 |
| 7.9a | 7.9a Bid Raw Data export | 7.9a.md | 4.2 |
| 7.9b | 7.9b Bid team and management reports | 7.9b.md | 7.4 |
| 7.9c | 7.9c Supplier invitations and sent messages | 7.9c.md | 2.9 |
| 7.10 | 7.10 Form library (resolves the native-form question) | 7.10.md | 14.4 |
| 7.11 | 7.11 service-quote path | 7.11.md | 3.5 |
| 7.12 | 7.12 Award and contract setup | 7.12.md | 2.0 |
| 7.12a | 7.12a Prime contract closeout | 7.12a.md | 1.0 |
| 7.13 | 7.13 Contract changes after award | 7.13.md | 1.8 |
| 7.14 | 7.14 Negotiated proposals, past performance and teaming | 7.14.md | 1.9 |
| 7.15 | 7.15 Cost Summary | 7.15.md | 4.2 |
| 8 | 8. Takeoff module | 8.md | 1.0 |
| 8.0 | 8.0 Takeoff functions at a glance | 8.0.md | 3.7 |
| 8.1 | 8.1 Workflow | 8.1.md | 3.8 |
| 8.2 | 8.2 Takeoff Detail line | 8.2.md | 1.7 |
| 8.3 | 8.3 Rules coded into the module | 8.3.md | 1.5 |
| 8.3a | 8.3a Takeoff aids | 8.3a.md | 5.1 |
| 8.3b | 8.3b Intake defaults and waste factors | 8.3b.md | 1.0 |
| 8.3c | 8.3c Specification sections and revised-sheet change lists | 8.3c.md | 2.1 |
| 8.4 | 8.4 QA runner | 8.4.md | 4.5 |
| 8.4a | 8.4a Takeoff "easy to miss" checklist | 8.4a.md | 11.5 |
| 8.4b | 8.4b Checks on takeoff AI results | 8.4b.md | 3.4 |
| 8.5 | 8.5 Workbook export | 8.5.md | 1.5 |
| 8.6 | 8.6 Mechanical and piping takeoff assemblies | 8.6.md | 3.3 |
| 8.7 | 8.7 Three ways to do a takeoff: measure on screen, enter by hand, or work in Excel | 8.7.md | 4.9 |
| 8.7a | 8.7a Manual takeoff entry | 8.7a.md | 2.9 |
| 8.8 | 8.8 The standalone BidSuite Takeoff V1 app | 8.8.md | 0.7 |
| 8.9 | 8.9 More measuring tools, saved tools, spaces and takeoff data | 8.9.md | 20.0 |
| 9 | 9. Purchasing module | 9.md | 0.4 |
| 9.1 | 9.1 Modes | 9.1.md | 3.7 |
| 9.2 | 9.2 Worksheets and tables | 9.2.md | 3.8 |
| 9.2a | 9.2a Field-level schemas for the eight Purchasing sheets | 9.2a.md | 38.6 |
| 9.2b | 9.2b Keys, references and change rules for the Purchasing records | 9.2b.md | 15.5 |
| 9.3 | 9.3 Cost and quantity rules | 9.3.md | 0.9 |
| 9.4 | 9.4 Compliance screens | 9.4.md | 2.8 |
| 9.5 | 9.5 Edit preservation | 9.5.md | 0.5 |
| 9.6 | 9.6 Aerospace quality and contract data deliverables | 9.6.md | 2.0 |
| 9.7 | 9.7 Vendor and subcontractor qualification | 9.7.md | 1.4 |
| 9.8 | 9.8 Award record, release checklist and approval authority | 9.8.md | 3.2 |
| 9.8a | 9.8a Package terms and payment terms | 9.8a.md | 1.8 |
| 9.9 | 9.9 After release: records and the boundary with the ERP | 9.9.md | 1.9 |
| 9.10 | 9.10 Supplier quality and performance | 9.10.md | 1.7 |
| 9.11 | 9.11 Purchasing-system criteria map | 9.11.md | 1.4 |
| 10 | 10. AI integration layer | 10.md | 1.1 |
| 10.0 | 10.0 AI connectors | 10.0.md | 16.0 |
| 10.1 | 10.1 Gateway contract | 10.1.md | 4.6 |
| 10.2 | 10.2 Prompt assets | 10.2.md | 0.6 |
| 10.2a | 10.2a Dynamic prompt templates for every AI call | 10.2a.md | 4.6 |
| 10.3 | 10.3 Inputs | 10.3.md | 0.7 |
| 10.4 | 10.4 Output validation | 10.4.md | 0.9 |
| 10.5 | 10.5 Cost, limits and audit | 10.5.md | 1.7 |
| 10.6 | 10.6 Ask AI | 10.6.md | 1.9 |
| 10.6a | 10.6a Help assistant | 10.6a.md | 1.2 |
| 10.7 | 10.7 AI evaluation kit | 10.7.md | 2.5 |
| 11 | 11. Security, pages, testing and delivery | 11.md | 0.2 |
| 11.1 | 11.1 Security | 11.1.md | 6.5 |
| 11.2 | 11.2 Pages | 11.2.md | 3.9 |
| 11.2a | 11.2a Interface standards | 11.2a.md | 6.5 |
| 11.3 | 11.3 Testing | 11.3.md | 1.2 |
| 11.3 AT-I | 11.3 Testing – AT-I tests | 11.3_AT-I.md | 3.4 |
| 11.3 AT-W | 11.3 Testing – AT-W tests | 11.3_AT-W.md | 3.4 |
| 11.3 AT-E | 11.3 Testing – AT-E tests | 11.3_AT-E.md | 22.8 |
| 11.3 AT-F | 11.3 Testing – AT-F tests | 11.3_AT-F.md | 2.8 |
| 11.3 AT-S | 11.3 Testing – AT-S tests | 11.3_AT-S.md | 2.3 |
| 11.3 AT-T | 11.3 Testing – AT-T tests | 11.3_AT-T.md | 20.2 |
| 11.3 AT-P | 11.3 Testing – AT-P tests | 11.3_AT-P.md | 16.8 |
| 11.3 AT-SC | 11.3 Testing – AT-SC tests | 11.3_AT-SC.md | 5.5 |
| 11.3 AT-ROM | 11.3 Testing – AT-ROM tests | 11.3_AT-ROM.md | 6.6 |
| 11.3 AT-X | 11.3 Testing – AT-X tests | 11.3_AT-X.md | 3.9 |
| 11.3 AT-V | 11.3 Testing – AT-V tests | 11.3_AT-V.md | 1.8 |
| 11.3 AT-C | 11.3 Testing – AT-C tests | 11.3_AT-C.md | 9.8 |
| 11.3 AT-A | 11.3 Testing – AT-A tests | 11.3_AT-A.md | 2.8 |
| 11.3 AT-CP | 11.3 Testing – AT-CP tests | 11.3_AT-CP.md | 2.8 |
| 11.3 AT-ST | 11.3 Testing – AT-ST tests | 11.3_AT-ST.md | 2.8 |
| 11.3 AT-R | 11.3 Testing – AT-R tests | 11.3_AT-R.md | 3.4 |
| 11.3 AT-SQ | 11.3 Testing – AT-SQ tests | 11.3_AT-SQ.md | 1.8 |
| 11.3 AT-Q | 11.3 Testing – AT-Q tests | 11.3_AT-Q.md | 4.5 |
| 11.3 AT-G | 11.3 Testing – AT-G tests | 11.3_AT-G.md | 3.9 |
| 11.3 AT-AI | 11.3 Testing – AT-AI tests | 11.3_AT-AI.md | 5.5 |
| 11.3 AT-SB | 11.3 Testing – AT-SB tests | 11.3_AT-SB.md | 2.3 |
| 11.3 AT-LOS | 11.3 Testing – AT-LOS tests | 11.3_AT-LOS.md | 2.3 |
| 11.3 AT-TM | 11.3 Testing – AT-TM tests | 11.3_AT-TM.md | 1.8 |
| 11.3 AT-NP | 11.3 Testing – AT-NP tests | 11.3_AT-NP.md | 2.3 |
| 11.3 AT-CY | 11.3 Testing – AT-CY tests | 11.3_AT-CY.md | 1.8 |
| 11.3 AT-CC | 11.3 Testing – AT-CC tests | 11.3_AT-CC.md | 2.3 |
| 11.3 AT-RET | 11.3 Testing – AT-RET tests | 11.3_AT-RET.md | 1.8 |
| 11.3 AT-SQA | 11.3 Testing – AT-SQA tests | 11.3_AT-SQA.md | 2.3 |
| 11.3 AT-UI | 11.3 Testing – AT-UI tests | 11.3_AT-UI.md | 7.7 |
| 11.3 AT-RP | 11.3 Testing – AT-RP tests | 11.3_AT-RP.md | 8.8 |
| 11.3 AT-CS | 11.3 Testing – AT-CS tests | 11.3_AT-CS.md | 2.3 |
| 11.4 | 11.4 Delivery plan | 11.4.md | 3.4 |
| 11.5 | 11.5 Open items | 11.5.md | 10.4 |
| 11.6 | 11.6 Non-functional requirements | 11.6.md | 18.3 |
| 12 | 12. Build plan in AI-sized blocks | 12.md | 0.6 |
| 12.1 | 12.1 Rules every block follows | 12.1.md | 2.0 |
| 12.2 | 12.2 Repository layout (each block lives in one or two folders) | 12.2.md | 1.1 |
| 12.3 | 12.3 Block prompt (paste at the start of each coding chat) | 12.3.md | 0.9 |
| 12.4 | 12.4 The blocks | 12.4.md | 44.7 |
| Appendix A | Appendix A. Workflow Design products (source documents) | Appendix_A.md | 6.2 |
| Appendix B | Appendix B. Accepted defaults register | Appendix_B.md | 30.4 |
| Appendix C | Appendix C. Source prompts and user guide | Appendix_C.md | 1.4 |
| C1 | C1 AI-Assisted Construction Estimating Prompt | C1.md | 21.6 |
| C2 | C2 AI Drawing Takeoff Prompt | C2.md | 9.6 |
| C3 | C3 Federal Contract Purchasing and Submittal Master Prompt | C3.md | 31.6 |
| C4 | C4 Construction AI Prompt Suite: User Guide | C4.md | 40.5 |
| Appendix D | Appendix D. Workflow Design content for the build | Appendix_D.md | 0.6 |
| D1 | D1 Contract-routing table (A2, Product 2 §A) | D1.md | 4.2 |
| D2 | D2 Pricing branches (A2, Product 2 §B) | D2.md | 4.1 |
| D3 | D3 Step-by-step operating table (A3, Product 2 §C) | D3.md | 24.1 |
| D4 | D4 Parallel work, gates and reopening (A3, Product 2) | D4.md | 1.6 |
| D5 | D5 Workflow tests WT-1 to WT-3 (A5, Product 4) | D5.md | 13.8 |
