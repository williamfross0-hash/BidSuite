"""URLs of the forms pages (blocks B31c, B32b)."""

from django.urls import path

from app.forms import mapperpages, pages

urlpatterns = [
    path("bids/<uuid:bid_id>/forms/", pages.forms_page, name="bid_forms"),  # B31c (7.10)
    path("administration/forms/mapper/", mapperpages.mapper_list, name="form_mapper"),  # B32b
    path(
        "administration/forms/mapper/<str:form_id>/",
        mapperpages.mapper_form,
        name="form_mapper_form",
    ),  # B32b (4C)
]
