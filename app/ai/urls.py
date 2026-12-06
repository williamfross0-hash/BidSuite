"""app.ai pages (B28b): the bid's AI page with offers, task buttons and the Review panel."""

from django.urls import URLPattern, path

from app.ai.pages import bid_ai

urlpatterns: list[URLPattern] = [
    path("bids/<uuid:bid_id>/ai/", bid_ai, name="bid_ai"),
]
