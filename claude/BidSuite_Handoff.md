# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-14)

- **Last block merged into main:** B73c (PR #151, merge commit d7f3997).
- **Built and waiting to merge:** B74a, PR from `block/B74` (see the PR for its number): contract
  change records, prime closeout, retention clock and legal hold (AT-CC1, AT-A3, AT-RET1). Its
  BLOCKNOTES entry "B74" ends "Next: B74b".
- **Next block:** B74b, EST-17 and the package-release rule (AT-CC2). Its full prompt is at the
  end of this note.
- **Other open PR:** #109 (`link/bid-takeoff-page`), a two-file follow-up to B39c that
  links the bid page to its Takeoff page. Its check passed on 2026-12-10 and it merges
  cleanly into main as of 2026-12-14. It is not a block; Bill decides when to merge it.
- **Old `block/*` branches** from B01a to B84c show as unmerged only because main's early
  history was rewritten; their content is in main (each has a BLOCKNOTES entry). They are
  not open PRs and need no action.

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
3. Create `block/<ID>` from main and build only that block, in its allowed folders.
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
You are coding block B74b – EST-17 Change impact and the contract-change release rule – of BidSuite Web (repository williamfross0-hash/bidsuite). It is the second part of B74 (B74a built the records, closeout, retention clock and legal hold).

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md.
2. The orchestrating session merges each block PR after its lint-and-test check is green; do not merge anything. If B74a's PR is not yet in main, branch from block/B74 instead and say so.
3. Create branch block/B74b from main (the branch name is explicitly authorised).

Goal: AI task EST-17 Change impact with its prompt template and schema (accepted rows by the Contracts Lead become the change's effects); a PO or subcontract revision (change order, 9.9) that names the contract_change it comes from or states it is company-initiated; a revision caused by a change cannot reach READY FOR AUTHORIZED RELEASE (re-release, 9.8) until the change is Executed or the Authorized Official approves the release at risk with an amount cap (9.1); when a change alters a clause, the Flowdowns sheet is re-reviewed for every affected package.
Done when: AT-CC2 passes (one named test) and the B74a tests still pass.
Depends on: B74a, B49b, B28, B53b2, B44b.
Allowed folders: app/estimating (effects record), app/ai (EST-17 template and schema), app/purchasing (change-order link, release rule, flowdown re-review: needed for AT-CC2, outside the B74 list, named here on purpose), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Name in the plan any other file you change.
Design text: read only these files in docs/design/sections/: 7.13.md, 7.8.md (row EST-17), 10.2a.md, 9.9.md, 9.1.md, 9.8.md (release checks), 11.3_AT-CC.md. Use INDEX.md for others. Never open SDD_v10.1.md.
Contracts you must use unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py, app/purchasing/contracts.py.
Notes from earlier blocks: BLOCKNOTES entries B74, B49b (template, schema, task and offer pattern for EST-16), B28a, B28b, B53b2, B44b, B52b.
Limits: about 6 files and 400 lines of new code. If it needs more, split (B74b1 EST-17, B74b2 the purchasing rule) and write the prompt for the rest.
Questions: do not stop to ask. Where the design is silent, take the smallest option that fits, mark TODO(design), list it in BLOCKNOTES and the PR.
Deliver: new files in full, migrations if models change, pytest tests, ruff check, ruff format and mypy clean as in .github/workflows/ci.yml, and a BLOCKNOTES entry of 15 lines or fewer ending "Next: <block>".
Finish: update claude/BidSuite_Handoff.md, push, open a PR into main (gh api REST), wait for lint-and-test (35 to 50 minutes). End your report with the next block's full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
