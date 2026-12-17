"""Purchasing pages (design Section 9; B91a)."""

from django.urls import URLPattern, path

from app.purchasing import pages, qualreqpages, releasepages

urlpatterns: list[URLPattern] = [
    path(  # B104 (9.7 company setting)
        "administration/company/qualification-requirements/",
        qualreqpages.requirements_page,
        name="purchasing_qualification_requirements",
    ),
    path(
        "bids/<uuid:bid_id>/submittal-checks/",
        pages.submittal_checks_page,
        name="bid_submittal_checks",
    ),
    path("bids/<uuid:bid_id>/packages/", releasepages.packages_page, name="bid_packages"),
    path(  # B91c (9.8, 5.3)
        "bids/<uuid:bid_id>/packages/<str:package_id>/",
        releasepages.package_page,
        name="bid_package",
    ),
]
