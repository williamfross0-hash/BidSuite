# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-14)

- **Last block merged into main:** B73c (PR #151).
- **Built and waiting to merge:** B74a, PR #153 (branch `claude/bidsuite-block-b74-dbiqdk`):
  retention clock, legal hold and purge (11.6, AT-RET1) and prime contract closeout (7.12a,
  AT-A3). Its BLOCKNOTES entry ends "Next: B74b".
- **B74 was split** at the plan (standing approval 2026-12-14): B74a (above); B74b contract
  changes after award, notice deadline, dispute hold, package revision gate and flowdown
  re-review (7.13, AT-CC1, AT-CC2); B74c AI task EST-17 Change impact and the Change bid
  version priced through 7.5 / 7.5b with steps 6 and 7 approvals (7.13 Pricing and Effects).
- **Next block:** B74b. Its full prompt is at the end of this note.
- **Other open PR:** #109 (`link/bid-takeoff-page`), a two-file follow-up to B39c that
  links the bid page to its Takeoff page. Its check passed on 2026-12-10. It is not a block;
  leave it alone unless Bill says otherwise.
- **Old `block/*` branches** from B01a to B84c show as unmerged only because main's early
  history was rewritten; their content is in main (each has a BLOCKNOTES entry). They are
  not open PRs and need no action.
- **Branch names:** a session may be told by its environment to work on a branch other
  than `block/<ID>` (B74a used `claude/bidsuite-block-b74-dbiqdk`). Use the branch the
  session is given, and name it in the PR and in this note.

## CI (lint-and-test)

- Main is green. From 2026-12-03 to 2026-12-13 about 25 runs failed on the first try and
  passed when re-run. The causes and the fix are in the BLOCKNOTES entry
  "CI fix (2026-12-14, not a design block)".
- A full run takes about 35 to 50 minutes (container tests build and install SAMPLE hosts).
- If a run still fails, read the job log before re-running. Re-run once only when the
  failure is a network refusal (Docker Hub, Ubuntu mirror, ghcr.io); otherwise fix it.

## How each block session works

1. Read `CLAUDE.md`, this note and the BLOCKNOTES entries the prompt names.
2. Merge the previous block's PR into main with a merge commit, titled
   "Merge block/<ID> (PR #<n>): <PR title>", once its lint-and-test check is green.
   If BLOCKNOTES.md conflicts, keep both entries in order. If its check failed, fix it on
   that block branch first.
3. Create `block/<ID>` from main (or use the branch the session is given) and build only
   that block, in its allowed folders.
4. Run what CI runs: `uv run ruff check .`, `uv run ruff format --check .`,
   `uv run mypy app tests manage.py deploy/release_manifest.py`, the block's tests and the
   tests of the blocks it touches. Docker may be missing or rate-limited in a session: say so
   and leave the container tests to CI.
5. Write the BLOCKNOTES entry (15 lines or fewer, ending "Next: <block>").
6. Update this note on the block branch: "Where the build stands" and the next block's full
   prompt.
7. Push, open a PR into main (repository PR format), and wait for lint-and-test.
8. End the report with the next block's full prompt in a code block.

## Standing decisions

- Do not invent facts. Anything not confirmed is "Unknown" or "Not verified".
- SAMPLE data only. No bid data, customer documents, CUI, FCI or keys in the repository,
  fixtures, logs or AI sessions.
- One block per session (design 12.1 rule 1). A block over about 6 files or 400 lines of
  new code is split (B74a, B74b ...) before coding; the session builds the first part and
  writes the prompt for the next.
- Questions mid-block (Bill, 2026-12-14): the session does not stop to ask. When the design
  is silent, or the work needs a file outside the block's allowed folders, it takes the
  smallest option that fits the design, marks `TODO(design)` and lists it in its
  BLOCKNOTES entry and the PR.
- Every block ends in a PR that a person reviews. The installer, sign-in and rules-engine
  blocks need a second reviewer.

## Next block prompt

```
You are coding block B74b – Contract changes after award: record, notice deadline, legal hold on a dispute, package revisions and flowdown re-review – of BidSuite Web (repository williamfross0-hash/bidsuite).

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md.
2. Merge PR #153 (B74a, branch claude/bidsuite-block-b74-dbiqdk) into main with a merge commit titled "Merge block/B74a (PR #153): <PR title>", once its lint-and-test check is green. If BLOCKNOTES.md conflicts, keep both entries in order. If the check failed, fix it on that branch first.
3. Create branch block/B74b from main (or use the branch your session is given, and name it in the PR).

Goal: 7.13 contract changes after award. Each change to an awarded contract gets a contract_change record: source (modification such as SF 30 or the owner's form, change order or directive, differing site condition notice, company-identified change, or a prime's change to the company's subcontract); clause (a T1 row) and the notice deadline the clause states, as a regulatory_check (Unknown when the clause states none), notifying its owner at the 11.6 intervals (note: app/estimating/deadlines.run only notifies bids in HOLD, READY or SUBMITTED today); status (Identified, Notice sent, Pricing, Proposal or request for equitable adjustment submitted, Negotiating, Executed, Disputed or claim, Withdrawn, Closed); Disputed or claim puts the contract on legal hold through app.core.retention.set_hold (B74a). A PO or subcontract revision (9.9, B53b2 change orders) names the contract_change it comes from or states that it is company-initiated; a revision caused by a change cannot reach READY FOR AUTHORIZED RELEASE until the change is Executed or the Authorized Official approves the release at risk with an amount cap (9.1). When a change alters a clause, the Flowdowns sheet (B44b) is re-reviewed for every affected package. Also switch the B8 record pack (app/estimating/recordpack.py) from the fixed "Unknown" retention end date to app.core.retention.retention_end. Leave for B74c: AI task EST-17 Change impact (7.8, 10.2a) and the bid version of kind Change priced through 7.5 / 7.5b with steps 6 and 7 approvals.
Done when: AT-CC1 and AT-CC2 pass (each one named test).
Depends on: B74a, B53b2, B44b, B62b, B58a, B49 (all merged once step 2 is done).
Allowed folders: app/estimating, app/purchasing (9.9 revision link, release gate, flowdown re-review), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Name in the plan any other file you change.
Design text: read only these files in docs/design/sections/: 7.13.md, 9.9.md, 9.1.md, 11.6.md (Deadline notifications; Retention and purge), 11.3_AT-CC.md, 4D.4.md (D regulatory_check). Use INDEX.md to find the Flowdowns sheet section and any other section these point to. Never open SDD_v10.1.md.
Contracts you must use unchanged: app/estimating/contracts.py, app/purchasing/contracts.py, app/core/contracts.py.
Notes from earlier blocks: the BLOCKNOTES.md entries B74a, B53b2, B44b, B62b, B58a, B49 and "CI fix (2026-12-14, not a design block)".
Repository tree: list it yourself (no file contents).
Limits: about 6 files and 400 lines of new code. If the work needs more, split it (B74b1, B74b2 ...) before coding, build the first part in this session and write the prompt for the next.
Questions: do not stop to ask. Where the design is silent or a file outside the allowed folders is needed, take the smallest option that fits the design, mark TODO(design), and list it in the BLOCKNOTES entry and the PR (Bill's standing decision, 2026-12-14).
Deliver: new files in full, migrations if models change, pytest tests, ruff check, ruff format and mypy clean as in .github/workflows/ci.yml, and a BLOCKNOTES entry of 15 lines or fewer ending "Next: <block>" (B74c unless you split further).
Finish: update claude/BidSuite_Handoff.md on your branch (where the build stands, open PRs, the next block's full prompt, which for B74c covers EST-17 with its template, schema and template test, and the Change bid version), push, open a PR into main, and wait for its lint-and-test check. End your report with the next block's full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
