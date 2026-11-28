"""app.core URLs added from B14 on (included from app.config.urls, B14 plan Q2)."""

from django.urls import URLPattern, path, re_path

from app.core import librarypages

BID = r"(?P<bid_ref>[A-Za-z0-9][A-Za-z0-9._-]{0,63})"  # matches app.core.files.BID_REF

urlpatterns: list[URLPattern] = [
    path("library/", librarypages.browse, name="library"),
    path("administration/library/publish/", librarypages.publish, name="library_publish"),
    re_path(rf"^bids/{BID}/library/$", librarypages.bid_library, name="bid_library"),
    re_path(
        rf"^bids/{BID}/library/(?P<entry_id>[0-9]{{1,18}})/copy/$",
        librarypages.copy,
        name="bid_library_copy",
    ),
]
