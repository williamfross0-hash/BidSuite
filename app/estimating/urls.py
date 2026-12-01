"""Bid-start wizard and bid pages (B17b), register grids (B19a), the estimate workbook (B26a).

Included from app/config/urls.py."""

from django.urls import URLPattern, path

from app.estimating import gridpages, pages, workbookpages

urlpatterns: list[URLPattern] = [
    path("bids/new/", pages.bid_new, name="bid_new"),
    path("bids/new/<slug:screen>/", pages.bid_start_screen, name="bid_start_screen"),
    path("bids/<uuid:bid_id>/", pages.bid_page, name="bid_page"),
    path("bids/<uuid:bid_id>/bid-type/", pages.bid_type_page, name="bid_type"),
    path("bids/<uuid:bid_id>/status/", pages.bid_status_page, name="bid_status"),
    path("bids/<uuid:bid_id>/grids/<slug:key>/", gridpages.grid_page, name="bid_grid"),
    path("bids/<uuid:bid_id>/grids/<slug:key>/new/", gridpages.grid_row, name="bid_grid_new"),
    path(
        "bids/<uuid:bid_id>/grids/<slug:key>/rows/<path:row_id>/",
        gridpages.grid_row,
        name="bid_grid_row",
    ),
    path(
        "bids/<uuid:bid_id>/grids/<slug:key>/export/",
        gridpages.grid_export,
        name="bid_grid_export",
    ),
    path("bids/<uuid:bid_id>/workbook/", workbookpages.workbook_page, name="bid_workbook"),
    path(
        "bids/<uuid:bid_id>/workbook/download/",
        workbookpages.workbook_download,
        name="bid_workbook_download",
    ),
    path(
        "bids/<uuid:bid_id>/raw-data/download/",
        workbookpages.raw_data_download,
        name="bid_raw_data_download",
    ),
]
