# BidSuite build handoff

This note lives in the repository (moved here from the Bids project's files on 2026-12-14,
by Bill's decision). Every block session reads it first and updates it on its block branch,
so the next session can start from the repository alone.

## Where the build stands (2026-12-14)

- **Last block merged into main:** B73b (PR #150, merge commit c8196c8).
- **Built and waiting to merge:** B73c, PR #151 (`block/B73c`): FASCSA screen, release
  check 21 and Purchasing check 15. Its BLOCKNOTES entry ends "Next: B74".
- **Next block:** B74, contract changes, prime closeout, EST-17, retention clock and legal
  hold (design 12.4). Its full prompt is at the end of this note.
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
You are coding block B74 – Contract changes, prime closeout, EST-17; retention clock and legal hold – of BidSuite Web (repository williamfross0-hash/bidsuite).

Start:
1. Read CLAUDE.md and claude/BidSuite_Handoff.md.
2. Merge PR #151 (block/B73c) into main with a merge commit titled "Merge block/B73c (PR #151): <PR title>", once its lint-and-test check is green. If BLOCKNOTES.md conflicts, keep both entries in order. If the check failed, fix it on block/B73c first.
3. Create branch block/B74 from main.

Goal: contract changes after award and prime contract closeout, AI task EST-17 with its prompt template, and the record-retention clock from final payment with legal hold.
Done when: AT-CC1, AT-CC2, AT-A3 and AT-RET1 pass (each one named test).
Depends on: B49, B28, B15, B12 (all merged).
Allowed folders: app/estimating, app/ai (EST-17 template and schema), app/core (retention clock and legal hold), tests, plus BLOCKNOTES.md and claude/BidSuite_Handoff.md. Name in the plan any other file you change.
Design text: read only these files in docs/design/sections/: 7.13.md, 7.12a.md, 7.8.md (row EST-17), 10.2a.md, 11.6.md (Retention and purge), 11.3_AT-CC.md, 11.3_AT-A.md (AT-A3), 11.3_AT-RET.md. Use INDEX.md to find any other section these point to. Never open SDD_v10.1.md.
Contracts you must use unchanged: app/estimating/contracts.py, app/core/contracts.py, app/ai/contracts.py.
Notes from earlier blocks: the BLOCKNOTES.md entries B49, B49b, B49c, B28a, B28b, B15a, B12a, B12b, B73c and "CI fix (2026-12-14, not a design block)".
Repository tree: list it yourself (no file contents).
Limits: about 6 files and 400 lines of new code. If the work needs more, split it (B74a, B74b ...) before coding, build B74a in this session and write the prompt for B74b.
Questions: do not stop to ask. Where the design is silent or a file outside the allowed folders is needed, take the smallest option that fits the design, mark TODO(design), and list it in the BLOCKNOTES entry and the PR (Bill's standing decision, 2026-12-14).
Deliver: new files in full, migrations if models change, pytest tests, ruff check, ruff format and mypy clean as in .github/workflows/ci.yml, and a BLOCKNOTES entry of 15 lines or fewer ending "Next: <block>".
Finish: update claude/BidSuite_Handoff.md on block/B74 (where the build stands, open PRs, the next block's full prompt), push block/B74, open a PR into main, and wait for its lint-and-test check. End your report with the next block's full prompt in a code block.
Use synthetic SAMPLE data only. Mark anything you cannot confirm from the design as Unknown or Not verified.
```
