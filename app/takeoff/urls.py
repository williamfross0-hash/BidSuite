"""Takeoff URLs (design Section 8; B35a)."""

from django.urls import URLPattern, path

from app.takeoff import views

urlpatterns: list[URLPattern] = [
    path(
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/measurements/",
        views.sheet_measurements,
        name="takeoff_sheet_measurements",
    ),
]
