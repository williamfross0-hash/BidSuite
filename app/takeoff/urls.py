"""Takeoff URLs (design Section 8; B35a, B35b, B67b, B37, B38b, B39a to B39c, B40, B91a, B96,
B99, B109c)."""

from django.urls import URLPattern, path

from app.takeoff import (
    assemblypages,
    bidtools,
    changepages,
    columnpages,
    download,
    feedpages,
    gridpages,
    importpages,
    intakepages,
    legendpages,
    linkedpages,
    liveview,
    manualpages,
    pages,
    presetpages,
    qapages,
    registerpages,
    replacepages,
    tagcountpages,
    takeoffexports,
    takeoffpage,
    toolsetpages,
    uploadpages,
    valuepages,
    views,
)

urlpatterns: list[URLPattern] = [
    path("bids/<uuid:bid_id>/takeoff/", takeoffpage.takeoff_page, name="takeoff_page"),
    path("bids/<uuid:bid_id>/takeoff/feed/", feedpages.bid_page, name="takeoff_feeds"),  # T14a
    path(
        "bids/<uuid:bid_id>/takeoff/feed/<str:token>/takeoff.csv",
        feedpages.feed,
        name="takeoff_feed_csv",
    ),
    path(
        "administration/company/takeoff-feed/", feedpages.setting_page, name="takeoff_feed_setting"
    ),
    path(  # T14b (8.9.4)
        "bids/<uuid:bid_id>/estimate/linked-totals/",
        linkedpages.linked_page,
        name="takeoff_linked_totals",
    ),
    path(  # T13b (8.9.4)
        "bids/<uuid:bid_id>/takeoff/columns/", valuepages.values_page, name="takeoff_values"
    ),
    path("bids/<uuid:bid_id>/takeoff/grid/", gridpages.grid_page, name="takeoff_grid"),
    path(
        "bids/<uuid:bid_id>/takeoff/register/",
        registerpages.register_page,
        name="takeoff_register",
    ),
    path(  # T16e (8.9.5, 8.3)
        "bids/<uuid:bid_id>/takeoff/register/replace/<int:file_id>/",
        replacepages.replace_set,
        name="takeoff_replace_set",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/scale-check/",
        registerpages.scale_check,
        name="takeoff_scale_check",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/measurements/",
        views.sheet_measurements,
        name="takeoff_sheet_measurements",
    ),
    path(  # T11 (8.9.3)
        "bids/<uuid:bid_id>/takeoff/viewer-choices/",
        views.viewer_choices,
        name="takeoff_viewer_choices",
    ),
    path(  # T9b (8.9.3)
        "bids/<uuid:bid_id>/takeoff/tools/", bidtools.save_tool, name="takeoff_bid_tools"
    ),
    path(  # T12 (8.9.3)
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/tables/",
        views.sheet_tables,
        name="takeoff_sheet_tables",
    ),
    path(  # T16f (8.9.5)
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/live/",
        liveview.live,
        name="takeoff_sheet_live",
    ),
    path(  # T16d (8.9.5)
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/comparison/",
        views.sheet_comparison,
        name="takeoff_sheet_comparison",
    ),
    path(  # T16c (8.9.5)
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/symbols/",
        views.sheet_symbols,
        name="takeoff_sheet_symbols",
    ),
    path(  # T10 (8.9.3)
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/spaces/",
        views.sheet_spaces,
        name="takeoff_sheet_spaces",
    ),
    path(  # B166
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/markups/",
        views.sheet_markups,
        name="takeoff_sheet_markups",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/",
        pages.viewer,
        name="takeoff_sheet_viewer",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/tags/",
        tagcountpages.tag_count_page,
        name="takeoff_tag_count",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/sheets/<int:sheet_id>/changes/",
        changepages.change_list_page,
        name="takeoff_sheet_changes",
    ),
    path("bids/<uuid:bid_id>/takeoff/legends/", legendpages.legends_page, name="takeoff_legends"),
    path("bids/<uuid:bid_id>/takeoff/qa/", qapages.qa_page, name="takeoff_qa"),
    path(
        "bids/<uuid:bid_id>/takeoff/workbook/download/",
        download.download,
        name="takeoff_workbook_download",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/export/xml/",
        takeoffexports.export,
        {"kind": "xml"},
        name="takeoff_export_xml",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/export/summary/",
        takeoffexports.export,
        {"kind": "summary"},
        name="takeoff_export_summary",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/workbook/upload/",
        uploadpages.upload_page,
        name="takeoff_workbook_upload",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/workbook/upload/<int:file_id>/review/",
        importpages.review_page,
        name="takeoff_workbook_review",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/workbook/upload/<int:file_id>/<str:kind>/",
        uploadpages.upload_report,
        name="takeoff_workbook_upload_report",
    ),
    path("bids/<uuid:bid_id>/takeoff/lines/new/", manualpages.line_form, name="takeoff_line_new"),
    path(
        "bids/<uuid:bid_id>/takeoff/lines/<str:item_id>/",
        manualpages.line_form,
        name="takeoff_line",
    ),
    path(
        "bids/<uuid:bid_id>/takeoff/lines/<str:item_id>/expand/",
        assemblypages.expand_line,
        name="takeoff_line_expand",
    ),
    path(
        "administration/company/assemblies/",
        assemblypages.templates_page,
        name="takeoff_assemblies",
    ),
    path("bids/<uuid:bid_id>/takeoff/intake/", intakepages.intake_page, name="takeoff_intake"),
    path(
        "administration/company/takeoff-intake-defaults/",
        intakepages.defaults_page,
        name="takeoff_intake_defaults",
    ),
    path(
        "administration/company/takeoff-columns/",
        columnpages.columns_page,
        name="takeoff_columns",
    ),
    path("administration/company/tool-sets/", toolsetpages.sets_page, name="takeoff_tool_sets"),
    path(
        "administration/company/tool-sets/<int:pk>/",
        toolsetpages.set_page,
        name="takeoff_tool_set",
    ),
    path(
        "administration/company/tool-sets/<int:pk>/export/",
        toolsetpages.export_set,
        name="takeoff_tool_set_export",
    ),
    path(
        "administration/company/scale-presets/",
        presetpages.presets_page,
        name="takeoff_scale_presets",
    ),
    path("takeoff/assets/<path:name>", pages.asset, name="takeoff_asset"),
]
