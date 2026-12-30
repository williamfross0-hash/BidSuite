"""The takeoff data feed (design 8.9.4, 11.1, 5.1; block T14a; AT-T43).

A bid's current Takeoff Detail lines as a CSV table at a private address that a spreadsheet
program refreshes from. The address carries a personal token: 256 random bits, shown once,
kept only as a SHA-256. It reads one bid and does nothing else.

refusal() is asked when an address is made and again on every use: the company setting, the
bid's information categories, and the person who made the address, who must still have an
active account and be on the bid's team. The columns are takeoffexports.FIELDS, then the bid's
custom columns. An Unknown is the word Unknown, never 0.

TODO(design): 8.9.4 gives a token no end date; it works until it is revoked, or until the person
who made it leaves the bid's team.
"""

import csv
import hashlib
import io
import secrets
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from app.config.signin import SecurityProfile
from app.core.access import can_open_bid
from app.core.audit import audit_context
from app.core.companysettings import AnyUser, SettingRefused, _admin
from app.core.export import safe_cell
from app.core.models import User
from app.estimating.bids import DbBidTeam
from app.estimating.models import Bid
from app.rules.categories import InformationCategory
from app.rules.contracts import Marker
from app.rules.tracked import Tracked
from app.takeoff import columnvalues, customcolumns
from app.takeoff.models import FeedSetting, FeedToken
from app.takeoff.takeoffexports import FIELDS, export_lines

NEVER = {InformationCategory.CUI.value, InformationCategory.EXPORT_CONTROLLED.value}
MOST_LABEL, MOST_TOKENS = 60, 20


class FeedRefused(ValueError):
    """The feed is not offered; the message says why."""


def setting() -> FeedSetting | None:
    return FeedSetting.objects.select_related("created_by").order_by("-version").first()


def is_on() -> bool:
    """The company setting; until one is saved, off on the Enclave profile and on otherwise."""
    held = setting()
    if held is not None:
        return held.on
    return settings.BIDSUITE_SIGNIN.profile is not SecurityProfile.ENCLAVE


@transaction.atomic
def switch(user: AnyUser, on: bool, *, reason: str) -> FeedSetting:
    me = _admin(user)
    assert isinstance(user, User)  # _admin lets only accounts through  # noqa: S101
    if not (reason := reason.strip()):
        raise SettingRefused("enter a reason")
    if is_on() == on:
        raise SettingRefused("nothing was changed")
    held = setting()
    with audit_context(person=me, reason=reason):
        return FeedSetting.objects.create(
            version=held.version + 1 if held else 1, on=on, reason=reason, created_by=user
        )


def refusal(bid: Bid) -> str:
    """Why this bid offers no feed now; "" when it does."""
    if not is_on():
        return "the takeoff data feed is turned off for the company"
    held = {c.category for c in bid.categories.all()}
    if found := sorted(held & NEVER):
        return f"a bid that holds {' or '.join(found)} information never offers a data feed"
    return ""


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@transaction.atomic
def create(bid: Bid, label: str, *, by: User) -> tuple[FeedToken, str]:
    """A new address for this person; returns its row and the token, which is never shown again."""
    if why := refusal(bid):
        raise FeedRefused(why)
    label = " ".join(label.split())
    if not label or len(label) > MOST_LABEL:
        raise FeedRefused(f"say what it is for, in at most {MOST_LABEL} characters")
    if FeedToken.objects.filter(bid=bid, revoked_at__isnull=True).count() >= MOST_TOKENS:
        raise FeedRefused(f"a bid has at most {MOST_TOKENS} addresses; revoke one first")
    token = secrets.token_urlsafe(32)
    with audit_context(person=str(by.pk), reason="Takeoff data feed address made"):
        row = FeedToken.objects.create(
            bid=bid, label=label, token_hash=_digest(token), created_by=by
        )
    return row, token


@transaction.atomic
def revoke(bid: Bid, raw: object, *, by: User) -> FeedToken:
    row = None
    if str(raw).isascii() and str(raw).isdigit():
        row = FeedToken.objects.filter(bid=bid, pk=int(str(raw)), revoked_at__isnull=True).first()
    if row is None:
        raise FeedRefused("no such address in use on this bid")
    row.revoked_by, row.revoked_at, row.updated_by = by, timezone.now(), by
    with audit_context(person=str(by.pk), reason="Takeoff data feed address revoked"):
        row.save()
    return row


def find(bid_id: uuid.UUID, token: str) -> FeedToken | None:
    """The row of a token on this bid, revoked ones too; None when it is not this bid's."""
    rows = FeedToken.objects.select_related("bid", "created_by")
    return rows.filter(bid_id=bid_id, token_hash=_digest(token)).first()


def may_use(row: FeedToken) -> str:
    """Why this address does not work now; "" when it does."""
    if row.revoked_at is not None:
        return "revoked"
    person = row.created_by
    if not person.is_active:
        return "the person's account is not active"
    if not can_open_bid(person, str(row.bid.created_by_id), str(row.bid_id), DbBidTeam()):
        return "the person is not on the bid team"
    return refusal(row.bid)


def _cell(value: str | Tracked) -> str:
    """A number bare; Unknown and the other markers as words; text safe for a spreadsheet."""
    if not isinstance(value, Tracked):
        return safe_cell(value)
    if value.value is None:
        return str(value.marker.value)
    text = f"{value.value.normalize():f}"
    return f"{text} ({value.marker.value})" if value.marker is Marker.NOT_VERIFIED else text


def to_csv(bid: Bid) -> bytes:
    lines = export_lines(bid)
    custom = columnvalues.rows_for(bid, lines)
    out = io.StringIO()
    write = csv.writer(out)
    names = [c["name"] for c in customcolumns.of_bid(bid)]
    write.writerow([*(name for name, _ in FIELDS), *names])
    for line in lines:
        cells = [c.text if c.value is None else c.value for c in custom[line.pk]]
        write.writerow([_cell(v) for v in (*(read(line) for _, read in FIELDS), *cells)])
    return out.getvalue().encode("utf-8-sig")
