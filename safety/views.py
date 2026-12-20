"""Views für Arbeitssicherheit: Modulseite und Unterweisungen."""

from __future__ import annotations

from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.access import CONTENT_ROLES, membership_required, station_module_required
from core.orga_models import in_reading_audience
from core.services import audit
from safety.forms import (
    SafetyFieldFormSet,
    SafetyFormMetaForm,
    SafetyRevisionForm,
    SafetySessionForm,
    answers_from_cleaned,
    build_answer_form,
    fields_from_formset,
    formset_initial,
)
from safety.models import SafetyForm, SafetyRecord, SafetySession
from safety.presets import install_presets
from safety.services import (
    can_manage,
    confirmation_refusal,
    display_name,
    due_state,
    due_states,
    open_counts,
    open_names,
    own_open,
    publish_revision,
    record_confirmation,
    trainee_names,
)

SIGNLIST_BLANK_ROWS = 5

# Ein Aufrufpunkt für die Uhr, damit Tests feste Zeiten einsetzen können.


def _now():
    return timezone.now()


def _today():
    return timezone.localtime(_now()).date()


@membership_required(allowed_roles=CONTENT_ROLES)
@station_module_required("safety_enabled")
@require_GET
def safety_dashboard(request):
    """Modulseite: ein Unterpunkt je Kachel, nur eingeschaltete Unterpunkte."""
    station = request.membership.station
    today = _today()
    trainings = None
    if station.safety_trainings_enabled:
        trainings = {"own_open": len(own_open(station, request.user, today)), "station_open": None}
        if can_manage(request.membership):
            trainings["station_open"] = sum(opened for opened, _total in open_counts(station, today).values())
    return render(request, "core/safety_dashboard.html", {"trainings": trainings})


def _training_or_404(request, pk: int) -> SafetyForm:
    """Vorlage der eigenen Wache; Entwürfe und „Außer Kraft“ sehen nur Verwaltende."""
    form = get_object_or_404(SafetyForm, pk=pk, station=request.membership.station, kind=SafetyForm.Kind.TRAINING)
    if form.status != SafetyForm.Status.ACTIVE and not can_manage(request.membership):
        raise Http404
    return form


def _require_manager(request) -> None:
    if not can_manage(request.membership):
        raise PermissionDenied


def _trainings_stack(view):
    """Gemeinsame Zugriffsregeln aller Unterweisungsseiten."""
    return membership_required(allowed_roles=CONTENT_ROLES)(
        station_module_required("safety_enabled")(station_module_required("safety_trainings_enabled")(view))
    )


def _manager_view(view):
    """Verwaltungsseite: Vorlage zuerst suchen (fremde Wache 404), dann Rolle prüfen (403)."""

    @wraps(view)
    def wrapped(request, pk, *args, **kwargs):
        form = _training_or_404(request, pk)
        _require_manager(request)
        return view(request, form, *args, **kwargs)

    return wrapped


@_trainings_stack
@require_POST
def safety_presets_install(request):
    _require_manager(request)
    created = install_presets(request.membership.station, request.user)
    if created:
        audit(
            request.user,
            request.membership.station,
            "safety.presets_installed",
            request.membership.station,
            {"count": created},
        )
        messages.success(request, _("%(n)s mitgelieferte Vorlagen als Entwurf übernommen.") % {"n": created})
    else:
        messages.info(request, _("Alle mitgelieferten Vorlagen sind bereits vorhanden."))
    return redirect("safety_trainings")


