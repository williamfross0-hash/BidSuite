"""The quick menu: every page a person's role covers, in one place (block B126; design 11.2a
"One map of the work", "Plain labels", "Only what the person can do"; bsbugs BS-005, BS-013,
BS-UI-1 phase UI-1).

The map is data (COMPANY, SETTINGS and BID below), so the menu, the "Go to it" links of the
hold reasons and the guided My Bids page (B127) all send a person to the same place.
tests/test_b126_quick_menu.py checks it against the URL list: a page added later without a
place in the menu fails that test.

- Two levels, grouped by the work and in the order of steps 0 to 10; the order never changes
  with use. What changes is only which groups are open (the page's own group and the current
  step's) and which are marked "Your role" (the person is accountable for one of its steps).
- A bid's groups stay in the menu on every page: the bid in the address, else the bid the
  person opened last (recent_view, 6.3), else their first open bid by due date.
- The menu grants nothing. A page the person's role cannot open at all is left out; every
  other rule is still checked by the page itself (4A).

TODO(design): 11.2a names a Bid Map and a home page but no menu; the grouping below is the
owner's request (2026-12-26), built from the step list (Appendix D3) and the 11.2 page list.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.urls import reverse

from app.core import defaults, notify, rom, thresholds
from app.core.access import DbRoleTable, is_administrator, is_user, person_id
from app.core.companysettings import work_type_enabled
from app.core.contracts import Designation
from app.core.models import User, WorkType
from app.estimating import (
    addendumdocs,
    deadlines,
    evaluation,
    home,
    missing,
    pricing,
    repricing,
    setaside,
    steps,
)
from app.estimating.contracts import BidType
from app.estimating.models import Bid, BidRouting, RecentView, StepDefinition, StepState
from app.estimating.reports import is_bid_manager
from app.estimating.search import bids_for

RECENT_BIDS = 6  # bids listed under "Switch bid"; the rest are on My Bids and in Find


@dataclass(frozen=True)
class Page:
    """One menu entry. grid: the register's key when the page is a register grid; code: the
    form number or gate shown as secondary text (11.2a "Plain labels")."""

    label: str
    name: str
    code: str = ""
    grid: str = ""


@dataclass(frozen=True)
class Group:
    key: str
    title: str
    steps: tuple[int, ...]  # the steps this group's work belongs to
    pages: tuple[Page, ...]


@dataclass(frozen=True)
class Link:
    label: str
    url: str
    code: str
    current: bool
    count: int = 0


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    links: tuple[Link, ...]
    open: bool
    note: str = ""  # the step's state in words
    state: str = ""  # done, now, stop or later: the mark beside the title
    mine: bool = False  # the person is accountable for one of its steps


@dataclass(frozen=True)
class Menu:
    top: tuple[Link, ...]
    bid: Bid | None
    in_bid: bool  # the page shown is one of this bid's pages
    bid_link: Link | None
    bid_sections: tuple[Section, ...]
    bids: tuple[Link, ...]
    sections: tuple[Section, ...]


BID: tuple[Group, ...] = (
    Group(
        "setup",
        "Set up the bid",
        (0, 1),
        (
            Page("Data handling", "bid_data_handling", "step 0"),
            Page("Confirm the bid type", "bid_type"),
            Page("Bid facts", "bid_facts", "G-17"),
            Page("Bid team", "bid_team"),
            Page("Move the due date", "bid_due_date"),
            Page("Record a change", "bid_record_change"),
            Page("Refresh from company settings", "bid_refresh", "G-10"),
            Page("Override the threshold tiers", "bid_threshold_override", "G-1"),
            Page("Create a new bid version", "bid_new_version", "G-11"),
        ),
    ),
    Group(
        "documents",
        "Documents",
        (2,),
        (
            Page("Documents", "bid_documents"),
            Page("Upload files", "bid_file_upload"),
            Page("Files to register", "bid_upload_checks"),
            Page("Document register", "bid_grid", "T2", "documents"),
            Page("Copy from the Master Library", "bid_library"),
        ),
    ),
    Group(
        "solicitation",
        "Solicitation",
        (2,),
        (
            Page("Compliance matrix", "bid_grid", "T1", "compliance"),
            Page("RFI log", "bid_grid", "T8", "rfi"),
            Page("Bid calendar", "bid_grid", "T3", "calendar"),
        ),
    ),
    Group(
        "contract",
        "Contract checks",
        (3,),
        (
            Page("Regulation baseline", "bid_regulation_baseline", "G-6"),
            Page("Regulatory checks", "bid_regulatory_checks", "G-6"),
            Page("Wage decisions and rates", "bid_wage_decisions", "G-5"),
            Page("Limit on subcontracting", "bid_subcontracting_limit", "G-18"),
            Page("State certifications and goals", "bid_state_requirements"),
            Page("Contract terms checklist", "bid_contract_terms"),
        ),
    ),
    Group(
        "takeoff",
        "Scope and takeoff",
        (4,),
        (
            Page("Takeoff", "takeoff_page"),
            Page("Takeoff intake", "takeoff_intake"),
            Page("Sheet register", "takeoff_register"),
            Page("Enter lines in a grid", "takeoff_grid"),
            Page("Enter one line", "takeoff_line_new"),
            Page("Your takeoff columns", "takeoff_values"),
            Page("Data feed for Excel", "takeoff_feeds"),
            Page("Linked totals", "takeoff_linked_totals"),
            Page("Legends and schedules", "takeoff_legends"),
            Page("Takeoff QA checks", "takeoff_qa"),
            Page("Upload a takeoff workbook", "takeoff_workbook_upload"),
            Page("Trade packages", "bid_grid", "", "trade-packages"),
            Page("Scope assignments", "bid_grid", "G-12", "scope-assignments"),
            Page("Exclusions", "bid_grid", "", "exclusions"),
            Page("Allowances", "bid_grid", "", "allowances"),
            Page("Unresolved scope", "bid_grid", "", "unresolved-scope"),
        ),
    ),
    Group(
        "quotes",
        "Quotes",
        (5,),
        (
            Page("Quote invitations", "bid_grid", "", "invitations"),
            Page("Supplier messages", "bid_supplier_messages"),
            Page("Sent messages", "bid_sent_messages"),
            Page("Quote leveling", "bid_grid", "T7", "quotes"),
            Page("Leveling adjustments", "bid_grid", "T7", "level-adjustments"),
            Page("Quote coverage by Item ID", "bid_grid", "", "quote-coverage"),
            Page("ROM estimates per package", "bid_rom", "G-13"),
            Page("Quote flowdown exceptions", "bid_grid", "", "flowdown-exceptions"),
            Page("Quote distribution log", "bid_grid", "", "quote-distribution"),
        ),
    ),
    Group(
        "estimate",
        "Estimate and price",
        (6,),
        (
            Page("Estimate", "bid_grid", "T5", "estimate"),
            Page("Pricing inputs", "bid_pricing_inputs", "G-4"),
            Page("Indirects and markups", "bid_grid", "T6", "markups"),
            Page("Cost Summary (trial)", "bid_cost_summary"),
            Page("Bid-form reconciliation", "bid_grid", "T10", "bidform"),
            Page("Cost elements and indirect rates", "bid_cost_proposal", "G-16"),
            Page("Cost data and certificate", "bid_cost_data", "G-16"),
            Page("Estimate workbook", "bid_workbook"),
        ),
    ),
    Group(
        "review",
        "Risk and review",
        (7,),
        (
            Page("Risk log", "bid_grid", "T9", "risks"),
            Page("Checkpoint summary", "bid_checkpoint"),
            Page("AI review panel", "bid_ai"),
            Page("Reports on this bid", "bid_reports"),
        ),
    ),
    Group(
        "package",
        "Buyer's package",
        (8,),
        (
            Page("Package index", "bid_grid", "T11", "package"),
            Page("Forms", "bid_forms"),
            Page("Outputs", "bid_outputs"),
            Page("Past performance", "bid_past_performance"),
            Page("Qualifications and substitutions", "bid_grid", "", "qualifications"),
            Page("Clarifications and exclusions draft", "bid_qualifications_draft"),
        ),
    ),
    Group(
        "release",
        "Release and submit",
        (9,),
        (
            Page("Release inputs", "bid_release_inputs", "G-7"),
            Page("Release checklist", "bid_grid", "T12", "release"),
            Page("All release checks", "bid_release_checks", "T12"),
            Page("Submit or record the result", "bid_status"),
        ),
    ),
    Group(
        "award",
        "Award, purchasing, closeout",
        (10,),
        (
            Page("Award setup", "bid_award_setup", "G-14"),
            Page("PO and subcontract packages", "bid_packages", "G-15"),
            Page("Contract changes", "bid_contract_changes"),
            Page("Pay applications", "bid_pay_applications"),
            Page("Suppliers and quotes", "bid_purchasing_work:suppliers"),
            Page("Award record", "bid_purchasing_work:award"),
            Page("Package reviews", "bid_purchasing_work:reviews"),
            Page("Receipts and closeout", "bid_purchasing_work:closeout"),
            Page("Submittal checks", "bid_submittal_checks"),
            Page("Closeout and lessons", "bid_closeout", "step 10"),
            Page("Contract closeout", "bid_contract_closeout"),
        ),
    ),
)
SERVICE = Group(
    "service",
    "Service quote",
    (),
    (
        Page("Quote and price", "service_quote"),
        Page("Lines", "service_quote_lines", "T5-S"),
        Page("Catalog steps", "service_quote_catalog"),
        Page("Cleaning trials", "service_quote_trials"),
        Page("Deliverables", "service_quote_deliverables"),
        Page("Release and quote letter", "service_quote_release"),
    ),
)

# Company settings and administration (Administrators; some pages also Compliance Officers).
SETTINGS: tuple[Group, ...] = (
    Group(
        "company",
        "Company",
        (),
        (
            Page("Business units", "business_units"),
            Page("Work types", "work_types"),
            Page("Role defaults", "role_defaults"),
            Page("Company records", "company_records"),
            Page("Defaults", "defaults"),
            Page("Changes waiting for approval", "default_requests"),
            Page("Timing settings", "timing"),
            Page("Generate settings with AI", "company_setup_ai"),
        ),
    ),
    Group(
        "eligibility",
        "Registration and compliance",
        (),
        (
            Page("Registration", "registration"),
            Page("Size status by NAICS code", "size_status"),
            Page("Socioeconomic certifications", "certifications"),
            Page("CMMC detail by business unit", "cmmc"),
            Page("Licences", "licences"),
            Page("Bonding", "bonding"),
            Page("Supplier qualification", "purchasing_qualification_requirements"),
        ),
    ),
    Group(
        "pricing",
        "Pricing and approvals",
        (),
        (
            Page("Approval thresholds", "thresholds"),
            Page("Labor rate card", "rate_cards:labor"),
            Page("Service process rate card", "rate_cards:service"),
            Page("Production rates", "production_rates"),
            Page("Labor rates by year", "year_rates"),
            Page("Cost Summary scopes", "work_scopes"),
            Page("Standard markup bases", "markup_bases"),
            Page("ROM settings", "rom_settings"),
            Page("Cost-code system", "cost_codes"),
        ),
    ),
    Group(
        "templates",
        "Takeoff and templates",
        (),
        (
            Page("Takeoff intake defaults", "takeoff_intake_defaults"),
            Page("Scale presets", "takeoff_scale_presets"),
            Page("Saved tools", "takeoff_tool_sets"),
            Page("Takeoff columns", "takeoff_columns"),
            Page("Takeoff data feed", "takeoff_feed_setting"),
            Page("Assembly templates", "takeoff_assemblies"),
            Page("Publish to the Master Library", "library_publish"),
            Page("Form mapper", "form_mapper"),
            Page("Shared grid views", "grid_views_shared"),
            Page("Threshold table", "thresholds_page"),
            Page("Help topics", "help_topics_admin"),
        ),
    ),
    Group(
        "system",
        "People and system",
        (),
        (
            Page("Accounts", "accounts"),
            Page("AI connectors", "ai_connectors"),
            Page("Install settings", "install_settings"),
            Page("Production mode", "production_mode"),
            Page("Backups", "backups"),
            Page("System and versions", "system"),
            Page("Configuration review", "config_review"),
        ),
    ),
)

# A page opened from another page (one record, one screen of a wizard): the menu marks the
# page it belongs to. "<name>" alone, or "<name>:<grid>" for a register grid.
PARENTS: dict[str, str] = {
    "bid_start_screen": "bid_new",
    "bid_late_change": "approvals",
    "bid_rate": "bid_page",
    "bid_reprice": "bid_page",
    "bid_copied": "bid_page",
    "bid_start_step": "bid_page",
    "bid_start_ready": "bid_page",
    "bid_grid_paste": "bid_grid",
    "bid_pay_application": "bid_pay_applications",
    "bid_item": "bid_page",
    "bid_regulatory_check": "bid_regulatory_checks",
    "bid_wage_decision": "bid_wage_decisions",
    "bid_rom_new": "bid_rom",
    "bid_rom_plug": "bid_rom",
    "bid_package": "bid_packages",
    "takeoff_scale_check": "takeoff_register",
    "takeoff_replace_set": "takeoff_register",
    "takeoff_sheet_viewer": "takeoff_page",
    "takeoff_sheet_markups": "takeoff_page",
    "takeoff_sheet_spaces": "takeoff_page",
    "takeoff_sheet_tables": "takeoff_page",
    "takeoff_sheet_symbols": "takeoff_page",
    "takeoff_sheet_comparison": "takeoff_page",
    "takeoff_sheet_live": "takeoff_page",
    "takeoff_viewer_choices": "takeoff_page",
    "takeoff_bid_tools": "takeoff_page",
    "takeoff_tag_count": "takeoff_page",
    "takeoff_sheet_changes": "takeoff_register",
    "takeoff_workbook_review": "takeoff_workbook_upload",
    "takeoff_tool_set": "takeoff_tool_sets",
    "takeoff_workbook_upload_report": "takeoff_workbook_upload",
    "takeoff_line": "takeoff_grid",
    "takeoff_line_expand": "takeoff_grid",
    "service_quote_line": "service_quote_lines",
    "report_schedule": "report_schedules",
    "walkthrough": "walkthroughs",
    "help_topic": "help",
    "ask_ai_conversation": "ask_ai",
    "account_detail": "accounts",
    "help_topics_admin_one": "help_topics_admin",
    "default_detail": "defaults",
    "business_unit_detail": "business_units",
    "threshold_unit": "thresholds",
    "rate_card_new": "rate_cards",
    "year_rates_new": "year_rates",
    "form_mapper_form": "form_mapper",
    "account_change_password": "preferences",  # pragma: allowlist secret
}

# Where each hold is cleared (BS-013). A gate not listed has no page of its own that clears
# it: its reason text on the bid page says what does.
GATE_PAGES: dict[str, str] = {
    "G-1": "bid_threshold_override",
    "G-2": "bid_team",
    "G-4": "bid_pricing_inputs",
    "G-5": "bid_wage_decisions",
    "G-6": "bid_regulatory_checks",
    "G-7": "bid_release_inputs",
    "G-8": "bid_closeout",
    "G-10": "bid_refresh",
    "G-11": "bid_new_version",
    "G-12": "bid_grid:scope-assignments",
    "G-13": "bid_rom",
    "G-14": "bid_award_setup",
    "G-15": "bid_packages",
    "G-16": "bid_cost_proposal",
    "G-18": "bid_subcontracting_limit",
}
RELEASE_PAGE = "bid_grid:release"
FACTS_PAGE = "bid_facts"
# The first page to open for each step's work (the group's other pages are in the menu).
STEP_PAGES: dict[int, str] = {
    0: "bid_data_handling",
    1: "bid_type",
    2: "bid_grid:compliance",
    3: "bid_regulatory_checks",
    4: "takeoff_page",
    5: "bid_grid:quotes",
    6: "bid_grid:estimate",
    7: "bid_checkpoint",
    8: "bid_grid:package",
    9: "bid_release_inputs",
    10: "bid_closeout",
}
_BID_REF = ("bid_documents", "bid_file_upload", "bid_library")  # named by bid_ref, not bid_id


def _split(target: str) -> tuple[str, str]:
    name, _, grid = target.partition(":")
    return name, grid


def bid_url(bid: Bid, target: str) -> str:
    """The address of one of the bid's pages: a URL name, or "bid_grid:<register>"."""
    name, grid = _split(target)
    if name in _BID_REF:
        return reverse(name, kwargs={"bid_ref": str(bid.bid_id)})
    return reverse(name, args=[bid.bid_id, grid] if grid else [bid.bid_id])


