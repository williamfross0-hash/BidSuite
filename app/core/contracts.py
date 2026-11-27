"""Frozen contracts for app.core (design 4A, 4B, 4C, 4D.3, 6.1, 11.1).

Written by B10 (accounts: roles, designations, bid teams, permission checks).
Typed Protocols, enums and signatures only, no logic. Later blocks import them
and never change them (CLAUDE.md 4).

A person is identified by a "person ID": the account's database primary key as
a decimal string (design owner, 2026-11-27). This is the string that
app.rules.approvals.AuthorityLookup.holds() and B09's data-approval record carry.
"""

from enum import StrEnum
from typing import Protocol


class Role(StrEnum):
    """The two sign-in roles (design 4A). Every account has exactly one."""

    USER = "User"
    ADMINISTRATOR = "Administrator"


class Designation(StrEnum):
    """What a User may approve (design 4A). Granted by an Administrator to User accounts only."""

    BID_MANAGER = "Bid Manager"
    PRICING_APPROVER = "Pricing Approver"
    SECOND_REVIEWER = "Second Reviewer"
    AUTHORIZED_OFFICIAL = "Authorized Official"
    CONTRACTS_LEAD = "Contracts Lead"
    ETHICS_REVIEWER = "Ethics Reviewer"
    COMPLIANCE_OFFICER = "Compliance Officer"  # data approval
    QUALITY_REVIEWER = "Quality Reviewer"  # NCR dispositions, supplier corrective actions


class NotPermitted(Exception):
    """Raised when an account action is refused by the 4A role rules."""


class RoleTable(Protocol):
    """The role table. Satisfies app.rules.approvals.AuthorityLookup structurally.

    holds() is company-wide (no bid argument). It is False for unknown persons,
    disabled accounts, Administrator accounts and revoked grants.
    """

    def holds(self, person: str, designation: str) -> bool: ...

    def role_of(self, person: str) -> Role | None: ...

    def designations_of(self, person: str) -> frozenset[Designation]: ...


class BidTeamLookup(Protocol):
    """Bid team membership (design 4A: "bids they created or are on the team of").

    Implemented by the block that builds the Bid record; B10 defines only this
    interface. bid_ref is that block's bid identifier as a string.
    """

    def is_on_team(self, person: str, bid_ref: str) -> bool: ...
