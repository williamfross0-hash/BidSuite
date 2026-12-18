"""Administration -> Help topics (design 6.3 help_topic, 11.2a; B91b).

B82a built the service (app.core.help): Help text is shipped as version 1 of each topic and
an Administrator publishes a change as a new version, never an edit. This page lists every
topic at its newest version and lets an Administrator publish a new version of a topic or a
new topic (a new key). Earlier versions are listed under the topic and stay in the database.

TODO(design): 6.3 names no page; it sits beside the other Administration pages.
"""

import re

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core import help as helptopics
from app.core.access import administrator_required, is_administrator
from app.core.models import HelpTopic

KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")


@require_http_methods(["GET", "POST"])
@administrator_required
def help_topics_page(request: HttpRequest) -> HttpResponse:
    error = ""
    if request.method == "POST":
        post = request.POST
        key = post.get("key", "").strip().lower()
        try:
            if not KEY.match(key):
                raise helptopics.HelpRefused(
                    "A topic key is lower-case letters, digits and hyphens, at most 80"
                )
            helptopics.publish(
                request.user, key, page=post.get("page", "").strip(),
                title=post.get("title", ""), body=post.get("body", ""),
                glossary=post.get("glossary") == "on",
            )  # fmt: skip
            return redirect("help_topics_admin_one", key=key)
        except helptopics.HelpRefused as refused:
            error = str(refused)
    context = {"topics": helptopics.current(), "error": error}
    return render(request, "core/help_topics.html", context, status=400 if error else 200)


@require_http_methods(["GET"])
def help_topic_page(request: HttpRequest, key: str) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not is_administrator(request.user):  # administrator_required takes no URL arguments
        raise PermissionDenied
    versions = list(HelpTopic.objects.filter(key=key).order_by("-version"))
    if not versions:
        raise Http404
    return render(
        request, "core/help_topic_edit.html", {"topic": versions[0], "versions": versions}
    )
