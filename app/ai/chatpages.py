"""Ask AI pages (block B66; design 10.6, 11.2a).

/ask/ (ask_ai): the person's own conversations and a form to start one (connector, optional
bid). /ask/<id>/ (ask_ai_conversation): the conversation, the message box with the tick and
the "send this bid's summary" choice, every answer labelled Not verified, and Delete. Anyone
else gets 404: nobody else sees a conversation, Administrators included (10.6 1). A failed
call shows the error and keeps the text in the box (10.6 6).

TODO(design): 10.6 puts Ask AI in the top bar; the top bar is outside app/ai, so the link
is not added there yet.
"""

from __future__ import annotations

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from app.ai import chat, tasks
from app.ai.contracts import BudgetExceeded, DataGateError, MissingGateInputs, TaskFailed
from app.ai.models import AiConversation
from app.ai.transport import ProviderError
from app.core.audit import commit_as_it_goes
from app.core.models import User
from app.estimating.models import Bid

REFUSALS = (
    chat.ChatRefused,
    tasks.StartRefused,
    DataGateError,
    BudgetExceeded,
    MissingGateInputs,
    TaskFailed,
    ProviderError,
)


def _user(request: HttpRequest) -> User | HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if not isinstance(request.user, User):
        raise PermissionDenied
    return request.user


def _bids(user: User) -> list[Bid]:
    return [b for b in Bid.objects.order_by("bid_no") if chat.may_link(user, b)]


@require_http_methods(["GET", "POST"])
def ask_ai(request: HttpRequest) -> HttpResponse:
    user = _user(request)
    if isinstance(user, HttpResponse):
        return user
    error = None
    if request.method == "POST":
        bid_ref, conn = request.POST.get("bid", ""), request.POST.get("connector", "")
        try:
            bid = Bid.objects.filter(bid_id=bid_ref).first() if bid_ref else None
            if bid_ref and bid is None:
                raise chat.ChatRefused("You can link only a bid you can open")
            started = chat.start(user, bid, int(conn) if conn.isdigit() else None)
        except chat.ChatRefused as refused:
            error = str(refused)
        else:
            return redirect("ask_ai_conversation", conversation_id=started.pk)
    context = {
        "conversations": chat.mine(user),
        "connectors": chat.connectors(),
        "bids": _bids(user),
        "error": error,
    }
    return render(request, "ai/ask.html", context, status=400 if error else 200)


@commit_as_it_goes("send")  # B145: these wait for the AI
@require_http_methods(["GET", "POST"])
def ask_ai_conversation(request: HttpRequest, conversation_id: int) -> HttpResponse:
    user = _user(request)
    if isinstance(user, HttpResponse):
        return user
    conversation = get_object_or_404(AiConversation, pk=conversation_id)
    if conversation.owner_id != user.pk:
        raise Http404  # nobody else sees it, Administrators included (10.6 1)
    error, text = None, ""
    if request.method == "POST":
        if request.POST.get("action") == "delete":
            chat.delete(conversation, user)  # instance delete: change-logged
            return redirect("ask_ai")
        text = request.POST.get("text", "")
        try:
            chat.ask(
                conversation,
                user,
                text,
                ticked=request.POST.get("tick") == "on",
                with_summary=request.POST.get("summary") == "on",
            )
        except REFUSALS as refused:
            error = str(refused)  # the user's text stays in the box; nothing is stored
        else:
            return redirect("ask_ai_conversation", conversation_id=conversation.pk)
    context = {
        "conversation": conversation,
        "chat_messages": conversation.messages.order_by("at", "pk"),
        "tick": chat.tick_text(conversation.connector.as_connector()),
        "not_verified": chat.NOT_VERIFIED,
        "text": text,
        "error": error,
    }
    return render(request, "ai/conversation.html", context, status=400 if error else 200)
