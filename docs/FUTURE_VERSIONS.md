# BidSuite: notes for future versions

Ideas Bill has asked to keep for later releases. Nothing here is in the current design (SDD v10.1)
or built yet. Each item needs a design change before any block is written.

## Takeoff import from design and markup tools (asked 2026-12-18)

Import takeoff quantities from the files these programs already export, rather than opening their
native drawing files:

- Autodesk Revit: schedules exported as delimited text.
- Autodesk Civil 3D: quantity takeoff reports.
- AutoCAD: counts and Data Extraction tables saved to Excel or CSV.
- Bluebeam Revu: the Markups List exported to CSV or Excel.

Suggested shape (proposal, not decided):

- A column-mapping step that matches the file's columns to takeoff fields, saved per source tool.
- Imported rows enter as Not verified and a person accepts them row by row, like AI proposals.
- Each row keeps its source file and row for traceability; permanent Item IDs are assigned as usual.
- Reading .rvt or .dwg files directly is left out: it would need a cloud service outside the
  install, which does not fit CUI drawings.

Design change needed: 7.9 and 8.5 say the workbook round trips are the only imports.

## Faster first install: squash the database migrations (noted 2026-12-18)

The first install spends about 7 minutes on a small 2-vCPU server applying 155 database
migrations (about 2 minutes on a fast machine). No single migration dominates: Django rebuilds
its model state for each one. Squashing each app's migrations into one would cut this, but it
touches every installed site's migration history, the triggers added with RunSQL and the data
migrations, so it needs its own block, tested against an install and an update from 1.0.

