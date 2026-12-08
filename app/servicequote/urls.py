"""Service-quote URLs (design 7.11; block B33c1)."""

from django.urls import path

from app.servicequote import pages

urlpatterns = [
    path("service-quotes/new/", pages.new_quote, name="service_quote_new"),
    path("service-quotes/<uuid:bid_id>/", pages.quote_page, name="service_quote"),
    path("service-quotes/<uuid:bid_id>/release/", pages.release_page, name="service_quote_release"),
]