def label(target: str) -> str:
    name, grid = _split(target)
    for group in (*BID, SERVICE):
        for page in group.pages:
            if page.name == name and page.grid == grid:
                return page.label
    return "Bid summary"


def _step_of(target: str) -> int:
    name, grid = _split(target)
    for group in BID:
        if any(p.name == name and p.grid == grid for p in group.pages):
            return max(group.steps)
    return 0


@dataclass(frozen=True)
class HoldPlace:
    """Where a hold reason is cleared: the page's address and plain name, and the step whose
    work clears it (a hold of a later step is not yet the person's concern)."""

    url: str
    label: str
    step: int
    target: str


def payment_unknown(bid: Bid) -> bool:
    """Q4 names none of the payment types a price is worked out for (7.5)."""
    q4 = BidRouting.objects.filter(bid=bid).values_list("q4_payment", flat=True).first() or ""
    return pricing.strategy_for(q4.strip()) is None


def hold_place(bid: Bid, hold: evaluation.HoldReason) -> HoldPlace:
    """The page that clears the hold (BS-013), or its place on the bid page."""
    home_page = reverse("bid_page", args=[bid.bid_id])
    if hold.text.startswith("G-4 ") and payment_unknown(bid):  # BS-008 (B134)
        return HoldPlace(bid_url(bid, FACTS_PAGE), label(FACTS_PAGE), 6, FACTS_PAGE)
    if hold.text.startswith(f"QA {addendumdocs.QA_ID} "):  # BS-036 (B137)
        page = "bid_record_change"
        return HoldPlace(bid_url(bid, page), label(page), 0, page)
    if hold.text.startswith(f"QA {repricing.CHECK} "):  # BS-034 (B136)
        page = "bid_grid:quotes"
        return HoldPlace(bid_url(bid, page), label(page), _step_of(page), page)
    if hold.link.startswith("#step-"):
        number = int(hold.link.removeprefix("#step-"))
        return HoldPlace(home_page + hold.link, f"step {number}", number, hold.link)
    if hold.link == "#release-checks":
        return HoldPlace(bid_url(bid, RELEASE_PAGE), label(RELEASE_PAGE), 9, RELEASE_PAGE)
    gate = hold.text.split(" ", 1)[0]
    if gate == "G-17":  # part of it is company records, which the page points to (B129)
        cleared = FACTS_PAGE if setaside.fact_missing(bid) else hold.link
        return HoldPlace(bid_url(bid, FACTS_PAGE), label(FACTS_PAGE), _step_of(FACTS_PAGE), cleared)
    target = GATE_PAGES.get(gate)
    if target is None:
        return HoldPlace(home_page + hold.link, "the bid summary", 0, hold.link)
    return HoldPlace(bid_url(bid, target), label(target), _step_of(target), target)


