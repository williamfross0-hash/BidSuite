# AT-UI4 bid-team task test and Phase 7 pilot: checklist (B85)

Status: **Not verified.** People run this. Nothing in this file is a result until the
facilitator fills in the logs below and the Bid Manager accepts the result.

Sources: design 11.3 AT-UI4 ("At the pilot, bid-team members who did not build the program
complete a SAMPLE bid of each bid type from start to release, and a SAMPLE service quote,
using the in-program Help only; every place a person gets stuck is recorded and fixed or
logged as an open item before go-live; the Bid Manager accepts the result") and 11.4 Phase 7
("pilot on one closed construction bid and one closed service quote, and the bid-team task
test on a SAMPLE bid of each bid type (AT-UI4)").

SAMPLE data only. No customer document, bid data, CUI, FCI or key goes into this file, the
repository or the stuck-point log.

## 1. Before the session

- [ ] A pilot install, not the production install, on the release under test (record the
      release tag here: ________). Work types: construction bids and service quotes both on.
- [ ] One business unit and one company threshold tier set and approved, so each bid takes
      its tiers at bid start (gate G-1).
- [ ] Accounts for the testers, each with the designations the step needs: Compliance
      Officer, Bid Manager, Bid Coordinator, Contracts Lead, Estimator, Second Reviewer,
      Pricing Approver, Authorized Official. The Second Reviewer is never the preparer.
- [ ] Testers did not build BidSuite. The facilitator watches and records, and does not
      help: the testers use the in-program Help only.
- [ ] Practice bids (11.2a) are available for warm-up. They are SAMPLE bids that can never be
      submitted or released, so the five cases below are started as ordinary bids on the
      pilot install (see open question Q1).

## 2. The five cases

Each case starts with the SAMPLE start data below. tests/test_b85_pilot.py checks that each
one starts on a fresh install with the bid type shown. The automated walk named in the last
column takes the same kind of bid along the same path, so the facilitator can compare.

| Case | Bid number | Bid type | Start data (funding source; DoD buyer; DFARS clauses) | Done when | Automated walk |
|---|---|---|---|---|---|
| 1 | PILOT-SAMPLE-COM | Commercial | Private; No; No | Released (SUBMITTED with receipt) | test_at_e3 (GMP rules) |
| 2 | PILOT-SAMPLE-STL | State and local | StateLocal; No; No | Released (SUBMITTED with receipt) | test_at_e29 |
| 3 | PILOT-SAMPLE-FED | Federal | DirectFederal; No; No | Released (SUBMITTED with receipt) | test_at_e1 |
| 4 | PILOT-SAMPLE-DEF | Defense | DirectFederal; Yes; Yes | Released (SUBMITTED with receipt) | test_at_e2 |
| 5 | PILOT-SAMPLE-SVC | Commercial service quote | Private; No; No | Quote letter generated, T12-S all passed | test_at_sq1, test_at_e30 |

For each case the tester:

- [ ] starts the bid (or service quote) from the bid wizard with the start data above;
- [ ] works steps 0 to 9, or for the quote the 7.11 path to the T12-S checklist;
- [ ] clears every HOLD reason on the bid page, using only what the page and Help say;
- [ ] records the 21 release checks (T12), with checks that do not apply to the bid type as
      N/A with the reason the Contracts Lead confirms;
- [ ] has the Authorized Official submit with a SAMPLE receipt file (cases 1 to 4).

## 3. Stuck-point log

One row for every place a person gets stuck: stopped, asked for help, went to the wrong
page, or needed more than one try. Each row ends either Fixed (with the change) or Open item
(with its number) before go-live.

| No. | Case | Step or page | What the tester tried | Help topic used | Minutes lost | Fixed / Open item |
|---|---|---|---|---|---|---|
| | | | | | | |

## 4. Closed-bid pilot (11.4 Phase 7)

The pilot on one closed construction bid and one closed service quote uses the company's own
records on the company's install. Those records stay there: none of them is copied into this
file or the repository. Record only the outcome:

- [ ] Closed construction bid piloted (date, people, open items raised): ________
- [ ] Closed service quote piloted (date, people, open items raised): ________

## 5. Known gaps testers will meet

Tell testers before the session, so a known gap is not logged as a new stuck point:

- Steps 0 to 9 show "Not verified (... not built yet)" for the step tests the design lists
  in D3 that are not built; the step still accepts.
- The step 4 scope-map check and the step 6 reconciliation test (D3-S4, AT-S6) are not
  built; the automated walks stand in for them.
- No page makes a PO or subcontract package in Purchasing yet; flowdowns are added per
  package by a person, citing the T1 row (case 5 does not reach Purchasing).
- On the takeoff grid, picking a document in the split view reloads the page and loses rows
  typed but not saved (B83d2b2). Save rows before picking another document.

## 6. Acceptance

The Bid Manager accepts the result once every stuck point is Fixed or an Open item.

- Bid Manager: ________ Date: ________ Result: Accepted / Not accepted
- Signature: left blank for the Bid Manager.

## Open questions (TODO(design))

- Q1: AT-UI4 asks for SAMPLE bids "from start to release", but 11.2a practice bids can never
  be submitted or released, and the shipped practice samples cover Commercial, State and
  local and Federal only (no Defense, no service quote). Smallest option taken: the cases run
  as ordinary bids with SAMPLE data on a pilot install; practice bids are for warm-up.
