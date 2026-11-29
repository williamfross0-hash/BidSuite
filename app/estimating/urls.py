"""Bid-start wizard and bid pages (B17b). Included from app/config/urls.py."""

from django.urls import URLPattern, path

from app.estimating import pages

urlpatterns: list[URLPattern] = [
    path("bids/new/", pages.bid_new, name="bid_new"),
    path("bids/new/<slug:screen>/", pages.bid_start_screen, name="bid_start_screen"),
    path("bids/<uuid:bid_id>/", pages.bid_page, name="bid_page"),
    path("bids/<uuid:bid_id>/bid-type/", pages.bid_type_page, name="bid_type"),
]