# --- building the menu -----------------------------------------------------------------


class _Here:
    """The page being shown, by URL name (and register), with record pages under their parent."""

    def __init__(self, name: str, kwargs: dict[str, object]) -> None:
        if name == "rate_cards" or name == "rate_card_new":
            name, self.grid = "rate_cards", str(kwargs.get("slug", ""))
        elif name.startswith("bid_grid"):
            name, self.grid = "bid_grid", str(kwargs.get("key", ""))
        else:
            name, self.grid = PARENTS.get(name, name), ""
        self.name = name

    def at(self, name: str, grid: str = "") -> bool:
        return self.name == name and self.grid == grid


def _company_link(page: Page, here: _Here) -> Link:
    name, slug = _split(page.name)
    return Link(
        page.label, reverse(name, args=[slug] if slug else []), page.code, here.at(name, slug)
    )


def _bid_section(
    bid: Bid, group: Group, here: _Here, now: int | None, held: dict[int, str], mine: set[int]
) -> Section:
    pages = group.pages
    if bid.bid_type not in (BidType.STATE_LOCAL.value, BidType.COMMERCIAL.value):
        pages = tuple(p for p in pages if p.name != "bid_contract_terms")  # 7.4h: N/A
    links = tuple(
        Link(
            p.label,
            bid_url(bid, f"{p.name}:{p.grid}" if p.grid else p.name),
            p.code,
            here.at(p.name, p.grid),
        )
        for p in pages
    )
    states = [held.get(n, StepState.NOT_STARTED.value) for n in group.steps]
    note = state = ""
    if states:
        done = all(s == StepState.ACCEPTED.value for s in states)
        open_state = next((s for s in states if s != StepState.ACCEPTED.value), states[-1])
        note = evaluation.STATE_WORDS[StepState(open_state)]
        stopped = open_state in (StepState.FAILED.value, StepState.REOPENED.value)
        running = open_state in (StepState.IN_PROGRESS.value, StepState.AWAITING_APPROVAL.value)
        state = "done" if done else "stop" if stopped else "now" if running else "later"
    own = bool(mine & set(group.steps))
    is_now = now is not None and now in group.steps
    shown = any(link.current for link in links) or is_now or not group.steps
    return Section(group.key, group.title, links, shown, note, state, own)


