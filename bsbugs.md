# bsbugs – BidSuite bug and fix list

**Purpose:** the running list of bugs, gaps and rough edges found while testing or using BidSuite,
kept so they can be fixed in a later block. Anyone (people, volunteer testers, or any Claude chat or
coding session) logs what they find here instead of fixing it on the spot. A coding session that picks
an item up fixes it in its own block and pull request, then marks the item Fixed with the PR number.

**How to log an item**
- Add it under **Open**, with the next free ID (BS-001, BS-002, …). Never reuse or renumber an ID.
- Say where it happens (page or URL path, release), what you saw, and what you expected.
- Record only what was actually seen. If something is a guess, say so.
- No passwords, keys, customer data, CUI or real bid data in this file: it is in the repository.
- When fixed, move the item to **Fixed** and add the date and PR number. Don't delete items.

**Severity:** High = blocks testing or loses data · Medium = wrong result or missing function with a
workaround · Low = wording, display or convenience.

## Open

### BS-001 – No sign-out link on most pages (Medium)
- Found: 2026-12-21, v1.0.2 test instance, by the system owner.
- Where: Administration and every other page outside the sign-in screens (for example
  `/administration/`, `/administration/accounts/`, company settings pages).
- Seen: the only Sign out button is in `app/core/templates/allauth/layouts/base.html`, so it shows only
  on the sign-in, password and MFA pages. To sign out, a person must type `/accounts/logout/`.
- Expected: a visible Sign out control (POST to `account_logout`) on every signed-in page.
- Note: the app pages have no shared layout template, so the fix likely needs one shared header
  include or base template for signed-in pages.

### BS-002 – "Changed by" shows a number instead of a name (Low)
- Found: 2026-12-21, v1.0.1/v1.0.2 test instance.
- Where: Timing settings history (`/administration/company/timing/`) shows "Changed by: 3";
  Cost-code system history shows "Person 3"; threshold and ROM requests show "asked by person 3".
- Expected: the account's user name or full name, as the role-defaults history shows.

### BS-003 – Administration explanation text mentions inputs that are already entered (Low)
- Found: 2026-12-21, v1.0.2 test instance.
- Where: `/administration/`, the paragraph under "Missing inputs".
- Seen: it always says "Until the SAM.gov re-check window is entered, no PO or subcontract can be
  released", even after the window is set (30 days) and no longer listed as missing.
- Expected: show each explanation sentence only when its input is still missing.

## Fixed

_(none yet)_
