"""Each person's takeoff viewer choices, kept with their account (design 8.9.3; block T11):
captions, segment values, snap, the 45° lock (T16a), full view, details, and the layers hidden
on each bid.

They change only what that person sees: never a measurement, a line or another person's view.
"""

from typing import Any

from django.db import transaction

from app.core.models import User
from app.takeoff.models import ViewerChoice

SWITCHES = ("captions", "segments", "spaces", "snap", "lock45", "full_view", "details")
MOST_LAYERS = 200


class ChoiceRefused(ValueError):
    """A viewer choice cannot be kept; the message says why."""


def choices_of(user: User, bid_id: object) -> dict[str, Any]:
    """The person's choices for the viewer on one bid; a choice never made is left out."""
    row = ViewerChoice.objects.filter(user=user).first()
    kept: dict[str, Any] = row.choices if row is not None else {}
    out = {k: kept[k] for k in SWITCHES if isinstance(kept.get(k), bool)}
    return out | {"hidden_layers": kept.get("hidden_layers", {}).get(str(bid_id), [])}


@transaction.atomic
def keep(user: User, bid_id: object, change: object) -> dict[str, Any]:
    """Keep one or more choices; the others stay as they were."""
    if not isinstance(change, dict) or not change:
        raise ChoiceRefused("choices are a JSON object")
    if unknown := sorted(set(change) - {*SWITCHES, "hidden_layers"}):
        raise ChoiceRefused(f"not a viewer choice: {', '.join(unknown)}")
    if any(k in change and not isinstance(change[k], bool) for k in SWITCHES):
        raise ChoiceRefused("a viewer choice is on or off")
    ViewerChoice.objects.get_or_create(user=user)
    row = ViewerChoice.objects.select_for_update().get(user=user)
    new = {**row.choices, **{k: change[k] for k in SWITCHES if k in change}}
    if "hidden_layers" in change:
        names = change["hidden_layers"]
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise ChoiceRefused("hidden layers are a list of names")
        if len(names) > MOST_LAYERS:
            raise ChoiceRefused(f"at most {MOST_LAYERS} hidden layers")
        by_bid = {k: v for k, v in new.get("hidden_layers", {}).items() if k != str(bid_id)}
        new["hidden_layers"] = by_bid | ({str(bid_id): sorted(set(names))} if names else {})
    if new != row.choices:
        row.choices = new
        row.save()
    return choices_of(user, bid_id)
