"""Service-quote URLs (design 7.11; blocks B33c1 and B33c2)."""

from django.urls import path

from app.servicequote import pages, workpages

Q = "service-quotes/<uuid:bid_id>/"
urlpatterns = [
    path("service-quotes/new/", pages.new_quote, name="service_quote_new"),
    path(Q, pages.quote_page, name="service_quote"),
    path(f"{Q}release/", pages.release_page, name="service_quote_release"),
    path(f"{Q}lines/", workpages.lines_page, name="service_quote_lines"),
    path(f"{Q}lines/<str:item_id>/", workpages.lines_page, name="service_quote_line"),
    path(f"{Q}catalog/", workpages.catalog_page, name="service_quote_catalog"),
    path(f"{Q}trials/", workpages.trials_page, name="service_quote_trials"),
    path(f"{Q}deliverables/", workpages.deliverables_page, name="service_quote_deliverables"),
]
