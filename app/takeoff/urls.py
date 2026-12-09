"""Takeoff URLs (design Section 8; B35a, B35b)."""

from django.urls import URLPattern, path

from app.takeoff import pages, views

urlpatterns: list[URLPattern] = [
    path(
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/measurements/",
        views.sheet_measurements,
        name="takeoff_sheet_measurements",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/",
        pages.viewer,
        name="takeoff_sheet_viewer",
    ),
    path("takeoff/assets/<path:name>", pages.asset, name="takeoff_asset"),
]
