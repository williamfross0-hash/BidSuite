"""The Form mapper pages (design 4C, 11.2 Administration; block B32b).

/administration/forms/mapper/: the mapped forms and the upload form (POST: upload).
/administration/forms/mapper/<form_id>/: map each field (POST action=map) and publish
(POST action=publish). Administrators only: signed-out visitors go to sign-in, others get
403. A refused action answers 400 with its message.
"""

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from app.core.access import is_administrator
from app.core.models import User
from app.forms.contracts import FieldKind, FormRefused
from app.forms.mapper import KINDS, SOURCES, publish, remove, set_mapping, upload_form
from app.forms.models import MappedForm


def _admin(request: HttpRequest) -> User | HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    user = request.user
    if not isinstance(user, User) or not is_administrator(user):
        raise PermissionDenied
    return user


def _render(request: HttpRequest, context: dict[str, object], status: int = 200) -> HttpResponse:
    base = {
        "forms": MappedForm.objects.order_by("form_id"),
        "kinds": {k.value: label for k, label in KINDS.items()},
        "sources": list(SOURCES),
        "fill": FieldKind.FILL.value,
    }
    return render(request, "forms/mapper.html", base | context, status=status)


@require_http_methods(["GET", "POST"])
def mapper_list(request: HttpRequest) -> HttpResponse:
    user = _admin(request)
    if isinstance(user, HttpResponse):
        return user
    if request.method == "GET":
        return _render(request, {})
    upload = request.FILES.get("file")
    try:
        if upload is None:
            raise FormRefused("choose a fillable PDF")
        made = upload_form(
            user,
            upload,
            request.POST.get("form_no", ""),
            request.POST.get("title", ""),
            request.POST.get("edition", ""),
            request.POST.get("attest_unclassified") == "yes",
        )
    except FormRefused as exc:
        return _render(request, {"errors": [str(exc)]}, status=400)
    return redirect("form_mapper_form", form_id=made.form_id)


@require_http_methods(["GET", "POST"])
def mapper_form(request: HttpRequest, form_id: str) -> HttpResponse:
    user = _admin(request)
    if isinstance(user, HttpResponse):
        return user
    form = MappedForm.objects.filter(form_id=form_id).first()
    if form is None:
        raise Http404
    done, errors, status = "", [], 200
    if request.method == "POST":
        try:
            if request.POST.get("action") == "remove":
                remove(form, user)
                done = "Removed from use. Fills already made from it are kept."
            elif request.POST.get("action") == "publish":
                publish(form, user)
                done = "Published: bid teams can fill it on each bid's Forms page."
            else:
                choices = {
                    row["pdf_field"]: (
                        request.POST.get(f"kind_{n}", row["kind"]),
                        request.POST.get(f"source_{n}", ""),
                    )
                    for n, row in enumerate(form.fields)
                }
                set_mapping(form, user, choices)
                done = "Mapping saved."
        except FormRefused as exc:
            errors, status = [str(exc)], 400
            form.refresh_from_db()
    return _render(request, {"form": form, "done": done, "errors": errors}, status=status)
