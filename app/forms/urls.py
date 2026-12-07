"""URLs of the forms pages (block B31c)."""

from django.urls import path

from app.forms import pages

urlpatterns = [
    path("bids/<uuid:bid_id>/forms/", pages.forms_page, name="bid_forms"),  # B31c (7.10)
]
