"""Help pages (block B82a; design 11.2a "Help on every page", 6.3 help_topic, 10.6a).

/help/?page=<URL name> (help): the Help topics for that page, the other page topics, the
glossary, and the Help assistant (CHAT-02) when an AI connector is enabled. An answer is
shown once and not stored; it names the topics it used, with links. /help/topics/<key>/
(help_topic): one topic at its newest version. Any signed-in account may read Help.

TODO(design): 11.2a "a Help link opens the help for that page": the link is added to the
bid page and My Bids here; the other pages keep their on-page "Help for this page" section
until the pages' own blocks link /help/ (each page template would change).
"""

from __future__ import annotations

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from app.ai import helpassist, tasks
from app.ai.chat import connectors, tick_text
from app.ai.chatpages import _user
from app.ai.contracts import BudgetExceeded, DataGateError, MissingGateInputs, TaskFailed
from app.ai.transport import ProviderError
from app.core import help as helptopics
from app.core.access import is_administrator

REFUSALS = (
    helpassist.HelpRefused,
    tasks.StartRefused,
    DataGateError,
    BudgetExceeded,
    MissingGateInputs,
    TaskFailed,
    ProviderError,
)


def _tick() -> str:
    connector = helpassist.connector_for(None)
    return "" if connector is None else tick_text(connector)


@require_http_methods(["GET", "POST"])
def help_page(request: HttpRequest) -> HttpResponse:
    user = _user(request)
    if isinstance(user, HttpResponse):
        return user
    source = request.POST if request.method == "POST" else request.GET
    page = helpassist.page_name(source.get("page", ""))
    question, error, reply = "", None, None
    if request.method == "POST":
        question = request.POST.get("question", "")
        conn = request.POST.get("connector", "")
        try:
            reply = helpassist.ask(
                user,
                page,
                question,
                ticked=request.POST.get("tick") == "on",
                connector_id=int(conn) if conn.isdigit() else None,
            )
        except REFUSALS as refused:
            error = str(refused)
    enabled = connectors()
    context = {
        "page": page,
        "page_topics": helptopics.for_page(page),
        "topics": [t for t in helptopics.current() if not t.glossary],
        "glossary": helptopics.glossary(),
        "connectors": enabled,
        "tick": _tick(),
        "no_connector": helpassist.NO_CONNECTOR,
        "question": question if error else "",
        "reply": reply,
        "error": error,
        # Walkthroughs run on practice bids, which Administrators cannot open (4A).
        "walkthroughs": not is_administrator(user),
    }
    return render(request, "ai/help.html", context, status=400 if error else 200)


@require_http_methods(["GET"])
def help_topic(request: HttpRequest, key: str) -> HttpResponse:
    user = _user(request)
    if isinstance(user, HttpResponse):
        return user
    found = helptopics.topic(key)
    if found is None:
        raise Http404
    return render(request, "ai/help_topic.html", {"topic": found})