@_trainings_stack
@require_GET
def safety_trainings(request):
    station = request.membership.station
    today = _today()
    manager = can_manage(request.membership)
    forms_qs = SafetyForm.objects.filter(station=station, kind=SafetyForm.Kind.TRAINING)
    if not manager:
        forms_qs = forms_qs.filter(status=SafetyForm.Status.ACTIVE)
    forms = list(forms_qs.order_by("title"))
    active_forms = [f for f in forms if f.status == SafetyForm.Status.ACTIVE]
    states = due_states(active_forms, request.user, today)
    counts = open_counts(station, today) if manager else {}
    rows = []
    for form in forms:
        active = form.status == SafetyForm.Status.ACTIVE
        opened, total = counts.get(form.pk, (0, 0))
        rows.append(
            {
                "form": form,
                "due": states.get(form.pk) if active else None,
                "trained": total - opened if form.pk in counts else None,
                "total": total,
            }
        )
    return render(request, "core/safety_trainings.html", {"rows": rows, "manager": manager})


def _detail_context(request, form, *, bound=None):
    """Kontext der Detailseite; ``bound`` = (Termin-Id oder None, gebundenes Formular) nach Fehler."""
    today = _today()
    revision = form.latest_revision
    sessions = list(
        SafetySession.objects.filter(
            station=form.station,
            form=form,
            held_on__lte=today,
            held_on__gte=today - timedelta(days=SafetySession.CONFIRM_WINDOW_DAYS),
        )
        .select_related("instructor", "revision")
        .order_by("-held_on", "-pk")
    )
    records = list(SafetyRecord.objects.filter(form=form, user=request.user).select_related("revision"))
    done_sessions = {r.session_id for r in records if r.session_id}
    can_confirm = in_reading_audience(request.membership) and form.status == SafetyForm.Status.ACTIVE
    bound_id, bound_form = bound if bound else (None, None)
    session_rows = []
    for session in sessions:
        if session.pk in done_sessions:
            session_rows.append({"session": session, "done": True})
            continue
        answer = (
            bound_form
            if bound and bound_id == session.pk
            else build_answer_form(session.revision, auto_id=f"id_s{session.pk}_%s")
        )
        session_rows.append({"session": session, "done": False, "form": answer})
    main_form = None
    if revision is not None and not form.requires_oral_part:
        main_form = bound_form if bound and bound_id is None else build_answer_form(revision)
    return {
        "form": form,
        "revision": revision,
        "manager": can_manage(request.membership),
        "can_confirm": can_confirm,
        "main_form": main_form,
        "oral_wait": form.requires_oral_part and not sessions,
        "sessions": session_rows,
        "records": records,
        "due": due_state(form, request.user, today) if form.status == SafetyForm.Status.ACTIVE else None,
    }


@_trainings_stack
@require_GET
def safety_training_detail(request, pk: int):
    form = _training_or_404(request, pk)
    return render(request, "core/safety_training_detail.html", _detail_context(request, form))


def _posted_pk(raw: str) -> int | None:
    """Kennung aus einem Formularwert: nur nicht leere ASCII-Ziffern, höchstens 18 Zeichen."""
    if not raw or len(raw) > 18 or not (raw.isascii() and raw.isdecimal()):
        return None
    return int(raw)


def _shown_revision_is_current(request, revision) -> bool:
    """Die Selbstbestätigung nennt die angezeigte Version; nur die aktuelle zählt."""
    if revision is None:
        return False
    shown = _posted_pk(request.POST.get("revision", "").strip())
    return shown is not None and shown == revision.pk


