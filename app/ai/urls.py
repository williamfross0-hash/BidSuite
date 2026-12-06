"""app.ai pages (B28b): the bid's AI page with offers, task buttons and the Review panel;
B66: Ask AI."""

from django.urls import URLPattern, path

from app.ai.chatpages import ask_ai, ask_ai_conversation
from app.ai.pages import bid_ai

urlpatterns: list[URLPattern] = [
    path("bids/<uuid:bid_id>/ai/", bid_ai, name="bid_ai"),
    path("ask/", ask_ai, name="ask_ai"),
    path("ask/<int:conversation_id>/", ask_ai_conversation, name="ask_ai_conversation"),
]
