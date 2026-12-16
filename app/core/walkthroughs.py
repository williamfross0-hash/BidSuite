"""Walkthroughs (block B82c2; design 11.2a "Walkthroughs").

Help has a step-by-step walkthrough, run on a practice bid, for each main task: start a bid,
take off a sheet, enter takeoff lines by hand, level quotes, send supplier invitations,
release the bid and release a PO. Each step names the real page it uses (its URL name) and
links it for the person's practice bid; the pages are served by app/estimating/homepages.py.

TODO(design): 11.2a lists the tasks but not their steps: the steps below name the pages
BidSuite has for each task. A practice bid refuses submit, release and supplier messages
(11.2a, B82b2), so those walkthroughs stop at the refusal and say what a live bid does
there. There is no page for PO release yet (app/purchasing/release.py is a service only),
so its last step names no page.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.urls import reverse

START_PRACTICE = "Start a practice bid"


@dataclass(frozen=True)
class Step:
    does: str  # what the person does on the page
    page: str  # the page's URL name ("" = no page yet)
    grid: str = ""  # the grid key when the page is bid_grid
    link: str = ""  # URL name linked instead, when the page needs more than the bid
    refused: str = ""  # on a practice bid this step is refused; what a live bid does here


@dataclass(frozen=True)
class Walkthrough:
    key: str
    title: str
    steps: tuple[Step, ...]


WALKTHROUGHS: tuple[Walkthrough, ...] = (
    Walkthrough(
        "start-a-bid",
        "Start a bid",
        (
            Step(
                "Choose a SAMPLE bid and press Start a practice bid. A live bid starts "
                "from New bid (bid_new) instead.",
                "practice_bids",
            ),
            Step(
                "Read the bid page: its status in words, what it waits on and its steps.",
                "bid_page",
            ),
            Step("Check the bid type worked out from the routing.", "bid_type"),
            Step("Upload the bid documents.", "bid_documents"),
        ),
    ),
    Walkthrough(
        "take-off-a-sheet",
        "Take off a sheet",
        (
            Step("Upload the drawing sheets.", "bid_documents"),
            Step("Open Takeoff and pick a sheet from its list.", "takeoff_page"),
            Step(
                "Measure on the sheet in the viewer; open it from the Takeoff list.",
                "takeoff_sheet_viewer",
                link="takeoff_page",
            ),
            Step("Review the takeoff lines the measurements made.", "takeoff_grid"),
            Step("Run the takeoff QA checks.", "takeoff_qa"),
        ),
    ),
    Walkthrough(
        "takeoff-lines-by-hand",
        "Enter takeoff lines by hand",
        (
            Step("Open Takeoff.", "takeoff_page"),
            Step("Enter one line at a time, with every Takeoff Detail field.", "takeoff_line_new"),
            Step("Review the lines in the takeoff grid.", "takeoff_grid"),
            Step("Run the takeoff QA checks.", "takeoff_qa"),
        ),
    ),
    Walkthrough(
        "level-quotes",
        "Level quotes",
        (
            Step("Enter each supplier's quote on Quote leveling.", "bid_grid", grid="quotes"),
            Step(
                "Record each leveling adjustment with its basis.",
                "bid_grid",
                grid="level-adjustments",
            ),
            Step("Check which Item IDs the quotes cover.", "bid_grid", grid="quote-coverage"),
        ),
    ),
    Walkthrough(
        "send-supplier-invitations",
        "Send supplier invitations",
        (
            Step(
                "Add each supplier you invite on Quote invitations.", "bid_grid", grid="invitations"
            ),
            Step(
                "Write one message per supplier and press Send.",
                "bid_supplier_messages",
                refused="A practice bid refuses supplier messages. On a live bid, Send "
                "sends the message and it is kept on Sent messages (bid_sent_messages).",
            ),
        ),
    ),
    Walkthrough(
        "release-the-bid",
        "Release the bid",
        (
            Step("Record the release inputs.", "bid_release_inputs"),
            Step("Record each release check on the Release checklist.", "bid_grid", grid="release"),
            Step("Read what the bid still waits on, on the bid page.", "bid_page"),
            Step(
                "Submit the bid.",
                "bid_status",
                refused="A practice bid is never ready and refuses Submit. On a live bid, "
                "once nothing holds it, the bid is submitted here.",
            ),
        ),
    ),
    Walkthrough(
        "release-a-po",
        "Release a PO",
        (
            Step("Find the package on the Package index.", "bid_grid", grid="package"),
            Step("Upload the issuance evidence file.", "bid_documents"),
            Step(
                "Release the PO.",
                "",
                refused="A practice bid refuses PO release. On a live bid the package "
                "moves to Ready for authorized release when its release checklist "
                "passes, and is released with the issuance evidence file.",
            ),
        ),
    ),
)


def find(key: str) -> Walkthrough | None:
    return next((w for w in WALKTHROUGHS if w.key == key), None)


def url(step: Step, bid_id: uuid.UUID | None) -> str:
    """The step's page for this practice bid, or "" when it cannot be linked."""
    name = step.link or step.page
    if not name:
        return ""
    if name == "practice_bids":
        return reverse(name)
    if bid_id is None:
        return ""
    if name == "bid_grid":
        return reverse(name, args=[bid_id, step.grid])
    return reverse(name, args=[bid_id])