@_trainings_stack
@require_POST
def safety_training_confirm(request, pk: int):
    form = _training_or_404(request, pk)
    today = _today()
    session = None
    raw_session = request.POST.get("session", "").strip()
    if raw_session:
        session_pk = _posted_pk(raw_session)
        if session_pk is None:
            raise Http404
        session = get_object_or_404(SafetySession, pk=session_pk, station=form.station, form=form)
    detail = redirect("safety_training_detail", pk=form.pk)
    refusal = confirmation_refusal(form, request.membership, session=session, today=today)
    if refusal:
        code, text = refusal
        if code == "forbidden":
            raise PermissionDenied(text)
        messages.error(request, text)
        return detail
    revision = session.revision if session is not None else form.latest_revision
    if revision is None or (session is None and not _shown_revision_is_current(request, revision)):
        messages.error(
            request, _("Die Unterweisung wurde inzwischen geändert. Bitte lies die neue Version und bestätige dann.")
        )
        return detail
    answer_form = build_answer_form(revision, request.POST, auto_id=f"id_s{session.pk}_%s" if session else "id_%s")
    if not answer_form.is_valid():
        context = _detail_context(request, form, bound=(session.pk if session else None, answer_form))
        return render(request, "core/safety_training_detail.html", context)
    try:
        record = record_confirmation(
            form, request.user, answers_from_cleaned(revision, answer_form.cleaned_data), session=session, now=_now()
        )
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return detail
    # Ohne Antworten im Audit-Text: nur Vorlage, Version und Termin.
    audit(
        request.user,
        form.station,
        "safety.training_confirmed",
        record,
        {"form_id": form.pk, "version": revision.version, "session_id": session.pk if session else None},
    )
    messages.success(request, _("Unterweisung bestätigt."))
    return detail


def _same_fields(revision, fields: list) -> bool:
    return revision is not None and revision.fields == fields


def _save_form_page(request, meta_form, revision_form, formset, form):
    """Speichert Vorlage und gegebenenfalls neue Version; Rückgabe: Fehlertext oder ``None``."""
    fields = fields_from_formset(formset)
    content = revision_form.cleaned_data["content"].strip()
    try:
        with transaction.atomic():
            if form is not None:
                # Sperre auf der Vorlage: zwei gleichzeitige Veröffentlichungen laufen nacheinander.
                form = SafetyForm.objects.select_for_update().get(pk=form.pk)
            old_status = form.status if form is not None else ""
            latest = form.latest_revision if form is not None else None
            changed = (latest is None and bool(content or fields)) or (
                latest is not None and (latest.content != content or not _same_fields(latest, fields))
            )
            if meta_form.cleaned_data["status"] == SafetyForm.Status.ACTIVE and latest is None and not changed:
                meta_form.add_error("status", _("Zum Inkraftsetzen braucht die Vorlage einen Inhalt oder Felder."))
                return None, None
            saved = meta_form.save(commit=False)
            if form is None:
                saved.station = request.membership.station
                saved.created_by = request.user
            saved.save()
            revision = publish_revision(saved, content=content, fields=fields, user=request.user) if changed else None
            # Nur Kennungen und Zahlen im Audit, keine Titel oder Texte.
            if saved.status != old_status:
                audit(
                    request.user,
                    saved.station,
                    "safety.form_status_changed",
                    saved,
                    {"form_id": saved.pk, "from": old_status, "to": saved.status},
                )
            if revision is not None:
                audit(
                    request.user,
                    saved.station,
                    "safety.revision_published",
                    revision,
                    {"form_id": saved.pk, "version": revision.version},
                )
    except ValidationError as exc:
        return None, " ".join(exc.messages)
    except IntegrityError:
        return None, _(
            "Die Formularvorlage wurde gleichzeitig geändert oder der Titel ist schon vergeben. Bitte erneut speichern."
        )
    return (saved, revision), None


@_trainings_stack
@require_http_methods(["GET", "POST"])
def safety_form_create(request):
    _require_manager(request)
    return _form_page(request, None)


@_trainings_stack
@require_http_methods(["GET", "POST"])
@_manager_view
def safety_form_edit(request, form):
    return _form_page(request, form)


