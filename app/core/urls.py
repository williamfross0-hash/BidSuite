"""app.core URLs added from B14 on (included from app.config.urls, B14 plan Q2)."""

from django.urls import URLPattern, path, re_path

from app.core import (
    accountpages,
    certificationpages,
    cmmcpages,
    companypages,
    defaultspages,
    helpadminpages,
    installsettingspages,
    librarypages,
    licencepages,
    markupbondingpages,
    productionrates,
    ratecardpages,
    roledefaultpages,
    rompages,
    sizestatuspages,
    systempages,
    theme,
    thresholdpages,
    timingpages,
    tips,
    usability,
    workscopes,
    yearratepages,
)

BID = r"(?P<bid_ref>[A-Za-z0-9][A-Za-z0-9._-]{0,63})"  # matches app.core.files.BID_REF

urlpatterns: list[URLPattern] = [
    path("tips/dismiss/", tips.dismiss_page, name="tip_dismiss"),  # B82c1 (11.2a)
    path("help/usability/", usability.usability_page, name="usability"),  # B82c2 (11.2a)
    path("style.css", theme.stylesheet_view, name="stylesheet"),  # B83c (11.2a)
    path("preferences/", theme.preferences_page, name="preferences"),  # B83c (6.3)
    path("library/", librarypages.browse, name="library"),
    path("administration/system/", systempages.system_page, name="system"),
    path("administration/backups/", systempages.backups_page, name="backups"),
    path(
        "administration/install-settings/",
        installsettingspages.install_settings_page,
        name="install_settings",
    ),
    path("administration/library/publish/", librarypages.publish, name="library_publish"),
    re_path(rf"^bids/{BID}/library/$", librarypages.bid_library, name="bid_library"),
    re_path(
        rf"^bids/{BID}/library/(?P<entry_id>[0-9]{{1,18}})/copy/$",
        librarypages.copy,
        name="bid_library_copy",
    ),
    # B15a: Company settings -> Defaults (4D.3, Appendix B)
    path("administration/company/defaults/", defaultspages.defaults_page, name="defaults"),
    path("administration/help-topics/", helpadminpages.help_topics_page, name="help_topics_admin"),
    path("administration/accounts/", accountpages.accounts_page, name="accounts"),  # B93 (4A)
    path(
        "administration/accounts/review.csv",
        accountpages.account_review_csv,
        name="account_review_csv",
    ),  # fmt: skip
    path(
        "administration/accounts/<int:account_id>/",
        accountpages.account_page,
        name="account_detail",
    ),  # fmt: skip
    path(  # B91b (6.3)
        "administration/help-topics/<slug:key>/",
        helpadminpages.help_topic_page,
        name="help_topics_admin_one",
    ),
    path(  # B89
        "administration/configuration-review/",
        defaultspages.config_review_page,
        name="config_review",
    ),
    path(
        "administration/company/defaults/requests/",
        defaultspages.requests_page,
        name="default_requests",
    ),
    re_path(
        r"^administration/company/defaults/requests/(?P<request_id>[0-9]{1,18})/"
        r"(?P<action>approve|decline|withdraw)/$",
        defaultspages.request_action,
        name="default_request_action",
    ),
    re_path(
        r"^administration/company/defaults/(?P<key>Q[0-9]{1,2}|PD-[0-9]{2})/$",
        defaultspages.default_detail,
        name="default_detail",
    ),
    # B15b: Company settings -> Business units, Work types (1A, 4B, 4D.3)
    path(
        "administration/company/business-units/",
        companypages.business_units_page,
        name="business_units",
    ),
    re_path(
        r"^administration/company/business-units/(?P<code>[A-Z0-9-]{1,16})/$",
        companypages.business_unit_detail,
        name="business_unit_detail",
    ),
    path("administration/company/work-types/", companypages.work_types_page, name="work_types"),
    path("administration/company/cost-codes/", companypages.cost_codes_page, name="cost_codes"),
    # B15c1: approval threshold tiers and production mode (4D.3, AT-C13)
    path("administration/company/thresholds/", thresholdpages.thresholds_page, name="thresholds"),
    re_path(
        r"^administration/company/thresholds/requests/(?P<set_id>[0-9]{1,18})/"
        r"(?P<action>approve|decline|withdraw)/$",
        thresholdpages.threshold_action,
        name="threshold_action",
    ),
    re_path(
        r"^administration/company/thresholds/(?P<code>[A-Z0-9-]{1,16})/$",
        thresholdpages.threshold_unit,
        name="threshold_unit",
    ),
    path(
        "administration/company/production-mode/",
        thresholdpages.production_mode,
        name="production_mode",
    ),
    # B15c2: labor and service process rate cards (4D.3, AT-C14 company part)
    re_path(
        r"^administration/company/rate-cards/(?P<slug>labor|service)/$",
        ratecardpages.rate_cards_page,
        name="rate_cards",
    ),
    re_path(
        r"^administration/company/rate-cards/(?P<slug>labor|service)/new/$",
        ratecardpages.rate_card_new,
        name="rate_card_new",
    ),
    # B15c3a: role defaults (4D.3, 4D.6 role_default)
    path(
        "administration/company/role-defaults/",
        roledefaultpages.role_defaults_page,
        name="role_defaults",
    ),
    # B15c3b: standard markup bases and bonding (4D.3)
    path(
        "administration/company/markup-bases/",
        markupbondingpages.markup_bases_page,
        name="markup_bases",
    ),
    path("administration/company/bonding/", markupbondingpages.bonding_page, name="bonding"),
    # B15c4a: state licences and registration per business unit (4D.3)
    path("administration/company/licences/", licencepages.licences_page, name="licences"),
    path(
        "administration/company/registration/",
        licencepages.registration_page,
        name="registration",
    ),
    # B15c4b: size status by NAICS code (4D.3 group (1))
    path(
        "administration/company/size-status/",
        sizestatuspages.size_status_page,
        name="size_status",
    ),
    # B15c5a: socioeconomic certifications (4D.3 group (2))
    path(
        "administration/company/certifications/",
        certificationpages.certifications_page,
        name="certifications",
    ),
    # B15c5b: CMMC detail per business unit (4D.3 group (3), 4D.4 E)
    path("administration/company/cmmc/", cmmcpages.cmmc_page, name="cmmc"),
    # B15c6a: SAM.gov re-check window and late-change window (4D.3 group (4), 7.3)
    path("administration/company/timing/", timingpages.timing_page, name="timing"),
    path(  # B160
        "administration/company/production-rates/",
        productionrates.production_rates_page,
        name="production_rates",
    ),
    # CS1: Cost Summary settings (7.15.1)
    path("administration/company/year-rates/", yearratepages.year_rates_page, name="year_rates"),
    path(
        "administration/company/year-rates/new/",
        yearratepages.year_rates_new,
        name="year_rates_new",
    ),
    path("administration/company/scopes/", workscopes.work_scopes_page, name="work_scopes"),
    # B15c6b: ROM settings (4D.3, 7.4g, Appendix B PD-11)
    path("administration/company/rom/", rompages.rom_settings_page, name="rom_settings"),
    re_path(
        r"^administration/company/rom/requests/(?P<part>band|allowance|required)/"
        r"(?P<change_id>[0-9]{1,18})/(?P<action>approve|decline|withdraw)/$",
        rompages.rom_action,
        name="rom_action",
    ),
]
