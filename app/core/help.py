"""In-program Help and glossary (block B82a; design 6.3 help_topic, 11.2a "Help on every
page", 10.6a).

- seed_help() adds each shipped topic (help_topics.json) once, as version 1, with no
  publisher; seed_library calls it at install and upgrade (B05 runs seed_library).
- publish() is the Administrator's change: a new version of a topic, never an edit (6.3
  "edited and published by Administrators like other library items").
- current(), for_page(), glossary() and topic() read each key at its newest version; the Help
  page and the Help assistant read only these (6.3).

TODO(design): 6.3 says help_topic is "shipped in library/ (4C)": the shipped text is a JSON
file in app/core, because library/ is not copied into the image yet (B14 Q10) and its
manifest holds files, not topics. seed_help adds only keys that are missing, so a changed
shipped text reaches an existing install only as a new topic key or an Administrator's
version.
TODO(design): 6.3 names no Administrator page for Help topics: publish() is the service; no
page is built.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.db import transaction
from django.db.models import Max

from app.core.access import is_administrator
from app.core.models import HelpTopic

SHIPPED = Path(__file__).with_name("help_topics.json")


class HelpRefused(Exception):
    """The Help change was refused; the message says why."""


@dataclass(frozen=True)
class ShippedTopic:
    key: str
    page: str
    title: str
    body: str
    glossary: bool


def shipped(path: Path = SHIPPED) -> list[ShippedTopic]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        ShippedTopic(t["key"], t["page"], t["title"], t["body"], bool(t["glossary"]))
        for t in data["topics"]
    ]


def seed_help(path: Path = SHIPPED) -> int:
    """Add each shipped topic whose key is not in help_topic yet; returns how many."""
    added = 0
    with transaction.atomic():
        have = set(HelpTopic.objects.values_list("key", flat=True))
        for t in shipped(path):
            if t.key in have:
                continue
            HelpTopic.objects.create(
                key=t.key, version=1, page=t.page, title=t.title, body=t.body, glossary=t.glossary
            )
            have.add(t.key)
            added += 1
    return added


def current() -> list[HelpTopic]:
    """Every key at its newest version, page topics first, then the glossary, by title."""
    newest = HelpTopic.objects.values("key").annotate(v=Max("version"))
    pairs = {(row["key"], row["v"]) for row in newest}
    rows = [t for t in HelpTopic.objects.all() if (t.key, t.version) in pairs]
    return sorted(rows, key=lambda t: (t.glossary, t.title.lower(), t.key))


def for_page(page: str) -> list[HelpTopic]:
    return [t for t in current() if not t.glossary and t.page == page]


def glossary() -> list[HelpTopic]:
    return [t for t in current() if t.glossary]


def topic(key: str) -> HelpTopic | None:
    return HelpTopic.objects.filter(key=key).order_by("-version").first()


def publish(
    user: AbstractBaseUser | AnonymousUser,
    key: str,
    *,
    page: str,
    title: str,
    body: str,
    glossary: bool,
) -> HelpTopic:
    """An Administrator publishes the next version of a topic (a new key starts at 1)."""
    if not is_administrator(user):
        raise HelpRefused("Only Administrators publish Help topics")
    if not title.strip() or not body.strip():
        raise HelpRefused("A Help topic needs a title and a body")
    with transaction.atomic():
        latest = topic(key)
        return HelpTopic.objects.create(
            key=key,
            version=1 if latest is None else latest.version + 1,
            page=page,
            title=title.strip(),
            body=body.strip(),
            glossary=glossary,
            published_by=str(user.pk),
        )


def help_text(topics: list[HelpTopic]) -> list[dict[str, object]]:
    """The Help and glossary text as the Help assistant sends it (10.6a)."""
    return [
        {"key": t.key, "title": t.title, "page": t.page, "glossary": t.glossary, "body": t.body}
        for t in topics
    ]