def _form_page(request, form):
    station = request.membership.station
    latest = form.latest_revision if form is not None else None
    initial_fields = formset_initial(latest.fields) if latest else []
    page_error = None
    if request.method == "POST":
        meta_form = SafetyFormMetaForm(request.POST, instance=form, station=station)
        revision_form = SafetyRevisionForm(request.POST)
        formset = SafetyFieldFormSet(request.POST, initial=initial_fields)
        if meta_form.is_valid() and revision_form.is_valid() and formset.is_valid():
            result, page_error = _save_form_page(request, meta_form, revision_form, formset, form)
            if result is not None:
                saved, revision = result
                messages.success(request, _("Formularvorlage gespeichert."))
                if revision is not None:
                    messages.success(
                        request, _("Neue Version %(version)s veröffentlicht.") % {"version": revision.version}
                    )
                return redirect("safety_training_detail", pk=saved.pk)
            if page_error is None:
                page_error = _("Bitte Eingaben prüfen.")
    else:
        meta_form = SafetyFormMetaForm(instance=form, station=station)
        revision_form = SafetyRevisionForm(initial={"content": latest.content if latest else ""})
        formset = SafetyFieldFormSet(initial=initial_fields)
    return render(
        request,
        "core/safety_form_edit.html",
        {
            "form": form,
            "meta_form": meta_form,
            "revision_form": revision_form,
            "formset": formset,
            "page_error": page_error,
            "latest": latest,
        },
    )


@_trainings_stack
@require_http_methods(["GET", "POST"])
@_manager_view
def safety_session_create(request, form):
    revision = form.latest_revision
    if form.status != SafetyForm.Status.ACTIVE or revision is None:
        messages.error(request, _("Einen Termin gibt es nur für Formularvorlagen „In Kraft“ mit Version."))
        return redirect("safety_training_detail", pk=form.pk)
    station = request.membership.station
    today = _today()
    if request.method == "POST":
        session_form = SafetySessionForm(request.POST, station=station, today=today)
        if session_form.is_valid():
            try:
                session = SafetySession.objects.create(
                    station=station,
                    form=form,
                    revision=revision,
                    held_on=session_form.cleaned_data["held_on"],
                    instructor=session_form.cleaned_data["instructor"],
                    created_by=request.user,
                )
            except ValidationError as exc:
                session_form.add_error(None, " ".join(exc.messages))
            else:
                audit(
                    request.user,
                    station,
                    "safety.session_created",
                    session,
                    {
                        "form_id": form.pk,
                        "version": revision.version,
                        "session_id": session.pk,
                        "held_on": session.held_on.isoformat(),
                    },
                )
                messages.success(request, _("Termin angelegt."))
                return redirect("safety_training_detail", pk=form.pk)
    else:
        session_form = SafetySessionForm(station=station, today=today)
    return render(
        request,
        "core/safety_session_form.html",
        {"form": form, "revision": revision, "session_form": session_form},
    )


@_trainings_stack
@require_GET
@_manager_view
def safety_training_status(request, form):
    station = request.membership.station
    today = _today()
    active = form.status == SafetyForm.Status.ACTIVE
    opened, total = open_counts(station, today).get(form.pk, (0, 0)) if active else (0, 0)
    show_names = station.safety_names_agreed
    return render(
        request,
        "core/safety_training_status.html",
        {
            "form": form,
            "active": active,
            "opened": opened,
            "total": total,
            "trained": total - opened,
            "show_names": show_names,
            "names": open_names(form, today) if active and show_names else [],
        },
    )


@_trainings_stack
@require_GET
@never_cache
@_manager_view
def safety_session_signlist(request, form, session_pk: int):
    """Teilnehmerliste zum Unterschreiben (Druckansicht); speichert nichts.

    Sie ist der Anwesenheitsbogen und nennt deshalb alle Teilnehmenden, auch wenn die Wache
    die Namen offener Unterweisungen ausgeblendet hat.
    """
    session = get_object_or_404(
        SafetySession.objects.select_related("revision", "instructor"),
        pk=session_pk,
        station=form.station,
        form=form,
    )
    return render(
        request,
        "core/safety_session_signlist.html",
        {
            "paper_title": _("Teilnehmerliste"),
            "form": form,
            "session": session,
            "instructor_name": display_name(session.instructor),
            "names": trainee_names(form.station),
            "blank_rows": range(SIGNLIST_BLANK_ROWS),
            "generated_at": timezone.localtime(_now()),
        },
    )
