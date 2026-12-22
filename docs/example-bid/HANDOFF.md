# Handoff – BidSuite example federal bid and test run (2026-12-21)

## Task
- Goal: fictitious federal sealed bid (XX9999-27-B-0001, lab HVAC/utilities, ~$1.5–3M) driven live through BidSuite solicitation → award; tester script + automated tests; log interface/functional issues in `bsbugs.md`; interface redesign proposal; decisions/assumptions document.
- Why: functional + interface verification of v1.0.2, and a worked user example of a bid from solicitation to award.

## Status
- Done (PR #201, branch `example-federal-lab-bid`, NOT merged; merge only on user's "merge"):
  - `docs/example-bid/`: package PDFs (tools/data.py → tools/build_package.py), README, TESTER_SCRIPT.md (EX-01..EX-32), BID_DECISIONS.md (facts/fabrications/assumptions/step log/estimate inputs).
  - `tests/test_example_bid_federal_lab.py`: 6 pass, 3 xfail(strict) pinning BS-006/007/008. ruff + mypy clean.
  - `bsbugs.md`: BS-004..BS-022 + "Design proposal: interface update (BS-UI-1)", phases UI-1..UI-5.
- Live instance https://34.41.211.184 (Test mode, 2FA waived, v1.0.2). Bid PMI-27-002 (id decef0bd-e306-4025-8476-b3333894bc38) filled through estimate, markups, T10, wage decision FL-TEST-0099 Mod 0 + Mod 1. PMI-27-001 stuck (BS-008), left as evidence.
- Remaining: review, price approval, release, award, closeout (TESTER_SCRIPT Parts H–I) – blocked by BS-006.

## Blocker
- BS-006: steps 0–9 cannot be started from UI (try_accept needs In progress; start_step only wired for step 10). Bid never leaves HOLD. User chose "keep testing what works, no fix PR now". Suggested next block: "Start this step" button + view, then flip the BS-006 xfail.

## Key decisions (why)
- All data fictitious (agency FTRA, solicitation XX9999…) – repo is public.
- Q4 must be exactly "Lump sum / FFP" – free text breaks G-4 (BS-008).
- Welder mapped to Pipefitter wage class (WD has no welder); HEX-7 at Q-LAB-1 $5,400, Low confidence; markup base typed 979,015.60 (BS-009); unit-price/option lines entered as takeoff lines (no -EST creation).
- Size standard $19.0M NAICS 238220 verified on eCFR 2026-12-21 (only real fact besides FAR/CFR citations).

## Failed approaches
- Typed Q4 free text → G-4 permanently failed → use registered payment type wording.
- git tag push / gh API ref create → proxy 403 → create release via user's GitHub tab.
- fetch() to upload-check endpoints → 404 → click page buttons.
- Takeoff formula with other operators → refused → only `+` and `x` with dimensions.
- % markup rows without base → Unknown → type base by hand.

## Rules
- Follow CLAUDE.md: block per session, design sections only, PR per block, BLOCKNOTES entry, bsbugs.md numbering (next free: BS-023), sign-in/rules/installer blocks need second reviewer.
- Never type passwords; user enters them. Accounts: test.estimator, test.reviewer, test.officer (+ admin).
- Release: tag via GitHub UI if push blocked; server `sudo bidsuite update`.
- Regenerate package: `python3 docs/example-bid/tools/build_package.py [--award-amount N]`; rebuild changes PDF timestamps only – don't commit unless content changed.
- Tests: `uv run pytest tests/test_example_bid_federal_lab.py` (~3 min).

## User decisions
- 2FA off, Test mode only (B116, v1.0.2).
- Test suite = tester script + automated tests; drive live; public repo folder; small ~$1.5–3M.
- On BS-006: "1" = keep testing, no fix PR now.
