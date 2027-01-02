"""Bid-start wizard and bid pages (B17b), register grids (B19a), the estimate workbook (B26a).

Included from app/config/urls.py."""

from django.urls import URLPattern, path

from app.estimating import (
    awardpages,
    bidfacts,
    bidteampages,
    billingpages,
    bulkpages,
    changepages,
    closeoutpages,
    contractchangepages,
    copypages,
    costpages,
    costsummarypages,
    duedate,
    gridpages,
    gridviewpages,
    homepages,
    itempage,
    latepages,
    lospages,
    messagepages,
    outputpages,
    pages,
    plugpages,
    pricetoolpages,
    pricingpages,
    primecloseoutpages,
    recordpages,
    regpages,
    reportpages,
    repricepages,
    rompages,
    statepages,
    thresholdpages,
    uploadcheckpages,
    wagepages,
    workbookpages,
)

urlpatterns: list[URLPattern] = [
    path("", homepages.my_bids, name="home"),  # B62a: My Bids (Home)
    path("approvals/", homepages.approvals, name="approvals"),  # B62a: Approvals inbox
    path("notifications/", homepages.notifications, name="notifications"),  # B62b (11.6)
    path("practice/", homepages.practice_bids, name="practice_bids"),  # B82b1 (11.2a)
    path("help/walkthroughs/", homepages.walkthroughs, name="walkthroughs"),  # B82c2 (11.2a)
    path("help/walkthroughs/<slug:key>/", homepages.walkthrough, name="walkthrough"),  # B82c2
    path("search/", homepages.search_page, name="search"),  # B83a (11.2a "Find anything")
    path("reports/", reportpages.reports_page, name="reports"),  # B62c (7.9b)
    path("company-records/", recordpages.company_records_page, name="company_records"),  # B101
    path(
        "bids/<uuid:bid_id>/past-performance/",
        recordpages.bid_past_performance,
        name="bid_past_performance",
    ),  # B101 (7.14)
    path("reports/schedules/", reportpages.schedules_page, name="report_schedules"),  # B62d
    path(
        "reports/schedules/<uuid:schedule_id>/",
        reportpages.schedule_page,
        name="report_schedule",
    ),
    path("bids/<uuid:bid_id>/reports/", reportpages.bid_reports_page, name="bid_reports"),
    path("bids/new/", pages.bid_new, name="bid_new"),
    path("bids/new/copy/", copypages.copy_start, name="bid_copy"),  # B84c (7.3c)
    path("bids/new/<slug:screen>/", pages.bid_start_screen, name="bid_start_screen"),
    path("bids/<uuid:bid_id>/", pages.bid_page, name="bid_page"),
    path(  # B161 (BS-086)
        "bids/<uuid:bid_id>/steps/start-ready/", bulkpages.start_ready_page, name="bid_start_ready"
    ),
    path(
        "bids/<uuid:bid_id>/release-checks/",
        bulkpages.release_checks_page,
        name="bid_release_checks",
    ),
    path("bids/<uuid:bid_id>/grids/<slug:key>/paste/", bulkpages.paste_page, name="bid_grid_paste"),
    path(  # B117 (7.3b, BS-006)
        "bids/<uuid:bid_id>/steps/<int:number>/start/",
        pages.start_step_page,
        name="bid_start_step",
    ),
    path(  # B119 (7.4f, G-18, BS-024)
        "bids/<uuid:bid_id>/subcontracting-limit/",
        lospages.subcontracting_limit_page,
        name="bid_subcontracting_limit",
    ),
    path("bids/<uuid:bid_id>/copied/", copypages.copied_page, name="bid_copied"),  # B84c
    path("bids/<uuid:bid_id>/bid-type/", pages.bid_type_page, name="bid_type"),
    path("bids/<uuid:bid_id>/status/", pages.bid_status_page, name="bid_status"),
    path("bids/<uuid:bid_id>/closeout/", closeoutpages.closeout_page, name="bid_closeout"),  # B63a
    path(  # B79b1 (7.9c): the Quotes page's Supplier messages tab
        "bids/<uuid:bid_id>/supplier-messages/",
        messagepages.supplier_messages_page,
        name="bid_supplier_messages",
    ),
    path(
        "bids/<uuid:bid_id>/sent-messages/",
        messagepages.sent_messages_page,
        name="bid_sent_messages",
    ),
    path("bids/<uuid:bid_id>/outputs/", outputpages.outputs_page, name="bid_outputs"),  # B63b1
    path(
        "bids/<uuid:bid_id>/late-change/<uuid:change_id>/",
        latepages.late_change_page,
        name="bid_late_change",
    ),
    path("bids/<uuid:bid_id>/reprice/", repricepages.reprice_page, name="bid_reprice"),
    path("bids/<uuid:bid_id>/rates/<path:key>/", changepages.rate_page, name="bid_rate"),
    path(
        "bids/<uuid:bid_id>/contract-closeout/",
        primecloseoutpages.contract_closeout_page,
        name="bid_contract_closeout",
    ),
    path(
        "bids/<uuid:bid_id>/contract-changes/",
        contractchangepages.contract_changes_page,
        name="bid_contract_changes",
    ),
    path(  # B158 (BS-088)
        "bids/<uuid:bid_id>/pay-applications/",
        billingpages.pay_applications_page,
        name="bid_pay_applications",
    ),
    path(
        "bids/<uuid:bid_id>/pay-applications/<uuid:app_id>/",
        billingpages.pay_application_page,
        name="bid_pay_application",
    ),
    path("bids/<uuid:bid_id>/award-setup/", awardpages.award_setup_page, name="bid_award_setup"),
    path("bids/<uuid:bid_id>/items/<str:item_id>/", itempage.item_page, name="bid_item"),
    path("bids/<uuid:bid_id>/team/", bidteampages.team_page, name="bid_team"),  # B170
    path("bids/<uuid:bid_id>/facts/", bidfacts.facts_page, name="bid_facts"),  # B129
    path("bids/<uuid:bid_id>/due-date/", duedate.due_date_page, name="bid_due_date"),  # B122
    path("bids/<uuid:bid_id>/refresh/", changepages.refresh_page, name="bid_refresh"),
    path(
        "bids/<uuid:bid_id>/threshold-override/",
        changepages.override_page,
        name="bid_threshold_override",
    ),
    path(
        "bids/<uuid:bid_id>/changes/new/",
        changepages.record_change_page,
        name="bid_record_change",
    ),
    path(
        "bids/<uuid:bid_id>/regulation-baseline/",
        regpages.baseline_page,
        name="bid_regulation_baseline",
    ),
    path(
        "bids/<uuid:bid_id>/regulatory-checks/",
        regpages.checks_page,
        name="bid_regulatory_checks",
    ),
    path(
        "bids/<uuid:bid_id>/regulatory-checks/<uuid:check_id>/",
        regpages.verify_page,
        name="bid_regulatory_check",
    ),
    path(
        "bids/<uuid:bid_id>/release-inputs/",
        regpages.release_inputs_page,
        name="bid_release_inputs",
    ),
    path(
        "bids/<uuid:bid_id>/pricing-inputs/",
        pricingpages.pricing_inputs_page,
        name="bid_pricing_inputs",
    ),
    path(  # CS2b (7.15)
        "bids/<uuid:bid_id>/cost-summary/",
        costsummarypages.cost_summary_page,
        name="bid_cost_summary",
    ),
    path("bids/<uuid:bid_id>/price-tools/", pricetoolpages.save_tools, name="bid_price_tools"),
    path("bids/<uuid:bid_id>/new-version/", pricingpages.new_version_page, name="bid_new_version"),
    path(
        "bids/<uuid:bid_id>/contract-terms/",
        statepages.contract_terms_page,
        name="bid_contract_terms",
    ),
    path(
        "bids/<uuid:bid_id>/state-requirements/",
        statepages.state_requirements_page,
        name="bid_state_requirements",
    ),
    path(
        "bids/<uuid:bid_id>/wage-decisions/",
        wagepages.wage_decisions_page,
        name="bid_wage_decisions",
    ),
    path(
        "bids/<uuid:bid_id>/wage-decisions/<uuid:wd_id>/",
        wagepages.wage_decision_page,
        name="bid_wage_decision",
    ),
    path(
        "bids/<uuid:bid_id>/cost-proposal/", costpages.cost_proposal_page, name="bid_cost_proposal"
    ),
    path("bids/<uuid:bid_id>/cost-proposal/data/", costpages.cost_data_page, name="bid_cost_data"),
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
    path("bids/<uuid:bid_id>/grids/<slug:key>/cell/", gridpages.grid_cell, name="bid_grid_cell"),
    path("bids/<uuid:bid_id>/grids/<slug:key>/draft/", gridpages.grid_draft, name="bid_grid_draft"),
    path("undo/", gridpages.undo, name="undo"),
    path(  # B83d2a (11.2a Grids, 6.3 grid_view)
        "bids/<uuid:bid_id>/grids/<slug:key>/views/",
        gridviewpages.grid_views,
        name="bid_grid_views",
    ),
    path("administration/thresholds/", thresholdpages.thresholds_page, name="thresholds_page"),
    path(
        "bids/<uuid:bid_id>/cost-proposal/workbook/",
        costpages.cost_workbook_download,
        name="bid_cost_workbook",
    ),
    path("administration/grid-views/", gridviewpages.shared_views, name="grid_views_shared"),
    path("bids/<uuid:bid_id>/quotes/rom/", rompages.rom_tab, name="bid_rom"),
    path("bids/<uuid:bid_id>/quotes/rom/new/", rompages.rom_new, name="bid_rom_new"),
    path(
        "bids/<uuid:bid_id>/quotes/rom/<str:rom_id>/plug/",
        plugpages.plug_dialog,
        name="bid_rom_plug",
    ),
    path(  # B91a (7.8a)
        "bids/<uuid:bid_id>/upload-checks/",
        uploadcheckpages.upload_checks_page,
        name="bid_upload_checks",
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