def my_steps(bid: Bid, user: User) -> set[int]:
    """The steps this person is accountable for on this bid (11.6 permission matrix)."""
    me = person_id(user)
    owners = dict(StepDefinition.objects.values_list("number", "accountable_designation"))
    can = {o: steps._may_act(bid, me, o) for o in set(owners.values())}
    return {number for number, owner in owners.items() if can[owner]}


def is_service(bid: Bid) -> bool:
    from app.servicequote.models import ServiceQuote  # servicequote imports estimating

    return ServiceQuote.objects.filter(bid=bid).exists()


def _bid_sections(bid: Bid, user: User, here: _Here) -> tuple[Section, ...]:
    held, now, mine = steps.states(bid), missing.current_step(bid), my_steps(bid, user)
    groups = BID
    if is_service(bid):  # 7.11: its own shorter list of steps; no takeoff, quotes or T5
        groups = (SERVICE, *(g for g in BID if g.key not in ("takeoff", "quotes", "estimate")))
    return tuple(_bid_section(bid, g, here, now, held, mine) for g in groups)


def _bid_in(kwargs: dict[str, object], mine: dict[str, Bid]) -> Bid | None:
    ref = str(kwargs.get("bid_id") or kwargs.get("bid_ref") or "")
    try:
        return mine.get(str(uuid.UUID(ref)))
    except ValueError:
        return None


