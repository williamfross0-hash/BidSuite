"""Administration -> Configuration review: one page that lists every value a company may
review and change after install, the values BidSuite ships as Not verified, and the values
fixed when BidSuite is built (design 4D.3, Appendix B, 5.1, 11.6; block B89).

Nothing is changed here: each row links to the page that changes it, where the change is
made with a reason and logged (and, for a protected setting, approved by a second person).
Build rules and build-time choices are listed read-only in their own flagged section,
because changing one needs a new release (design 12.1; Bill's 2026-12-17 brief).

TODO(design): 4D.3 names no single review page; B89 builds it as an index over the pages
that already hold the values (plan Q5).
"""

from dataclasses import dataclass

from django.urls import reverse

from app.core import defaults, system, timing
from app.core.defaults_register import BUILD_RULE


@dataclass(frozen=True)
class Area:
    name: str
    holds: str
    url: str


@dataclass(frozen=True)
class Fixed:
    name: str
    value: str
    source: str


AREAS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("Defaults (Appendix B)", "Every accepted default; protected ones need a second approval",
     "defaults", ()),
    ("Approval thresholds", "Approval tiers per business unit (protected)", "thresholds", ()),
    ("Business units", "Units, their codes and work types", "business_units", ()),
    ("Work types", "Construction bids, service quotes or both", "work_types", ()),
    ("Cost-code system", "The cost codes bids use", "cost_codes", ()),
    ("Takeoff intake defaults", "Starting values for new takeoffs", "takeoff_intake_defaults", ()),
    ("Scale presets", "Scales offered in the scale check", "takeoff_scale_presets", ()),
    ("Saved tools", "Tool sets given to each new bid's takeoff", "takeoff_tool_sets", ()),
    ("Takeoff columns", "Your own columns on the takeoff list", "takeoff_columns", ()),
    ("Takeoff data feed", "Whether Excel may read a bid's takeoff", "takeoff_feed_setting", ()),
    ("Role defaults", "Who holds each designation by default", "role_defaults", ()),
    ("Labor rate card", "Labor rates by unit and date", "rate_cards", ("labor",)),
    ("Service process rate card", "Service rates by unit and date", "rate_cards", ("service",)),
    ("Production rates", "Units per labor-hour from the company's jobs", "production_rates", ()),
    ("Labor rates by year", "Regular rate and overtime premium, for the Cost Summary",
     "year_rates", ()),
    ("Cost Summary scopes", "Scopes offered on the Cost Summary", "work_scopes", ()),
    ("Standard markup bases", "Markup bases bids start from", "markup_bases", ()),
    ("Bonding", "Bonding capacity and surety details", "bonding", ()),
    ("Licences", "Contractor licences and their dates", "licences", ()),
    ("Registration", "SAM.gov registration and re-check window", "registration", ()),
    ("Size status by NAICS code", "Size status and size standard (Not verified until checked)",
     "size_status", ()),
    ("Socioeconomic certifications", "Certifications and their evidence", "certifications", ()),
    ("CMMC detail by business unit", "CMMC level and assessment (Not verified until checked)",
     "cmmc", ()),
    ("Timing settings", "Notice lead times and re-check windows", "timing", ()),
    ("ROM settings", "Rough order of magnitude factors", "rom_settings", ()),
    ("Accounts", "Local accounts, designations, account-review report", "accounts", ()),
    ("Install settings", "Email server and test email, backup schedule, ERP export format, "
     "account flag period",
     "install_settings", ()),
    ("AI connectors", "AI services, their keys and addresses (Not verified)", "ai_connectors", ()),
)  # fmt: skip

# Chosen when BidSuite is built (design 12.1, CLAUDE.md "decisions you must not reopen").
BUILT_IN: tuple[tuple[str, str, str], ...] = (
    ("AI connector types", "Ten: OpenAI, Azure OpenAI, Anthropic Claude, Google Gemini, Groq, "
     "Meta, Hugging Face, LM Studio, Ollama, other OpenAI-compatible services", "10.0"),
    ("Containers", "Five: proxy (Caddy), web, worker, db (PostgreSQL), scan (ClamAV)", "4.4"),
    ("Release signing", "Sigstore cosign keyless, verified offline at install and update", "4.5"),
    ("Item IDs", "Permanent, never renumbered (database trigger)", "6.2"),
    ("Values and arithmetic", "Unknown never becomes zero; Decimal; half-up rounding", "5.1"),
    ("Sign-in roles", "Two roles (User, Administrator) plus designations", "4A"),
    ("Files folder", "/srv/bidsuite/files on the host; backups in /srv/bidsuite/backups", "4.4"),
)  # fmt: skip


def areas() -> list[Area]:
    return [Area(name, holds, reverse(url, args=args)) for name, holds, url, args in AREAS]


def build_rules() -> list[defaults.Row]:
    return [row for row in defaults.listing() if row.entry.kind == BUILD_RULE]


def fixed() -> list[Fixed]:
    rows = [Fixed(name, value, f"design {section}") for name, value, section in BUILT_IN]
    rows += [
        Fixed(c.component, c.running, "running version (System and versions)")
        for c in system.component_versions()
    ]
    return rows


def not_verified() -> list[tuple[str, str]]:
    """What BidSuite ships as Not verified and where each is checked."""
    from app.ai.clients import DEFAULT_BASE_URL

    return [
        ("AI service addresses", f"{len(DEFAULT_BASE_URL)} preset addresses; check each on "
         "the AI connectors page before enabling it"),
        ("Form editions (7.10)", "Kept as printed and checked against each bid's date in the "
         "bid's compliance matrix"),
        ("FAR and DFARS citations, thresholds, day counts, wage decisions (4D.4 D)",
         "Checked per bid against its regulation baseline (gate G-6)"),
        ("Component support dates", "Listed with their source on System and versions"),
    ]  # fmt: skip


def summary() -> dict[str, object]:
    return {
        "missing": timing.missing_inputs(),
        "pending": defaults.pending_requests(),
        "areas": areas(),
        "not_verified": not_verified(),
        "build_rules": build_rules(),
        "fixed": fixed(),
    }
