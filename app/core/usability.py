"""Usability measure (block B82c2; design 11.2a "Usability measure", AT-UI11).

After the bid-team task test (AT-UI4), each participant completes the System Usability
Scale questionnaire; the scores are kept with the release, and the target is Unknown until
the company sets one. /help/usability/ (usability): a signed-in participant records their
ten answers once per release; the page lists each release with its number of participants.

TODO(design): 11.2a does not give the questionnaire's statements or its scoring: the page
asks for statements 1 to 10 of the questionnaire handed out at the task test, each answered
1 to 5, and any score is shown as Not verified. 4D.3 names no setting for the target, so it
is shown as Unknown. Nothing links an answer to an AT-UI4 record (the app keeps none): the
participant confirms the task test is done by recording.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.contrib.auth.models import AbstractBaseUser, AnonymousUser
from django.contrib.auth.views import redirect_to_login
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.core.access import is_administrator
from app.core.models import UsabilityResponse

STATEMENTS = 10  # the System Usability Scale has ten statements (11.2a names it)
LOW, HIGH = 1, 5  # TODO(design): the answer scale is not given in the design
SCORE = "Not verified"  # TODO(design): the design gives no scoring
TARGET = "Unknown"  # 11.2a "the target is Unknown until the company sets one"


class UsabilityAnswerRefused(Exception):
    """The answers were not recorded; the message says why."""


@dataclass(frozen=True)
class ReleaseScores:
    release: str
    participants: int
    score: str = SCORE
    target: str = TARGET


def _answer(value: object) -> int:
    text = str(value).strip()
    if not text.isdigit() or not LOW <= int(text) <= HIGH:
        raise UsabilityAnswerRefused(f"Answer every statement with a number from {LOW} to {HIGH}")
    return int(text)


def record(
    user: AbstractBaseUser | AnonymousUser, release: str, answers: list[object]
) -> UsabilityResponse:
    """Keep one participant's ten answers with the release. Raises UsabilityAnswerRefused."""
    if not user.is_authenticated:
        raise UsabilityAnswerRefused("Sign in first")
    release = release.strip()
    if not release or len(release) > 60:
        raise UsabilityAnswerRefused("Give the release (1 to 60 characters)")
    if len(answers) != STATEMENTS:
        raise UsabilityAnswerRefused(f"Answer all {STATEMENTS} statements")
    values = [_answer(a) for a in answers]
    try:
        with transaction.atomic():
            return UsabilityResponse.objects.create(
                release=release, participant_id=user.pk, answers=values
            )
    except IntegrityError as clash:
        raise UsabilityAnswerRefused(
            "You have already answered the questionnaire for this release"
        ) from clash


def by_release() -> list[ReleaseScores]:
    rows = (
        UsabilityResponse.objects.values("release")
        .annotate(n=Count("response_id"))
        .order_by("release")
    )
    return [ReleaseScores(r["release"], r["n"]) for r in rows]


@require_http_methods(["GET", "POST"])
def usability_page(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    error, done = "", None
    if request.method == "POST":
        answers: list[object] = [request.POST.get(f"s{n}", "") for n in range(1, STATEMENTS + 1)]
        try:
            done = record(request.user, request.POST.get("release", ""), answers)
        except UsabilityAnswerRefused as refused:
            error = str(refused)
    context = {
        "statements": range(1, STATEMENTS + 1),
        "scale": range(LOW, HIGH + 1),
        "releases": by_release(),
        "error": error,
        "done": done,
        "target": TARGET,
        "walkthroughs": not is_administrator(request.user),  # B112: Users only (practice bids)
    }
    return render(request, "core/usability.html", context, status=400 if error else 200)
