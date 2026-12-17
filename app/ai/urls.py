"""app.ai pages (B28b): the bid's AI page with offers, task buttons and the Review panel;
B66: Ask AI; B82a: Help and the Help assistant (CHAT-02); B29c: Generate with AI on company
settings (CFG-01)."""

from django.urls import URLPattern, path

from app.ai.cfgpages import company_setup_ai
from app.ai.chatpages import ask_ai, ask_ai_conversation
from app.ai.connectorpages import ai_connectors
from app.ai.datapages import bid_data_handling
from app.ai.draftpages import checkpoint_page, qualifications_draft_page
from app.ai.helppages import help_page, help_topic
from app.ai.pages import bid_ai

urlpatterns: list[URLPattern] = [
    path("bids/<uuid:bid_id>/ai/", bid_ai, name="bid_ai"),
    path(  # B91b (7.8 EST-22)
        "bids/<uuid:bid_id>/qualifications-draft/",
        qualifications_draft_page,
        name="bid_qualifications_draft",
    ),
    path("bids/<uuid:bid_id>/checkpoint/", checkpoint_page, name="bid_checkpoint"),  # B91c
    path(
        "bids/<uuid:bid_id>/data-handling/", bid_data_handling, name="bid_data_handling"
    ),  # B86 (5.5)
    path("ask/", ask_ai, name="ask_ai"),
    path("ask/<int:conversation_id>/", ask_ai_conversation, name="ask_ai_conversation"),
    path("help/", help_page, name="help"),  # B82a (11.2a, 10.6a)
    path("help/topics/<slug:key>/", help_topic, name="help_topic"),
    path(
        "administration/company/generate-with-ai/", company_setup_ai, name="company_setup_ai"
    ),  # B29c CFG-01
    path("administration/ai-connectors/", ai_connectors, name="ai_connectors"),  # B87 (10.0)
]