def _user_top(user: User, here: _Here) -> tuple[Link, ...]:
    unread = deadlines.unread_count(user) + notify.unread_count(user)
    return (
        Link("My Bids", reverse("home"), "", here.at("home")),
        Link(
            "Approvals inbox",
            reverse("approvals"),
            "",
            here.at("approvals"),
            len(home.inbox(user)),
        ),
        Link("Notifications", reverse("notifications"), "", here.at("notifications"), unread),
    )


def _user_sections(user: User, here: _Here) -> list[Section]:
    start = []
    if work_type_enabled(WorkType.CONSTRUCTION):
        start += [Page("Start a new bid", "bid_new"), Page("Copy from a past bid", "bid_copy")]
    if work_type_enabled(WorkType.SERVICE):
        start.append(Page("Start a service quote", "service_quote_new"))
    start.append(Page("Practice bids", "practice_bids"))
    company = [Page("Master Library", "library")]
    if is_bid_manager(user):
        company += [
            Page("Reports", "reports"),
            Page("Scheduled reports", "report_schedules"),
            Page("Company records", "company_records"),
        ]
    if defaults.can_view(user):
        company += [
            Page("Company defaults", "defaults"),
            Page("Changes waiting for approval", "default_requests"),
        ]
    if thresholds.can_view(user):
        company.append(Page("Approval thresholds", "thresholds"))
    if rom.can_view(user):
        company.append(Page("ROM settings", "rom_settings"))
    if DbRoleTable().holds(person_id(user), Designation.COMPLIANCE_OFFICER.value):
        company.append(Page("AI connectors", "ai_connectors"))
    return [_section("start", "Start something new", start, here),
            _section("company", "Company", company, here),
            _section("help", "Help and settings", [*_HELP, Page("Ask AI", "ask_ai"),
                     Page("Walkthroughs", "walkthroughs")], here)]  # fmt: skip


_HELP = [
    Page("Help", "help"),
    Page("Your settings", "preferences"),
    Page("Rate how easy BidSuite is", "usability"),
]


def _section(key: str, title: str, pages: list[Page], here: _Here) -> Section:
    links = tuple(_company_link(p, here) for p in pages)
    return Section(key, title, links, any(link.current for link in links))


def _admin_menu(here: _Here) -> Menu:
    sections = [_section(g.key, g.title, list(g.pages), here) for g in SETTINGS]
    help_pages = [*_HELP, Page("Master Library", "library")]
    sections.append(_section("help", "Help and settings", help_pages, here))
    top = (Link("Administration", reverse("administration"), "", here.at("administration")),)
    return Menu(top, None, False, None, (), (), tuple(sections))


def menu(user: User, name: str, kwargs: dict[str, object]) -> Menu | None:
    """The person's quick menu for the page shown (URL name and arguments), or None for an
    account with no role in force."""
    here = _Here(name, kwargs)
    if is_administrator(user):
        return _admin_menu(here)
    if not is_user(user):
        return None
    mine = {str(b.bid_id): b for b in bids_for(user)}
    seen = RecentView.objects.filter(user=user, bid__in=mine.values()).order_by("-last_opened")
    recent = [mine[str(pk)] for pk in seen.values_list("bid_id", flat=True)]
    known = {b.bid_id for b in recent}
    waiting = [b for b in mine.values() if b.bid_id not in known and b.status in home.OPEN]
    recent += sorted(waiting, key=lambda b: (b.due_utc, b.bid_no))
    shown = _bid_in(kwargs, mine)
    bid = shown or next(iter(recent), None)
    others = tuple(
        Link(b.name, reverse("bid_page", args=[b.bid_id]), b.bid_no, False)
        for b in recent
        if bid is None or b.bid_id != bid.bid_id
    )
    summary = None
    if bid is not None:
        url = reverse("bid_page", args=[bid.bid_id])
        summary = Link("Bid summary", url, "", shown is not None and here.at("bid_page"))
    bid_here = here if shown is not None else _Here("", {})
    return Menu(
        _user_top(user, here),
        bid,
        shown is not None,
        summary,
        () if bid is None else _bid_sections(bid, user, bid_here),
        others[:RECENT_BIDS],
        tuple(_user_sections(user, here)),
    )
