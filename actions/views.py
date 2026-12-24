from io import BytesIO
from email.message import EmailMessage
from email.policy import SMTP
from datetime import date, datetime, timedelta, timezone as datetime_timezone
from html import escape, unescape
import json
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, Count, F, IntegerField, OuterRef, Q, Subquery, When
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.html import strip_tags
from django.utils.text import slugify
from django.views.decorators.http import require_POST
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from plotly.io import to_html

from .forms import ClientForm, CommentForm, DeliverableCreateForm, DeliverableDeliveryForm, DeliverableForm, ProjectLotForm, ProjectPlanForm, EntryForm, FlashReportForm, MeetingForm, ProjectForm, ProjectMilestoneForm, ProjectPhaseForm, PresentationForm, PresentationSlideForm, RiskCommentForm, RiskForm, TodoCommentForm, TodoTaskForm, UsefulLinkForm, TrackingTableForm, TrackingItemForm, TrackingItemCommentForm
from .models import Client, Comment, Deliverable, ProjectLot, ProjectPlan, Entry, FlashReport, JiraExportSnapshot, JiraFilter, JiraParticipantCoefficient, Meeting, Project, ProjectMilestone, ProjectPhase, Presentation, PresentationSlide, Risk, RiskComment, RiskHistory, TodoTask, UsefulLink, TrackingTable, TrackingItem, TrackingItemComment
from .jira import JiraExportError, fetch_filter_worklogs
from .richtext import sanitize_rich_text


def presentations_index(request, project_id=None):
    selected_project = get_object_or_404(Project, pk=project_id) if project_id else None
    presentations = Presentation.objects.select_related("project").prefetch_related("slides").annotate(slide_count=Count("slides"))
    if selected_project:
        presentations = presentations.filter(project=selected_project)
        form_data = request.POST.copy() if request.method == "POST" else None
        if form_data is not None:
            form_data["project"] = str(selected_project.pk)
        form = PresentationForm(form_data, initial={"project": selected_project.pk})
        form.fields["project"].queryset = Project.objects.filter(pk=selected_project.pk)
        form.fields["project"].widget = forms.HiddenInput()
    else:
        form = PresentationForm(request.POST or None)
    presentations = list(presentations)
    for presentation in presentations:
        presentation.needs_risk_matrix = any(
            slide.content_type == PresentationSlide.ContentType.RISK_MATRIX
            or slide.second_content_type == PresentationSlide.ContentType.RISK_MATRIX
            for slide in presentation.slides.all()
        )
    if request.method == "POST" and form.is_valid():
        presentation = form.save()
        presentation.slides.create(order=1, title="Titre du slide")
        messages.success(request, "La pr\u00e9sentation a \u00e9t\u00e9 cr\u00e9\u00e9e.")
        return redirect("presentation_edit", pk=presentation.pk)
    return render(request, "actions/presentations.html", {
        "presentations": presentations,
        "form": form,
        "selected_project": selected_project,
        "active_module": "presentations",
    })


@require_POST
def duplicate_presentation(request, pk):
    original = get_object_or_404(Presentation.objects.prefetch_related("slides"), pk=pk)
    duplicate = Presentation.objects.create(
        project=original.project,
        title=f"{original.title[:192]} (copie)",
    )
    for slide in original.slides.all():
        slide_values = {
            field.attname: getattr(slide, field.attname)
            for field in slide._meta.concrete_fields
            if not field.primary_key and field.name != "presentation"
        }
        PresentationSlide.objects.create(presentation=duplicate, **slide_values)
    messages.success(request, "La présentation a été dupliquée.")
    return redirect("presentation_edit", pk=duplicate.pk)


def presentation_edit(request, pk):
    presentation = get_object_or_404(Presentation.objects.select_related("project").prefetch_related("slides"), pk=pk)
    bound_slide_form = None
    bound_slide_id = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "delete_presentation":
            presentation.delete()
            messages.success(request, "La présentation a été supprimée.")
            return redirect("project_presentations_index", project_id=presentation.project_id)
        if action == "update_title":
            presentation.title = request.POST.get("title", "").strip() or presentation.title
            presentation.save(update_fields=["title", "updated_at"])
            messages.success(request, "Le titre de la présentation a été enregistré.")
            return redirect("presentation_edit", pk=presentation.pk)
        if action == "add_slide":
            next_order = (presentation.slides.order_by("-order").values_list("order", flat=True).first() or 0) + 1
            presentation.slides.create(order=next_order, title="Nouveau slide")
            presentation.save(update_fields=["updated_at"])
            return redirect("presentation_edit", pk=presentation.pk)
        if action == "delete_slide":
            presentation.slides.filter(pk=request.POST.get("slide_id")).delete()
            presentation.save(update_fields=["updated_at"])
            messages.success(request, "Le slide a été supprimé.")
            return redirect("presentation_edit", pk=presentation.pk)
        slide = get_object_or_404(presentation.slides, pk=request.POST.get("slide_id"))
        form = PresentationSlideForm(request.POST, instance=slide, presentation=presentation)
        if form.is_valid():
            form.save()
            presentation.save(update_fields=["updated_at"])
            messages.success(request, "Le slide a été enregistré.")
            return redirect("presentation_edit", pk=presentation.pk)
        bound_slide_form = form
        bound_slide_id = slide.pk
    else:
        form = None
    slide_forms = [(slide, bound_slide_form if slide.pk == bound_slide_id else PresentationSlideForm(instance=slide, presentation=presentation)) for slide in presentation.slides.all()]
    return render(request, "actions/presentation_edit.html", {"presentation": presentation, "selected_project": presentation.project, "slide_forms": slide_forms, "active_module": "presentations"})


@require_POST
def autosave_presentation_title(request, pk):
    presentation = get_object_or_404(Presentation, pk=pk)
    title = request.POST.get("title", "").strip()
    if not title:
        return JsonResponse({"saved": False, "error": "Le titre de la présentation est obligatoire."}, status=400)
    if len(title) > 200:
        return JsonResponse({"saved": False, "error": "Le titre ne peut pas dépasser 200 caractères."}, status=400)
    presentation.title = title
    presentation.save(update_fields=["title", "updated_at"])
    return JsonResponse({"saved": True, "title": presentation.title})


@require_POST
def autosave_presentation_slide(request, pk, slide_id):
    presentation = get_object_or_404(Presentation, pk=pk)
    slide = get_object_or_404(PresentationSlide, pk=slide_id, presentation=presentation)
    form = PresentationSlideForm(request.POST, instance=slide, presentation=presentation)
    if not form.is_valid():
        errors = {name: [str(error) for error in field_errors] for name, field_errors in form.errors.items()}
        return JsonResponse({"saved": False, "errors": errors}, status=400)
    slide = form.save(commit=False)
    slide.save(update_fields=set(form.Meta.fields))
    presentation.save(update_fields=["updated_at"])
    return JsonResponse({"saved": True, "slide_id": slide.pk})


@require_POST
def reorder_presentation_slides(request, pk):
    presentation = get_object_or_404(Presentation, pk=pk)
    try:
        payload = json.loads(request.body)
        slide_ids = payload.get("slide_ids")
    except (json.JSONDecodeError, UnicodeDecodeError, AttributeError, TypeError):
        return JsonResponse({"saved": False, "error": "Ordre des slides invalide."}, status=400)
    if not isinstance(slide_ids, list) or any(type(slide_id) is not int for slide_id in slide_ids):
        return JsonResponse({"saved": False, "error": "Ordre des slides invalide."}, status=400)
    slides = list(presentation.slides.all())
    if len(slide_ids) != len(slides) or len(set(slide_ids)) != len(slide_ids) or set(slide_ids) != {slide.pk for slide in slides}:
        return JsonResponse({"saved": False, "error": "La liste des slides a changé. Rechargez la page."}, status=409)
    slides_by_id = {slide.pk: slide for slide in slides}
    for order, slide_id in enumerate(slide_ids, start=1):
        slides_by_id[slide_id].order = order
    with transaction.atomic():
        PresentationSlide.objects.bulk_update(slides, ["order"])
        presentation.save(update_fields=["updated_at"])
    return JsonResponse({"saved": True})


@require_POST
def delete_presentation(request, pk):
    presentation = get_object_or_404(Presentation, pk=pk)
    presentation.delete()
    messages.success(request, "La présentation a été supprimée.")
    return redirect("project_presentations_index", project_id=presentation.project_id)


def _presentation_preview_block(project, slide, content_type, planning, snapshot, consolidation, text_content, plotly_loaded, rida_kind_filter="", rida_priority_filter="", tracking_table=None):
    from django.utils.safestring import mark_safe

    block = {"subtitle": "", "headers": [], "rows": [], "matrix": None, "rich_html": mark_safe(sanitize_rich_text(text_content)) if text_content else ""}

    def clean_export_comment(value):
        value = re.sub(r"_x000[ad]_", "\n", str(value or ""), flags=re.IGNORECASE)
        return value.replace("\r\n", "\n").replace("\r", "\n")

    if content_type == PresentationSlide.ContentType.PLANNING and planning:
        block["subtitle"] = f"{planning.lot.name} · {planning.name}"
        gantt_html = build_planning_gantt(
            list(planning.phases.all()), list(planning.milestones.all()),
            include_plotlyjs="cdn" if not plotly_loaded else False,
            color_mode=slide.planning_gantt_color_mode, date_mode=slide.planning_gantt_date_mode,
        )
        if gantt_html:
            block["gantt_html"] = mark_safe(gantt_html)
            plotly_loaded = True
    elif content_type == PresentationSlide.ContentType.JIRA and snapshot:
        snapshot_data = snapshot.data or {}
        groups = snapshot_data.get("result_groups", [])
        sold_values = snapshot_data.get("label_sold_days", {})
        block["subtitle"] = f"{snapshot.name} · "
        if consolidation == PresentationSlide.JiraConsolidation.LABEL:
            consolidated = {}
            for group in groups:
                for label in group.get("labels") or ["Sans label"]:
                    totals = consolidated.setdefault(label, {key: 0 for key in ("actual_days", "original_estimate_days", "remaining_estimate_days", "landing_days", "delta_days")})
                    for key in totals:
                        totals[key] += group.get(key, 0) or 0
            has_sold = any(value not in (None, "") for value in sold_values.values())
            block["subtitle"] += "Consolidation par label"
            block["headers"] = ["Label"] + (["Vendu (j)"] if has_sold else []) + ["Original (j)", "Réel (j)", "Restant (j)", "Atterrissage (j)", "Écart (j)"]
            for label, totals in sorted(consolidated.items(), key=lambda pair: pair[0].casefold()):
                sold = sold_values.get(label, "")
                block["rows"].append([label] + ([f"{float(sold):.1f}" if sold not in (None, "") else "—"] if has_sold else []) + [f"{totals['original_estimate_days']:.1f}", f"{totals['actual_days']:.1f}", f"{totals['remaining_estimate_days']:.1f}", f"{totals['landing_days']:.1f}", f"{totals['delta_days']:+.1f}"])
            aggregate = {key: sum(row[key] for row in consolidated.values()) for key in ("original_estimate_days", "actual_days", "remaining_estimate_days", "landing_days", "delta_days")}
            block["rows"].append(["TOTAL"] + (["—"] if has_sold else []) + [f"{aggregate['original_estimate_days']:.1f}", f"{aggregate['actual_days']:.1f}", f"{aggregate['remaining_estimate_days']:.1f}", f"{aggregate['landing_days']:.1f}", f"{aggregate['delta_days']:+.1f}"])
        else:
            block["subtitle"] += "Consolidation par issue parente"
            block["headers"] = ["Issue parente", "Original (j)", "Réel (j)", "Restant (j)", "Atterrissage (j)", "Écart (j)"]
            block["rows"] = [[group.get("summary") or group.get("key") or "—", f"{group.get('original_estimate_days', 0):.1f}", f"{group.get('actual_days', 0):.1f}", f"{group.get('remaining_estimate_days', 0):.1f}", f"{group.get('landing_days', 0):.1f}", f"{group.get('delta_days', 0):+.1f}"] for group in groups]
            block["rows"].append(["TOTAL", f"{sum(group.get('original_estimate_days', 0) for group in groups):.1f}", f"{sum(group.get('actual_days', 0) for group in groups):.1f}", f"{sum(group.get('remaining_estimate_days', 0) for group in groups):.1f}", f"{sum(group.get('landing_days', 0) for group in groups):.1f}", f"{sum(group.get('delta_days', 0) for group in groups):+.1f}"])
    elif content_type == PresentationSlide.ContentType.RISK_MATRIX:
        risks = list(project.risks.all())
        impacts, probabilities, matrix_rows = ["Critique", "Fort", "Modéré", "Faible"], ["Critique", "Forte", "Modérée", "Faible"], []
        for row_index, impact in enumerate(impacts):
            cells = []
            for col_index, probability in enumerate(probabilities):
                severity = (4-row_index) * (4-col_index)
                color_class = "bg-rose-100" if severity >= 12 else "bg-orange-100" if severity >= 8 else "bg-amber-100" if severity >= 4 else "bg-emerald-100"
                cells.append({"count": sum(risk.impact == impact and risk.probability == probability for risk in risks), "color_class": color_class})
            matrix_rows.append({"impact": impact, "cells": cells})
        block["matrix"] = {"headers": ["Impact / Probabilité", *probabilities], "rows": matrix_rows}
    elif content_type == PresentationSlide.ContentType.RISKS:
        block["headers"] = ["Nom", "Impact", "Probabilité", "Tendance", "Dernier commentaire"]
        risks = project.risks.prefetch_related("comments")
        block["rows"] = []
        for risk in risks:
            last_comment = next(iter(risk.comments.all()), None)
            block["rows"].append([
                risk.title,
                risk.get_impact_display(),
                risk.get_probability_display(),
                risk.get_trend_display(),
                clean_export_comment(last_comment.text) if last_comment else "—",
            ])
    elif content_type == PresentationSlide.ContentType.RIDA:
        block["headers"] = ["Nom", "Responsable", "Type", "Statut", "Échéance", "Dernier commentaire"]
        entries = project.entries.exclude(status=Entry.Status.DONE).prefetch_related("comments")
        if rida_kind_filter:
            entries = entries.filter(kind=rida_kind_filter)
        if rida_priority_filter:
            entries = entries.filter(kind=Entry.Kind.ACTION, priority=rida_priority_filter)
        block["rows"] = []
        for entry in entries:
            comments = list(entry.comments.all())
            last_comment = comments[-1] if comments else None
            block["rows"].append([
                entry.measure,
                entry.owner or "—",
                entry.get_kind_display(),
                entry.get_status_display() if entry.status else "—",
                entry.due_date.strftime("%d/%m/%Y") if entry.due_date else "—",
                clean_export_comment(last_comment.text) if last_comment else "—",
            ])
    elif content_type == PresentationSlide.ContentType.DELIVERABLES:
        block["headers"] = ["Livrable", "Statut", "Livraison cible", "Livraison estim\u00e9e", "Validation cible", "Validation estim\u00e9e"]

        def display_delivery_date(value):
            return value.strftime("%d/%m/%Y") if value else "\u2014"

        deliverables = Deliverable.objects.filter(lot__project=project).select_related("lot").order_by(F("delivery_target_date").asc(nulls_last=True), "name")
        block["rows"] = [[
            deliverable.name,
            "Valid\u00e9" if deliverable.status == Deliverable.Status.DELIVERED else deliverable.get_status_display(),
            display_delivery_date(deliverable.delivery_target_date),
            display_delivery_date(deliverable.delivery_estimated_date),
            display_delivery_date(deliverable.validation_target_date),
            display_delivery_date(deliverable.validation_estimated_date),
        ] for deliverable in deliverables]
    elif content_type == PresentationSlide.ContentType.TRACKING_TABLE and tracking_table and tracking_table.project_id == project.pk:
        block["subtitle"] = tracking_table.name
        from django.utils.safestring import mark_safe
        labels = {"subject": "Sujet", "created_at": "Créé le", "updated_at": "Mis à jour le", "responsible": "Responsable", "theme": "Thème", "status": "Statut", "detail": "Détail", "due_date": "Échéance"}
        visible = ["subject"]
        visible += (["created_at"] if tracking_table.show_created_at else []) + (["updated_at"] if tracking_table.show_updated_at else [])
        visible += (["responsible"] if tracking_table.show_responsible else []) + (["theme"] if tracking_table.show_theme else [])
        visible += (["status"] if tracking_table.show_status else []) + (["detail"] if tracking_table.show_detail else []) + (["due_date"] if tracking_table.show_due_date else [])
        column_order = [key for key in (tracking_table.column_order or []) if key in visible]
        column_order += [key for key in visible if key not in column_order]
        block["headers"] = [labels[key] for key in column_order] + ["Dernier commentaire"]
        if "status" in column_order: block["status_column"] = column_order.index("status")
        for item in tracking_table.items.prefetch_related("comments"):
            values = {"subject": item.subject, "created_at": item.created_at.strftime("%d/%m/%Y"), "updated_at": item.updated_at.strftime("%d/%m/%Y"), "responsible": item.responsible or "—", "theme": item.theme or "—", "status": item.get_status_display() if item.status else "—", "detail": mark_safe(item.detail) if item.detail else "—", "due_date": item.due_date.strftime("%d/%m/%Y") if item.due_date else "—"}
            comments = list(item.comments.all())
            last_comment = comments[-1] if comments else None
            row = [values[key] for key in column_order] + [strip_tags(last_comment.text) if last_comment else "—"]
            block["rows"].append(row)
    return block, plotly_loaded


def preview_presentation(request, pk):
    presentation = get_object_or_404(
        Presentation.objects.select_related("project").prefetch_related(
            "slides__planning__phases", "slides__planning__milestones", "slides__planning__lot", "slides__jira_snapshot",
            "slides__second_planning__phases", "slides__second_planning__milestones", "slides__second_planning__lot", "slides__second_jira_snapshot", "slides__tracking_table__items", "slides__second_tracking_table__items",
        ), pk=pk,
    )
    preview_slides, plotly_loaded = [], False
    for slide in presentation.slides.all():
        slots = [(slide.content_type, slide.planning, slide.jira_snapshot, slide.jira_consolidation, slide.text_content, slide.rida_kind_filter, slide.rida_priority_filter, slide.tracking_table)]
        if slide.layout == PresentationSlide.Layout.TWO_COLUMNS:
            slots.append((slide.second_content_type, slide.second_planning, slide.second_jira_snapshot, slide.second_jira_consolidation, slide.second_text_content, slide.second_rida_kind_filter, slide.second_rida_priority_filter, slide.second_tracking_table))
        blocks = []
        for content_type, planning, snapshot, consolidation, text, rida_kind_filter, rida_priority_filter, tracking_table in slots:
            block, plotly_loaded = _presentation_preview_block(presentation.project, slide, content_type, planning, snapshot, consolidation, text, plotly_loaded, rida_kind_filter, rida_priority_filter, tracking_table)
            blocks.append(block)
        preview_slides.append({"title": slide.title or f"Slide {slide.order}", "layout": slide.layout, "blocks": blocks})
    if not preview_slides:
        preview_slides = [{"title": presentation.title, "layout": "single", "blocks": [{"subtitle": "Aucun slide n'a été ajouté à cette présentation.", "headers": [], "rows": [], "matrix": None}]}]
    return render(request, "actions/presentation_preview.html", {"presentation": presentation, "selected_project": presentation.project, "preview_slides": preview_slides, "print_mode": "print-pdf" in request.GET, "active_module": "presentations"})


@require_POST
def export_presentation_pptx(request, pk):
    """Build an editable 16:9 PowerPoint, embedding planning charts as PNG images."""
    from pptx import Presentation as PptxPresentation
    from pptx.dml.color import RGBColor
    from pptx.enum.dml import MSO_THEME_COLOR
    from pptx.enum.shapes import PP_PLACEHOLDER
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.oxml.ns import qn
    from pptx.util import Inches, Pt
    from html.parser import HTMLParser
    from .pptx_theme import open_cgi_presentation_template

    presentation = get_object_or_404(
        Presentation.objects.select_related("project", "project__client").prefetch_related(
            "slides__planning__phases", "slides__planning__milestones", "slides__planning__lot", "slides__jira_snapshot",
            "slides__second_planning__phases", "slides__second_planning__milestones", "slides__second_planning__lot", "slides__second_jira_snapshot",
        ), pk=pk,
    )
    try:
        deck = open_cgi_presentation_template(PptxPresentation)
    except Exception as exc:
        return HttpResponse(f"Impossible de charger le thème CGI : {exc}", status=503, content_type="text/plain; charset=utf-8")
    single_content_layout = next((layout for layout in deck.slide_layouts if layout.name.casefold() == "titre + contenu"), None)
    two_column_layout = next((layout for layout in deck.slide_layouts if layout.name.casefold() == "2 colonnes"), None)
    title_slide_layout = next((layout for layout in deck.slide_layouts if layout.name.casefold() == "titre a.2"), None)
    closing_slide_layout = next((layout for layout in deck.slide_layouts if layout.name.casefold() == "dernière diapo 1"), None)
    if not all((single_content_layout, two_column_layout, title_slide_layout, closing_slide_layout)):
        return HttpResponse("Une disposition nécessaire (Titre A.2, Titre + contenu, 2 colonnes ou Dernière diapo 1) est absente du thème CGI.", status=503, content_type="text/plain; charset=utf-8")
    title_page = deck.slides.add_slide(title_slide_layout)
    title_page.shapes.title.text = presentation.title
    client_name = presentation.project.client.name if presentation.project.client_id else ""
    project_subtitle = f"{client_name} - {presentation.project.name}" if client_name else presentation.project.name
    subtitle_placeholder = next((shape for shape in title_page.placeholders if shape.placeholder_format.type != PP_PLACEHOLDER.TITLE), None)
    if subtitle_placeholder:
        subtitle_placeholder.text = project_subtitle
    gantt_images = iter(upload.read() for upload in request.FILES.getlist("gantt_pngs"))
    risk_matrix_upload = request.FILES.get("risk_matrix_png")
    risk_matrix_png = risk_matrix_upload.read() if risk_matrix_upload else None

    def replace_content_placeholder(placeholder, inserted_shape, nvpr_xpath):
        """Populate the generic CGI placeholder with a real PowerPoint object."""
        if not placeholder:
            return
        marker = OxmlElement("p:ph")
        marker.set("type", "obj")
        marker.set("idx", str(placeholder.placeholder_format.idx))
        inserted_shape._element.xpath(nvpr_xpath)[0].append(marker)
        shape_tree = placeholder._element.getparent()
        shape_tree.remove(inserted_shape._element)
        shape_tree.replace(placeholder._element, inserted_shape._element)

    def add_text(slide, x, y, w, h, value, size=16, bold=False, color=(51, 65, 85)):
        box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        frame = box.text_frame
        frame.word_wrap = True
        frame.margin_left = frame.margin_right = Inches(.08)
        frame.margin_top = frame.margin_bottom = Inches(.04)
        frame.vertical_anchor = MSO_ANCHOR.TOP
        frame.text = value
        for paragraph in frame.paragraphs:
            paragraph.font.size = Pt(size)
            paragraph.font.bold = bold
            paragraph.font.color.theme_color = MSO_THEME_COLOR.ACCENT_1 if color == (79, 70, 229) else MSO_THEME_COLOR.TEXT_1
        return box

    def add_block(slide, item, x, y, width, height, text_placeholder=None):
        content_type, planning, snapshot, consolidation, text_content, rida_kind_filter, rida_priority_filter, tracking_table = item
        if content_type == PresentationSlide.ContentType.RISK_MATRIX:
            if not risk_matrix_png:
                raise ValueError("Image PNG de la matrice des risques manquante. Relancez l’export.")
            import struct
            image_width, image_height = struct.unpack(">II", risk_matrix_png[16:24])
            scale = min(width / image_width, height / image_height)
            fitted_width, fitted_height = image_width * scale, image_height * scale
            left, top = x + (width - fitted_width) / 2, y + (height - fitted_height) / 2
            picture = slide.shapes.add_picture(BytesIO(risk_matrix_png), Inches(left), Inches(top), width=Inches(fitted_width), height=Inches(fitted_height))
            replace_content_placeholder(text_placeholder, picture, "./p:nvPicPr/p:nvPr")
            return
        if content_type == PresentationSlide.ContentType.PLANNING and planning:
            if planning.phases.exists() or planning.milestones.exists():
                try:
                    png = BytesIO(next(gantt_images))
                except StopIteration:
                    raise ValueError("Image PNG du Gantt manquante. Relancez l’export depuis la page de présentation.")
                scale = min(width / 1400, height / 650)
                image_width, image_height = 1400 * scale, 650 * scale
                left, top = x + (width - image_width) / 2, y + (height - image_height) / 2
                picture = slide.shapes.add_picture(png, Inches(left), Inches(top), width=Inches(image_width), height=Inches(image_height))
                replace_content_placeholder(text_placeholder, picture, "./p:nvPicPr/p:nvPr")
            else:
                if text_placeholder:
                    text_placeholder.text = "Aucune donnée de planning."
                else:
                    add_text(slide, x, y, width, height, "Aucune donnée de planning.", 13)
            return
        block, _ = _presentation_preview_block(presentation.project, slide_obj, content_type, planning, snapshot, consolidation, text_content, False, rida_kind_filter, rida_priority_filter, tracking_table)
        if content_type == PresentationSlide.ContentType.TRACKING_TABLE and tracking_table:
            allowed_headers = {"Sujet", "Dernier commentaire"}
            if tracking_table.show_created_at: allowed_headers.add("Créé le")
            if tracking_table.show_updated_at: allowed_headers.add("Mis à jour le")
            allowed_headers.update(label for enabled, label in (
                (tracking_table.show_responsible, "Responsable"),
                (tracking_table.show_theme, "Thème"),
                (tracking_table.show_status, "Statut"),
                (tracking_table.show_detail, "Détail"),
                (tracking_table.show_due_date, "Échéance"),
            ) if enabled)
            keep_indexes = [index for index, header in enumerate(block.get("headers", [])) if header in allowed_headers]
            block["headers"] = [block["headers"][index] for index in keep_indexes]
            block["rows"] = [[row[index] for index in keep_indexes] for row in block.get("rows", [])]
            if "Statut" in block["headers"]:
                block["status_column"] = block["headers"].index("Statut")
            else:
                block.pop("status_column", None)
        subtitle = strip_tags(block.get("subtitle") or "")
        if content_type == PresentationSlide.ContentType.TRACKING_TABLE:
            subtitle = ""
        if block.get("rich_html"):
            class RichContentParser(HTMLParser):
                def __init__(self):
                    super().__init__(convert_charrefs=True)
                    self.blocks, self.runs, self.styles = [], [], []
                    self.heading = 0
                    self.list_stack = []
                    self.table_rows = None
                    self.table_row = None
                    self.cell_parts = None

                def flush_paragraph(self):
                    if self.runs:
                        list_info = None
                        if self.list_stack:
                            current_list = self.list_stack[-1]
                            if current_list[0] == "ol":
                                current_list[1] += 1
                            list_info = (current_list[0], len(self.list_stack) - 1, current_list[1])
                        self.blocks.append(("paragraph", list_info, self.heading, self.runs))
                    self.runs = []
                    self.heading = 0

                def handle_starttag(self, tag, attrs):
                    if tag in ("p", "div") or tag in ("h1", "h2", "h3", "h4", "h5", "h6") or tag == "li":
                        self.flush_paragraph()
                        if tag.startswith("h") and len(tag) == 2:
                            self.heading = int(tag[1])
                    if tag in ("ul", "ol"):
                        self.flush_paragraph()
                        self.list_stack.append([tag, 0])
                    if tag in ("b", "strong", "i", "em", "u", "a"):
                        self.styles.append(tag)
                    if tag == "table":
                        self.flush_paragraph()
                        self.table_rows = []
                    elif tag == "tr" and self.table_rows is not None:
                        self.table_row = []
                    elif tag in ("td", "th") and self.table_row is not None:
                        self.cell_parts = []
                    elif tag == "br":
                        self.runs.append(("\n", tuple(self.styles)))

                def handle_endtag(self, tag):
                    if tag in ("td", "th") and self.cell_parts is not None:
                        self.table_row.append("".join(self.cell_parts).strip())
                        self.cell_parts = None
                    elif tag == "tr" and self.table_row is not None:
                        self.table_rows.append(self.table_row)
                        self.table_row = None
                    elif tag == "table" and self.table_rows is not None:
                        self.flush_paragraph()
                        self.blocks.append(("table", self.table_rows))
                        self.table_rows = None
                    if tag in ("p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6"):
                        self.flush_paragraph()
                    if tag in ("ul", "ol") and self.list_stack:
                        self.list_stack.pop()
                    if tag in ("b", "strong", "i", "em", "u", "a") and tag in self.styles:
                        self.styles.remove(tag)

                def handle_data(self, data):
                    if self.cell_parts is not None:
                        self.cell_parts.append(data)
                    elif data and (not self.list_stack or data.strip()):
                        self.runs.append((data, tuple(self.styles)))

            parser = RichContentParser()
            parser.feed(block["rich_html"])
            parser.flush_paragraph()
            box = text_placeholder or slide.shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(height))
            frame = box.text_frame
            frame.clear()
            frame.word_wrap = True
            frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
            frame.margin_left = frame.margin_right = Inches(.08)
            frame.margin_top = frame.margin_bottom = Inches(.04)
            first_paragraph = True

            def next_rich_paragraph():
                nonlocal first_paragraph
                if first_paragraph:
                    first_paragraph = False
                    return frame.paragraphs[0]
                return frame.add_paragraph()

            def apply_native_list_format(paragraph, list_info):
                list_type, level, item_number = list_info
                paragraph.level = min(level, 8)
                p_pr = paragraph._p.get_or_add_pPr()
                p_pr.set("marL", str(457200 * (level + 1)))
                p_pr.set("indent", "-228600")
                if list_type == "ol":
                    marker = OxmlElement("a:buAutoNum")
                    marker.set("type", "arabicPeriod")
                    marker.set("startAt", str(item_number))
                else:
                    marker = OxmlElement("a:buChar")
                    marker.set("char", "•")
                p_pr.append(marker)

            if subtitle:
                paragraph = next_rich_paragraph()
                run = paragraph.add_run()
                run.text = subtitle
                run.font.bold = True
                run.font.color.theme_color = MSO_THEME_COLOR.ACCENT_1
                run.font.size = Pt(13)

            for content in parser.blocks:
                if content[0] == "paragraph":
                    _, list_info, heading, runs = content
                    paragraph = next_rich_paragraph()
                    if list_info:
                        apply_native_list_format(paragraph, list_info)
                    paragraph.space_after = Pt(6 if heading else 4)
                    for text, styles in runs:
                        pieces = text.split("\n")
                        for piece_index, piece in enumerate(pieces):
                            if piece:
                                run = paragraph.add_run()
                                run.text = piece
                                run.font.size = Pt(max(12, 22 - heading * 1.5) if heading else 16)
                                run.font.bold = heading > 0 or "b" in styles or "strong" in styles
                                run.font.italic = "i" in styles or "em" in styles
                                run.font.underline = "u" in styles or "a" in styles
                            if piece_index < len(pieces) - 1:
                                paragraph.add_line_break()
                else:
                    rows = content[1]
                    for row_index, row in enumerate(rows):
                        paragraph = next_rich_paragraph()
                        paragraph.space_after = Pt(2)
                        for cell_index, value in enumerate(row):
                            if cell_index:
                                separator = paragraph.add_run()
                                separator.text = "   |   "
                                separator.font.size = Pt(12)
                            run = paragraph.add_run()
                            run.text = value
                            run.font.size = Pt(12)
                            run.font.bold = row_index == 0
            return
        matrix = block.get("matrix")
        if matrix:
            rows = [["Impact / Probabilité", *matrix["headers"][1:]]]
            rows.extend([[row["impact"], *[str(cell["count"]) for cell in row["cells"]]] for row in matrix["rows"]])
            headers = []
        else:
            headers, rows = block.get("headers", []), block.get("rows", [])
        if content_type == PresentationSlide.ContentType.JIRA:
            subtitle = ""
            original_index = next((index for index, header in enumerate(headers) if str(header).strip().casefold().startswith("original")), None)
            if original_index is not None:
                headers = [header for index, header in enumerate(headers) if index != original_index]
                rows = [[value for index, value in enumerate(row) if index != original_index] for row in rows]

            def format_snapshot_number(value):
                text = str(value).strip()
                try:
                    number = float(text.replace(",", "."))
                except ValueError:
                    return value
                formatted = f"{number:.2f}".replace(".", ",")
                return f"+{formatted}" if text.startswith("+") and number >= 0 else formatted

            rows = [[row[0], *[format_snapshot_number(value) for value in row[1:]]] if row else row for row in rows]
        if not rows and not headers:
            if text_placeholder:
                text_placeholder.text = subtitle or "Aucun contenu sélectionné."
            else:
                add_text(slide, x, y, width, min(height, .5), "Aucun contenu sélectionné.", 13)
            return
        table_rows = ([headers] if headers else []) + rows
        columns = max(1, max(len(row) for row in table_rows))
        if subtitle:
            table_rows.insert(0, [subtitle] + [""] * (columns - 1))
        row_height = .5 if content_type == PresentationSlide.ContentType.DELIVERABLES else .42 if content_type in (PresentationSlide.ContentType.RIDA, PresentationSlide.ContentType.RISKS) else .32
        table_height = min(height, max(.55, row_height * len(table_rows)))
        table_shape = slide.shapes.add_table(len(table_rows), columns, Inches(x), Inches(y), Inches(width), Inches(table_height))
        table = table_shape.table
        table.first_row = bool(headers)
        table.horz_banding = False
        if subtitle and columns > 1:
            table.cell(0, 0).merge(table.cell(0, columns - 1))
        header_row = 1 if subtitle and headers else 0
        status_column = next((index + (1 if subtitle else 0) for index, header in enumerate(headers) if str(header).strip().casefold() == "statut"), None)
        status_colors = {
            "a débuter": ("E2E8F0", "334155"),
            "a valider": ("FEF3C7", "92400E"),
            "terminé": ("D1FAE5", "065F46"),
            "bloqué": ("FEE2E2", "991B1B"),
            "a démarrer": ("D0D0D0", "000000"),
            "à démarrer": ("D0D0D0", "000000"),
            "en cours": ("F5A623", "000000"),
            "en validation": ("FFFF00", "000000"),
            "validé": ("92D050", "000000"),
            "livré": ("92D050", "000000"),
        }
        risk_colors = {
            "impact": {"critique": "FECACA", "fort": "FED7AA", "mod\u00e9r\u00e9": "FEF3C7", "faible": "DCFCE7"},
            "probabilit\u00e9": {"critique": "FECACA", "forte": "FED7AA", "mod\u00e9r\u00e9e": "FEF3C7", "faible": "DCFCE7"},
            "tendance": {"am\u00e9lioration": "DCFCE7", "stable": "E2E8F0", "d\u00e9gradation": "FECACA"},
        }
        if content_type == PresentationSlide.ContentType.DELIVERABLES and columns == 6:
            for column, ratio in zip(table.columns, (.32, .14, .135, .135, .135, .135)):
                column.width = Inches(width * ratio)
        elif content_type == PresentationSlide.ContentType.RIDA and columns == 6:
            for column, ratio in zip(table.columns, (.23, .16, .12, .12, .13, .24)):
                column.width = Inches(width * ratio)
        elif content_type == PresentationSlide.ContentType.RISKS and columns == 5:
            for column, ratio in zip(table.columns, (.28, .13, .15, .15, .29)):
                column.width = Inches(width * ratio)

        def style_cell_borders(cell, show_left=False, show_right=False):
            tc_pr = cell._tc.get_or_add_tcPr()
            edges = ("lnL", "lnR", "lnT", "lnB")
            edge_tags = {qn(f"a:{edge}") for edge in edges}
            for existing in list(tc_pr):
                if existing.tag in edge_tags:
                    tc_pr.remove(existing)
            for edge_index, edge in enumerate(edges):
                line = tc_pr.find(qn(f"a:{edge}"))
                if line is None:
                    line = OxmlElement(f"a:{edge}")
                    # Border elements must precede the cell fill in DrawingML.
                    tc_pr.insert(edge_index, line)
                if (edge == "lnL" and not show_left) or (edge == "lnR" and not show_right):
                    line.append(OxmlElement("a:noFill"))
                    continue
                line.set("w", "9525")
                fill = OxmlElement("a:solidFill")
                color = OxmlElement("a:srgbClr")
                color.set("val", "5236AB")
                fill.append(color)
                line.append(fill)
                dash = OxmlElement("a:prstDash")
                dash.set("val", "solid")
                line.append(dash)
        for ri, row in enumerate(table_rows):
            for ci, value in enumerate(row):
                cell = table.cell(ri, ci)
                cell.text = strip_tags(str(value))
                cell.margin_left = cell.margin_right = Inches(.25 / 2.54)
                cell.margin_top = cell.margin_bottom = Inches(.13 / 2.54)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                status_color = status_colors.get(str(value).strip().casefold()) if ci == status_column else None
                is_header = bool(headers) and ri == header_row
                is_title = bool(subtitle) and ri == 0
                is_total = bool(row) and str(row[0]).strip().casefold() == "total"
                risk_color = None
                if content_type == PresentationSlide.ContentType.RISKS and not (is_header or is_title):
                    risk_field = str(headers[ci]).strip().casefold() if ci < len(headers) else ""
                    risk_color = risk_colors.get(risk_field, {}).get(str(value).strip().casefold())
                if status_color:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(status_color[0])
                elif risk_color:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(risk_color)
                elif is_header or is_title:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string("5236AB")
                else:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor(255, 255, 255)
                style_cell_borders(cell, show_left=ci == 0, show_right=ci == columns - 1)
                for paragraph in cell.text_frame.paragraphs:
                    paragraph.font.size = Pt(12)
                    paragraph.font.bold = is_header or is_title or is_total or (content_type == PresentationSlide.ContentType.DELIVERABLES and ci == 0)
                    if status_color:
                        paragraph.font.color.rgb = RGBColor.from_string(status_color[1])
                    elif is_header or is_title:
                        paragraph.font.color.theme_color = MSO_THEME_COLOR.LIGHT_1
                    else:
                        paragraph.font.color.theme_color = MSO_THEME_COLOR.TEXT_1
                    if content_type == PresentationSlide.ContentType.JIRA and ci > 0:
                        paragraph.alignment = PP_ALIGN.RIGHT
        replace_content_placeholder(text_placeholder, table_shape, "./p:nvGraphicFramePr/p:nvPr")

    try:
        for slide_obj in presentation.slides.all():
            is_two_columns = slide_obj.layout == PresentationSlide.Layout.TWO_COLUMNS
            page = deck.slides.add_slide(two_column_layout if is_two_columns else single_content_layout)
            page.shapes.title.text = slide_obj.title or f"Slide {slide_obj.order}"
            slots = [(slide_obj.content_type, slide_obj.planning, slide_obj.jira_snapshot, slide_obj.jira_consolidation, slide_obj.text_content, slide_obj.rida_kind_filter, slide_obj.rida_priority_filter, slide_obj.tracking_table)]
            if is_two_columns:
                slots.append((slide_obj.second_content_type, slide_obj.second_planning, slide_obj.second_jira_snapshot, slide_obj.second_jira_consolidation, slide_obj.second_text_content, slide_obj.second_rida_kind_filter, slide_obj.second_rida_priority_filter, slide_obj.second_tracking_table))
            title_placeholder_idx = page.shapes.title.placeholder_format.idx
            body_placeholders = sorted((shape for shape in page.placeholders if shape.placeholder_format.idx != title_placeholder_idx), key=lambda shape: shape.placeholder_format.idx)
            for slot_index, slot in enumerate(slots):
                placeholder = body_placeholders[slot_index] if slot_index < len(body_placeholders) else None
                if placeholder:
                    x = placeholder.left / Inches(1)
                    y = placeholder.top / Inches(1)
                    width = placeholder.width / Inches(1)
                    height = placeholder.height / Inches(1)
                else:
                    x, y, width, height = (.6, 1.4, 12.1, 5.5) if not is_two_columns else ((.6, 1.4, 5.9, 5.5) if slot_index == 0 else (6.8, 1.4, 5.9, 5.5))
                add_block(page, slot, x, y, width, height, text_placeholder=placeholder)
    except ValueError as exc:
        return HttpResponse(str(exc), status=400, content_type="text/plain; charset=utf-8")
    except Exception as exc:
        return HttpResponse(f"Impossible de générer le PowerPoint : {exc}", status=503, content_type="text/plain; charset=utf-8")
    if not presentation.slides.exists():
        page = deck.slides.add_slide(single_content_layout)
        page.shapes.title.text = presentation.title
        empty_content = next(shape for shape in page.placeholders if shape.placeholder_format.idx != page.shapes.title.placeholder_format.idx)
        empty_content.text = "Aucun slide n'a été ajouté à cette présentation."
    deck.slides.add_slide(closing_slide_layout)
    output = BytesIO()
    deck.save(output)
    output.seek(0)
    response = HttpResponse(output.getvalue(), content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation")
    response["Content-Disposition"] = f'attachment; filename="{slugify(presentation.title) or "presentation"}.pptx"'
    return response


def export_presentation_pdf(request, pk):
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, PageBreak, KeepInFrame

    presentation = get_object_or_404(Presentation.objects.select_related("project").prefetch_related("slides__planning__phases", "slides__planning__milestones", "slides__jira_snapshot"), pk=pk)
    slides = list(presentation.slides.all())
    if not slides:
        slides = [None]
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="SlideTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=26, leading=31, textColor=colors.HexColor("#252a31"), alignment=0, spaceAfter=12*mm))
    styles.add(ParagraphStyle(name="SlideBody", parent=styles["BodyText"], fontName="Helvetica", fontSize=12, leading=17, textColor=colors.HexColor("#334155"), spaceAfter=4*mm))
    styles.add(ParagraphStyle(name="SlideLabel", parent=styles["Heading2"], fontSize=15, leading=19, textColor=colors.HexColor("#5554c5"), spaceBefore=2*mm, spaceAfter=4*mm))
    page_size = (960, 540)  # 16:9
    buffer = BytesIO()
    story = []

    def para(value, style="SlideBody"):
        safe = value or ""
        safe = re.sub(r"</?(?:div|p|blockquote)[^>]*>", "<br/><br/>", safe, flags=re.I)
        safe = re.sub(r"<li>", "- ", safe, flags=re.I)
        safe = re.sub(r"</?(?:ul|ol|li)[^>]*>", "<br/>", safe, flags=re.I)
        safe = re.sub(r"<strong>", "<b>", safe, flags=re.I).replace("</strong>", "</b>")
        safe = re.sub(r"<em>", "<i>", safe, flags=re.I).replace("</em>", "</i>")
        safe = re.sub(r"<br\s*/?>", "<br/>", safe, flags=re.I)
        safe = re.sub(r"<(?!/?(?:b|strong|i|em|u|br)(?:\\s|>|/))[^>]*>", "", safe, flags=re.I)
        return Paragraph(safe, styles[style])

    for index, slide in enumerate(slides):
        slide_story = [Paragraph(escape(slide.title if slide else presentation.title), styles["SlideTitle"])]
        if slide is None:
            slide_story.append(Paragraph("Aucun slide n'a été ajouté à cette présentation.", styles["SlideBody"]))
            story.append(KeepInFrame(page_size[0] - 80, page_size[1] - 76, slide_story, mode="shrink", hAlign="LEFT", vAlign="TOP"))
            continue
        project = presentation.project
        content_type = slide.content_type
        if content_type == PresentationSlide.ContentType.PLANNING and slide.planning_id:
            slide_story.append(Paragraph(f"{escape(slide.planning.lot.name)} · {escape(slide.planning.name)}", styles["SlideLabel"]))
            date_mode = slide.planning_gantt_date_mode
            rows = [["Élément", "Dates affichées", "Statut"]]
            phase_progress_colors = {"starting": "#94a3b8", "doing": "#6366f1", "done": "#10b981"}
            milestone_progress_colors = {"upcoming": "#f59e0b", "validated": "#059669"}

            def format_planning_dates(target_start, target_end, estimated_start, estimated_end):
                target = f"{target_start:%d/%m/%Y} - {target_end:%d/%m/%Y}"
                estimated_start = estimated_start or target_start
                estimated_end = estimated_end or target_end
                estimated = f"{estimated_start:%d/%m/%Y} - {estimated_end:%d/%m/%Y}"
                if date_mode == FlashReport.PlanningGanttDateMode.TARGET:
                    return target
                if date_mode == FlashReport.PlanningGanttDateMode.ESTIMATED:
                    return estimated
                if estimated_start != target_start or estimated_end != target_end:
                    return f"Cible : {target} / Estimé : {estimated}"
                return target

            for phase in slide.planning.phases.all():
                color = phase.color if slide.planning_gantt_color_mode == FlashReport.PlanningGanttColorMode.CUSTOM else phase_progress_colors.get(phase.status, "#6366f1")
                name = Paragraph(f'<font color="{color}">{escape(phase.name)}</font>', styles["SlideBody"])
                rows.append([name, format_planning_dates(phase.start_date, phase.end_date, phase.estimated_start_date, phase.estimated_end_date), phase.get_status_display()])
            for milestone in slide.planning.milestones.all():
                color = milestone.color if slide.planning_gantt_color_mode == FlashReport.PlanningGanttColorMode.CUSTOM else milestone_progress_colors.get(milestone.status, "#f59e0b")
                name = Paragraph(f'<font color="{color}">{escape(milestone.name)}</font>', styles["SlideBody"])
                rows.append([name, format_planning_dates(milestone.due_date, milestone.due_date, milestone.estimated_due_date, milestone.estimated_due_date), milestone.get_status_display()])
            slide_story.append(Table([[cell if isinstance(cell, Paragraph) else para(escape(str(cell))) for cell in row] for row in rows], colWidths=[300, 410, 170], repeatRows=1, style=[("BACKGROUND",(0,0),(-1,0),colors.HexColor("#eef2ff")),("TEXTCOLOR",(0,0),(-1,0),colors.HexColor("#3730a3")),("GRID",(0,0),(-1,-1),.4,colors.HexColor("#dbe1ea")),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("TOPPADDING",(0,0),(-1,-1),8),("BOTTOMPADDING",(0,0),(-1,-1),8)]))
        elif content_type == PresentationSlide.ContentType.JIRA and slide.jira_snapshot_id:
            data = slide.jira_snapshot.data or {}
            groups = data.get("result_groups", [])
            sold_values = data.get("label_sold_days", {})
            if slide.jira_consolidation == PresentationSlide.JiraConsolidation.LABEL:
                consolidated = {}
                for group in groups:
                    for label in group.get("labels") or ["Sans label"]:
                        totals = consolidated.setdefault(label, {key: 0 for key in ("actual_days", "original_estimate_days", "remaining_estimate_days", "landing_days", "delta_days")})
                        for key in totals:
                            totals[key] += group.get(key, 0) or 0
                has_sold = any(value not in (None, "") for value in sold_values.values())
                rows = [["Label", *( ["Vendu (j)"] if has_sold else []), "Original (j)", "Réel (j)", "Restant (j)", "Atterrissage (j)", "Écart (j)"]]
                for label, totals in sorted(consolidated.items(), key=lambda item: item[0].casefold()):
                    sold = sold_values.get(label, "")
                    values = [label, *([f"{float(sold):.1f}" if sold not in (None, "") else "—"] if has_sold else []), f"{totals['original_estimate_days']:.1f}", f"{totals['actual_days']:.1f}", f"{totals['remaining_estimate_days']:.1f}", f"{totals['landing_days']:.1f}", f"{totals['delta_days']:+.1f}"]
                    rows.append(values)
                aggregate = {key: sum(item[key] for item in consolidated.values()) for key in ("original_estimate_days", "actual_days", "remaining_estimate_days", "landing_days", "delta_days")}
                rows.append(["TOTAL", *(["—"] if has_sold else []), f"{aggregate['original_estimate_days']:.1f}", f"{aggregate['actual_days']:.1f}", f"{aggregate['remaining_estimate_days']:.1f}", f"{aggregate['landing_days']:.1f}", f"{aggregate['delta_days']:+.1f}"])
                col_widths = [205] + ([95] if has_sold else []) + [116] * 5
                consolidation_label = "Consolidation par label"
            else:
                rows = [["Issue parente", "Original (j)", "Réel (j)", "Restant (j)", "Atterrissage (j)", "Écart (j)"]]
                rows += [[g.get("summary") or g.get("key") or "—", f"{g.get('original_estimate_days',0):.1f}", f"{g.get('actual_days',0):.1f}", f"{g.get('remaining_estimate_days',0):.1f}", f"{g.get('landing_days',0):.1f}", f"{g.get('delta_days',0):+.1f}"] for g in groups]
                rows.append(["TOTAL", f"{sum(g.get('original_estimate_days',0) for g in groups):.1f}", f"{sum(g.get('actual_days',0) for g in groups):.1f}", f"{sum(g.get('remaining_estimate_days',0) for g in groups):.1f}", f"{sum(g.get('landing_days',0) for g in groups):.1f}", f"{sum(g.get('delta_days',0) for g in groups):+.1f}"])
                col_widths = [280,120,110,110,130,100]
                consolidation_label = "Consolidation par issue parente"
            slide_story.append(Paragraph(f"{escape(slide.jira_snapshot.name)} · {consolidation_label}", styles["SlideLabel"]))
            jira_table_style = [("BACKGROUND",(0,0),(-1,0),colors.HexColor("#eef2ff")),("BACKGROUND",(0,-1),(-1,-1),colors.HexColor("#f1f5f9")),("FONTNAME",(0,-1),(-1,-1),"Helvetica-Bold"),("GRID",(0,0),(-1,-1),.4,colors.HexColor("#dbe1ea")),("ALIGN",(1,1),(-1,-1),"RIGHT"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6)]
            slide_story.append(Table([[para(escape(str(c))) for c in row] for row in rows], colWidths=col_widths, repeatRows=1, style=jira_table_style))
        elif content_type == PresentationSlide.ContentType.RISK_MATRIX:
            risks = list(project.risks.all())
            levels = ["Critique", "Fort", "Modéré", "Faible"]
            probs = ["Critique", "Forte", "Modérée", "Faible"]
            rows = [["Impact / Probabilité", *probs]]
            for impact in levels:
                rows.append([impact] + [str(sum(1 for r in risks if r.impact == impact and r.probability == prob)) for prob in probs])
            matrix_styles = [("BACKGROUND",(0,0),(-1,0),colors.HexColor("#eef2ff")),("BACKGROUND",(0,1),(0,-1),colors.HexColor("#f1f5f9")),("GRID",(0,0),(-1,-1),1,colors.white),("ALIGN",(0,0),(-1,-1),"CENTER"),("VALIGN",(0,0),(-1,-1),"MIDDLE")]
            for row_index in range(4):
                for col_index in range(4):
                    severity = (4-row_index) * (4-col_index)
                    cell_color = "#fecaca" if severity >= 12 else "#fed7aa" if severity >= 8 else "#fef3c7" if severity >= 4 else "#dcfce7"
                    matrix_styles.append(("BACKGROUND", (col_index+1,row_index+1), (col_index+1,row_index+1), colors.HexColor(cell_color)))
            slide_story.append(Table([[para(escape(str(c))) for c in row] for row in rows], colWidths=[210]+[180]*4, rowHeights=[45]*5, style=matrix_styles))
        elif content_type in (PresentationSlide.ContentType.RISKS, PresentationSlide.ContentType.RIDA, PresentationSlide.ContentType.DELIVERABLES, PresentationSlide.ContentType.TRACKING_TABLE):
            if content_type == PresentationSlide.ContentType.RISKS:
                col_widths = [115, 440, 275]
                items = [(r.reference, r.title, f"Impact {r.impact} · Probabilité {r.probability} · {r.trend}") for r in project.risks.all()]
                headers = ["Réf.", "Risque", "Niveau"]
            elif content_type == PresentationSlide.ContentType.RIDA:
                col_widths = [115, 440, 275]
                items = [(e.reference, e.measure, f"{e.get_kind_display()} · {e.owner or '—'} · {e.get_status_display() if e.status else '—'}") for e in project.entries.all()]
                headers = ["Réf.", "Élément RIDA", "Responsable / statut"]
            elif content_type == PresentationSlide.ContentType.DELIVERABLES:
                items = [(d.name, "Valid\u00e9" if d.status == Deliverable.Status.DELIVERED else d.get_status_display(), d.delivery_target_date.strftime("%d/%m/%Y") if d.delivery_target_date else "\u2014", d.delivery_estimated_date.strftime("%d/%m/%Y") if d.delivery_estimated_date else "\u2014", d.validation_target_date.strftime("%d/%m/%Y") if d.validation_target_date else "\u2014", d.validation_estimated_date.strftime("%d/%m/%Y") if d.validation_estimated_date else "\u2014") for d in Deliverable.objects.filter(lot__project=project).select_related("lot").order_by(F("delivery_target_date").asc(nulls_last=True), "name")]
                headers = ["Livrable", "Statut", "Livraison cible", "Livraison estim\u00e9e", "Validation cible", "Validation estim\u00e9e"]
                col_widths = [260, 100, 130, 130, 130, 130]
            else:
                tracking_table = slide.tracking_table if content_type == PresentationSlide.ContentType.TRACKING_TABLE else None
                labels = {"subject": "Sujet", "created_at": "Créé le", "updated_at": "Mis à jour le", "responsible": "Responsable", "theme": "Thème", "status": "Statut", "detail": "Détail", "due_date": "Échéance"}
                visible = ["subject"]
                if tracking_table and tracking_table.show_created_at: visible.append("created_at")
                if tracking_table and tracking_table.show_updated_at: visible.append("updated_at")
                if tracking_table and tracking_table.show_responsible: visible.append("responsible")
                if tracking_table and tracking_table.show_theme: visible.append("theme")
                if tracking_table and tracking_table.show_status: visible.append("status")
                if tracking_table and tracking_table.show_detail: visible.append("detail")
                if tracking_table and tracking_table.show_due_date: visible.append("due_date")
                column_order = [key for key in (tracking_table.column_order or []) if key in visible] if tracking_table else visible
                column_order += [key for key in visible if key not in column_order]
                headers = [labels[key] for key in column_order] + ["Dernier commentaire"]
                items = []
                if tracking_table and tracking_table.project_id == project.pk:
                    for item in tracking_table.items.prefetch_related("comments"):
                        values = {"subject": item.subject, "created_at": item.created_at.strftime("%d/%m/%Y"), "updated_at": item.updated_at.strftime("%d/%m/%Y"), "responsible": item.responsible or "—", "theme": item.theme or "—", "status": item.get_status_display() if item.status else "—", "detail": strip_tags(item.detail) or "—", "due_date": item.due_date.strftime("%d/%m/%Y") if item.due_date else "—"}
                        comments = list(item.comments.all())
                        last_comment = comments[-1] if comments else None
                        row = [values[key] for key in column_order] + [strip_tags(last_comment.text) if last_comment else "—"]
                        items.append(tuple(row))
                col_widths = [880 / max(1, len(headers))] * len(headers)
            rows = [headers] + [list(row) for row in items]
            tracking_style = [("BACKGROUND",(0,0),(-1,0),colors.HexColor("#eef2ff")),("GRID",(0,0),(-1,-1),.4,colors.HexColor("#dbe1ea")),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7)]
            if content_type == PresentationSlide.ContentType.TRACKING_TABLE and tracking_table and tracking_table.show_status and "status" in column_order:
                status_index = column_order.index("status")
                status_tones = {"a débuter": "#f1f5f9", "en cours": "#dbeafe", "a valider": "#fef3c7", "terminé": "#e0e7ff", "validé": "#d1fae5", "bloqué": "#fee2e2"}
                for row_index, row in enumerate(rows[1:], start=1):
                    tone = status_tones.get(str(row[status_index]).casefold())
                    if tone: tracking_style.append(("BACKGROUND", (status_index, row_index), (status_index, row_index), colors.HexColor(tone)))
            slide_story.append(Table([[para(escape(str(c))) for c in row] for row in rows], colWidths=col_widths, repeatRows=1, style=tracking_style))
        rich_text_contents = [content for content in (slide.text_content, slide.second_text_content if slide.layout == PresentationSlide.Layout.TWO_COLUMNS else "") if content]
        if rich_text_contents:
            slide_story.append(Spacer(1, 10*mm))
            for rich_text in rich_text_contents:
                slide_story.append(para(rich_text))
        story.append(KeepInFrame(page_size[0] - 80, page_size[1] - 76, slide_story, mode="shrink", hAlign="LEFT", vAlign="TOP"))
        if index < len(slides) - 1:
            story.append(PageBreak())

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.setFont("Helvetica", 9)
        canvas.drawString(40, 22, f"{presentation.project.name} · {presentation.title}")
        canvas.drawRightString(page_size[0]-40, 22, f"{doc.page} / {len(slides)}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buffer, pagesize=page_size, leftMargin=40, rightMargin=40, topMargin=38, bottomMargin=38, title=presentation.title, author=presentation.project.name)
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{slugify(presentation.title) or "presentation"}.pdf"'
    return response

def project_for_id(value):
    try:
        project_id = int(value)
    except (TypeError, ValueError):
        return None
    return Project.objects.filter(pk=project_id).first()


def filtered_entries(request, project):
    latest_comment = Comment.objects.filter(entry=OuterRef("pk")).order_by("-created_at", "-id").values("text")[:1]
    entries = Entry.objects.annotate(last_comment_text=Subquery(latest_comment))
    entries = entries.filter(project=project) if project else entries.none()
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "active")
    kind = request.GET.get("kind", Entry.Kind.ACTION)
    if query:
        entries = entries.filter(Q(reference__icontains=query) | Q(theme__icontains=query) | Q(measure__icontains=query) | Q(owner__icontains=query) | Q(comments__text__icontains=query)).distinct()
    if status == "active":
        entries = entries.exclude(status=Entry.Status.DONE)
    elif status:
        entries = entries.filter(status=status)
    if kind:
        entries = entries.filter(kind=kind)
    return entries, query, status, kind


def home_meeting_week(meetings, today):
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    by_day = {}
    for meeting in meetings.filter(meeting_date__range=(today, week_end)).order_by("meeting_date", "meeting_time", "name", "id"):
        by_day.setdefault(meeting.meeting_date, []).append(meeting)
    return [
        {"date": week_start + timedelta(days=offset), "meetings": by_day.get(week_start + timedelta(days=offset), [])}
        for offset in range(7)
    ], week_end


def index(request):
    projects = Project.objects.annotate(
        entry_count=Count("entries"),
        open_action_count=Count(
            "entries",
            filter=Q(entries__kind=Entry.Kind.ACTION) & ~Q(entries__status=Entry.Status.DONE),
        ),
    )
    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    expanded = request.GET.get("range") == "30"
    end_date = today + timedelta(days=30) if expanded else week_end
    due_actions = Entry.objects.filter(
        kind=Entry.Kind.ACTION,
        due_date__lte=end_date,
    ).exclude(status=Entry.Status.DONE).select_related("project").order_by("project__name", "due_date", "reference")
    open_todo_tasks = TodoTask.objects.exclude(status=TodoTask.Status.DONE)
    todo_task_count = open_todo_tasks.count()
    due_todo_tasks = open_todo_tasks.filter(planned_date__lte=end_date).select_related("project").order_by("project__name", "planned_date", "id")
    upcoming_meetings = Meeting.objects.filter(meeting_date__gte=today).select_related("project").order_by("meeting_date", "meeting_time", "name", "id")
    home_week_days, home_week_end = home_meeting_week(upcoming_meetings, today)
    context = {
        "projects": projects,
        "due_actions": due_actions,
        "todo_tasks": due_todo_tasks[:10],
        "todo_task_count": todo_task_count,
        "home_week_days": home_week_days,
        "upcoming_meetings": upcoming_meetings.filter(meeting_date__gt=home_week_end),
        "range_expanded": expanded,
        "week_start": week_start,
        "period_end": end_date,
        "title": "Vue d’ensemble",
    }
    return render(request, "actions/dashboard.html", context)


def tracking_tables(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    if request.method == "POST":
        form = TrackingTableForm(request.POST)
        if form.is_valid():
            table = form.save(commit=False); table.project = project; table.save()
            return redirect("tracking_table", project_id=project.pk, table_id=table.pk)
    form = TrackingTableForm()
    return render(request, "actions/tracking_tables.html", {"selected_project": project, "tables": project.tracking_tables.all(), "form": form, "active_module": "tracking"})


def tracking_table_edit(request, project_id, table_id):
    project = get_object_or_404(Project, pk=project_id)
    table = get_object_or_404(TrackingTable, pk=table_id, project=project)
    form = TrackingTableForm(request.POST or None, instance=table)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Le tableau de suivi a été modifié.")
        return redirect("tracking_tables", project_id=project.pk)
    return render(request, "actions/tracking_table_edit.html", {"selected_project": project, "table": table, "form": form, "active_module": "tracking"})


@require_POST
def tracking_table_delete(request, project_id, table_id):
    project = get_object_or_404(Project, pk=project_id)
    table = get_object_or_404(TrackingTable, pk=table_id, project=project)
    table_name = table.name
    table.delete()
    messages.success(request, f"Le tableau « {table_name} » a été supprimé.")
    return redirect("tracking_tables", project_id=project.pk)


def tracking_table(request, project_id, table_id):
    project = get_object_or_404(Project, pk=project_id)
    table = get_object_or_404(TrackingTable, pk=table_id, project=project)
    from django.utils.safestring import mark_safe
    labels = {"subject": "Sujet", "created_at": "Créé le", "updated_at": "Mis à jour le", "responsible": "Responsable", "theme": "Thème", "status": "Statut", "detail": "Détail", "due_date": "Échéance"}
    visible = ["subject"]
    visible += (["created_at"] if table.show_created_at else []) + (["updated_at"] if table.show_updated_at else [])
    visible += (["responsible"] if table.show_responsible else []) + (["theme"] if table.show_theme else [])
    visible += (["status"] if table.show_status else []) + (["detail"] if table.show_detail else []) + (["due_date"] if table.show_due_date else [])
    order = [key for key in (table.column_order or []) if key in visible]
    order += [key for key in visible if key not in order]
    columns = [{"key": key, "label": labels[key]} for key in order]
    status_styles = {"starting": "bg-slate-100 text-slate-700", "doing": "bg-blue-100 text-blue-800", "to_validate": "bg-amber-100 text-amber-800", "done": "bg-indigo-100 text-indigo-800", "validated": "bg-emerald-100 text-emerald-800", "blocked": "bg-rose-100 text-rose-800"}
    rows = []
    for item in table.items.annotate(comment_count=Count("comments")).prefetch_related("comments"):
        values = {"subject": item.subject, "created_at": item.created_at.strftime("%d/%m/%Y %H:%M"), "updated_at": item.updated_at.strftime("%d/%m/%Y %H:%M"), "responsible": item.responsible or "—", "theme": item.theme or "—", "status": item.get_status_display() if item.status else "—", "detail": mark_safe(item.detail) if item.detail else "—", "due_date": item.due_date.strftime("%d/%m/%Y") if item.due_date else "—"}
        rows.append({"item": item, "cells": [{"value": values[key], "status_class": status_styles.get(item.status, "") if key == "status" else ""} for key in order]})
    return render(request, "actions/tracking_table.html", {"selected_project": project, "table": table, "tracking_rows": rows, "columns": columns, "table_form": TrackingTableForm(instance=table), "active_module": "tracking"})


def tracking_item_create(request, project_id, table_id):
    project = get_object_or_404(Project, pk=project_id)
    table = get_object_or_404(TrackingTable, pk=table_id, project=project)
    form = TrackingItemForm(request.POST or None, table=table)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.table = table
        item.save()
        if request.headers.get("HX-Request") == "true":
            return HttpResponse("", headers={"HX-Trigger": "trackingItemSaved"})
        return redirect("tracking_table", project_id=project.pk, table_id=table.pk)
    return render(request, "actions/partials/tracking_item_form.html", {"selected_project": project, "table": table, "form": form, "form_action": reverse("tracking_item_create", args=[project.pk, table.pk]), "is_edit": False})


def tracking_item_edit(request, project_id, table_id, item_id):
    project = get_object_or_404(Project, pk=project_id)
    table = get_object_or_404(TrackingTable, pk=table_id, project=project)
    item = get_object_or_404(TrackingItem, pk=item_id, table=table)
    form = TrackingItemForm(request.POST or None, instance=item, table=table)
    if request.method == "POST" and form.is_valid():
        form.save()
        if request.headers.get("HX-Request") == "true":
            return HttpResponse("", headers={"HX-Trigger": "trackingItemSaved"})
        return redirect("tracking_table", project_id=project.pk, table_id=table.pk)
    return render(request, "actions/partials/tracking_item_form.html", {"selected_project": project, "table": table, "item": item, "form": form, "form_action": reverse("tracking_item_edit", args=[project.pk, table.pk, item.pk]), "is_edit": True})


@require_POST
def update_tracking_table_columns(request, project_id, table_id):
    table = get_object_or_404(TrackingTable, pk=table_id, project_id=project_id)
    form = TrackingTableForm(request.POST, instance=table)
    if form.is_valid():
        form.save()
        messages.success(request, "Les colonnes du tableau ont été mises à jour.")
    else:
        messages.error(request, "Impossible d’enregistrer la configuration des colonnes.")
    return redirect("tracking_table", project_id=project_id, table_id=table_id)


@require_POST
def reorder_tracking_columns(request, project_id, table_id):
    table = get_object_or_404(TrackingTable, pk=table_id, project_id=project_id)
    visible = ["subject"]
    visible += (["created_at"] if table.show_created_at else []) + (["updated_at"] if table.show_updated_at else [])
    visible += (["responsible"] if table.show_responsible else []) + (["theme"] if table.show_theme else [])
    visible += (["status"] if table.show_status else []) + (["detail"] if table.show_detail else []) + (["due_date"] if table.show_due_date else [])
    order = [key for key in (table.column_order or []) if key in visible]
    order += [key for key in visible if key not in order]
    submitted_order = request.POST.getlist("column_order")
    if len(submitted_order) != len(order) or len(set(submitted_order)) != len(submitted_order) or set(submitted_order) != set(order):
        return JsonResponse({"saved": False, "error": "La liste des colonnes a changé. Rechargez la page."}, status=400)
    table.column_order = submitted_order
    table.save(update_fields=["column_order"])
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"saved": True})
    return redirect("tracking_table", project_id=project_id, table_id=table_id)


def tracking_item_comments(request, project_id, table_id, item_id):
    project = get_object_or_404(Project, pk=project_id)
    table = get_object_or_404(TrackingTable, pk=table_id, project=project)
    item = get_object_or_404(TrackingItem.objects.annotate(comment_count=Count("comments")), pk=item_id, table=table)
    return render(request, "actions/partials/tracking_item_comments_response.html", {"selected_project": project, "table": table, "item": item, "comments": item.comments.all(), "form": TrackingItemCommentForm()})


@require_POST
def add_tracking_item_comment(request, project_id, table_id, item_id):
    project = get_object_or_404(Project, pk=project_id)
    table = get_object_or_404(TrackingTable, pk=table_id, project=project)
    item = get_object_or_404(TrackingItem.objects.annotate(comment_count=Count("comments")), pk=item_id, table=table)
    form = TrackingItemCommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.item = item
        comment.save()
        item.save(update_fields=["updated_at"])
        item.comment_count += 1
        form = TrackingItemCommentForm()
    return render(request, "actions/partials/tracking_item_comments_response.html", {"selected_project": project, "table": table, "item": item, "comments": item.comments.all(), "form": form})


def project_home(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    entries = selected_project.entries.all()
    today = timezone.localdate()
    expanded = request.GET.get("range") == "30"
    period_end = today + timedelta(days=30 if expanded else 7)
    due_actions = selected_project.entries.filter(
        kind=Entry.Kind.ACTION,
        due_date__lte=period_end,
    ).exclude(status=Entry.Status.DONE).order_by("due_date", "reference")
    upcoming_meetings = selected_project.meetings.filter(meeting_date__gte=today).order_by("meeting_date", "meeting_time", "name", "id")
    home_week_days, home_week_end = home_meeting_week(upcoming_meetings, today)
    context = {
        "selected_project": selected_project,
        "entry_count": entries.count(),
        "open_count": entries.filter(kind=Entry.Kind.ACTION).exclude(status=Entry.Status.DONE).count(),
        "risk_count": selected_project.risks.count(),
        "flash_report_count": selected_project.flash_reports.count(),
        "presentation_count": selected_project.presentations.count(),
        "meeting_count": selected_project.meetings.count(),
        "home_week_days": home_week_days,
        "upcoming_meetings": upcoming_meetings.filter(meeting_date__gt=home_week_end),
        "useful_link_count": selected_project.useful_links.count(),
        "useful_links": selected_project.useful_links.all(),
        "project_todo_tasks": selected_project.todo_tasks.filter(planned_date__lte=period_end).exclude(status=TodoTask.Status.DONE).order_by("planned_date", "id"),
        "project_todo_count": selected_project.todo_tasks.exclude(status=TodoTask.Status.DONE).count(),
        "project_todo_form": TodoTaskForm(initial={"project": selected_project, "planned_date": today}),
        "due_actions": due_actions,
        "today": today,
        "period_end": period_end,
        "range_expanded": expanded,
        "title": selected_project.name,
    }
    return render(request, "actions/project_home.html", context)


def build_planning_gantt(phases, milestones, return_figure=False, include_plotlyjs="cdn", color_mode="progress", date_mode="current"):
    def shift_date(value, days):
        ordinal = min(date.max.toordinal(), max(date.min.toordinal(), value.toordinal() + days))
        return date.fromordinal(ordinal)

    chart_items = []
    include_target = date_mode in ("current", "target")
    include_estimated = date_mode in ("current", "estimated")
    for phase in phases:
        if include_target:
            chart_items.append({"key": f"phase-{phase.pk}", "label": escape(phase.name), "kind": "phase", "start": phase.start_date, "finish": phase.end_date, "end": shift_date(phase.end_date, 1), "status": phase.get_status_display(), "status_code": phase.status, "color": phase.color})
        if include_estimated and phase.estimated_start_date and phase.estimated_end_date:
            chart_items.append({"key": f"estimate-{phase.pk}", "label": escape(phase.name), "kind": "estimate", "start": phase.estimated_start_date, "finish": phase.estimated_end_date, "end": shift_date(phase.estimated_end_date, 1), "status": phase.get_status_display(), "status_code": phase.status, "color": phase.color})
    for milestone in milestones:
        if include_target:
            chart_items.append({"key": f"milestone-{milestone.pk}", "label": escape(milestone.name), "kind": "milestone", "start": milestone.due_date, "end": shift_date(milestone.due_date, 1), "status": milestone.get_status_display(), "status_code": milestone.status, "color": milestone.color})
        if include_estimated and milestone.estimated_due_date and (date_mode == "estimated" or milestone.estimated_due_date != milestone.due_date):
            chart_items.append({"key": f"estimate-milestone-{milestone.pk}", "label": escape(milestone.name), "kind": "milestone_estimate", "start": milestone.estimated_due_date, "end": shift_date(milestone.estimated_due_date, 1), "status": milestone.get_status_display(), "status_code": milestone.status, "color": milestone.color})
    chart_items.sort(key=lambda item: (item["start"], item["kind"], item["label"].casefold()))
    if not chart_items:
        return go.Figure() if return_figure else ""

    phase_colors = {"starting": "#94a3b8", "doing": "#6366f1", "done": "#10b981"}
    milestone_colors = {"upcoming": "#f59e0b", "validated": "#059669"}
    phase_kinds = ("phase", "estimate")
    phase_data = [{"row": item["key"].replace("estimate-", "phase-") if date_mode == "current" and item["kind"] == "estimate" else item["key"], "label": item["label"], "bar_label": "" if date_mode == "current" and item["kind"] == "estimate" else item["label"], "start": item["start"], "end": item["end"], "status": ("Estimé" if item["kind"] == "estimate" else item["status"]) if color_mode == "progress" else item["color"], "kind": item["kind"]} for item in chart_items if item["kind"] in phase_kinds]
    if phase_data:
        figure = px.timeline(
            pd.DataFrame(phase_data), x_start="start", x_end="end", y="row", color="status",
            hover_name="label", text="bar_label", color_discrete_map=({
                "A débuter": phase_colors["starting"],
                "En cours": phase_colors["doing"],
                "Terminée": phase_colors["done"],
                "Estimé": "#f97316",
            } if color_mode == "progress" else {entry["status"]: entry["status"] for entry in phase_data}),
        )
        figure.update_traces(marker_line_width=0, marker_cornerradius=5, textposition="inside", insidetextanchor="middle", textfont={"size": 11, "color": "white"})
        for trace in figure.data:
            if trace.marker.color == phase_colors["starting"]:
                trace.textfont = {"size": 11, "color": "#0f172a"}
        for trace in figure.data:
            if phase_data and all(entry["kind"] == "estimate" for entry in phase_data if entry["status"] == trace.name):
                trace.opacity = 0.62
    else:
        figure = go.Figure()

    for status_code, status_label in ProjectMilestone.Status.choices:
        milestone_data = [item for item in chart_items if item["kind"] == "milestone" and item["status_code"] == status_code]
        if not milestone_data and not any(item["kind"] == "milestone_estimate" and item["status_code"] == status_code for item in chart_items):
            continue
        figure.add_trace(go.Scatter(
            x=[item["start"] for item in milestone_data],
            y=[item["key"] for item in milestone_data],
            customdata=[item["label"] for item in milestone_data],
            mode="markers",
            cliponaxis=False,
            marker={"symbol": "diamond", "size": 12, "color": [item["color"] if color_mode == "custom" else milestone_colors[status_code] for item in milestone_data]},
            name=f"Jalon · {status_label}",
            hovertemplate="<b>%{customdata}</b><br>" + status_label + "<br>%{x|%d/%m/%Y}<extra></extra>",
        ))
        for item in milestone_data:
            figure.add_annotation(
                x=item["start"], y=item["key"],
                text=f"<b>{item['label']}</b><br>{item['start'].strftime('%d/%m/%Y')}",
                showarrow=False, xanchor="right", yanchor="middle", xshift=-8,
                font={"size": 10, "color": "#475569"},
            )
        estimated_milestones = [item for item in chart_items if item["kind"] == "milestone_estimate" and item["status_code"] == status_code]
        if estimated_milestones:
            figure.add_trace(go.Scatter(
                x=[item["start"] for item in estimated_milestones],
                y=[item["key"].replace("estimate-milestone-", "milestone-") if date_mode == "current" else item["key"] for item in estimated_milestones],
                customdata=[item["label"] for item in estimated_milestones],
                mode="markers",
                cliponaxis=False,
                marker={"symbol": "diamond-open", "size": 13, "color": [item["color"] if color_mode == "custom" else "#f97316" for item in estimated_milestones], "line": {"width": 2}},
                name="Jalon estimé",
                hovertemplate="<b>%{customdata}</b><br>Échéance estimée<br>%{x|%d/%m/%Y}<extra></extra>",
            ))
            for item in estimated_milestones:
                figure.add_annotation(
                    x=item["start"], y=item["key"].replace("estimate-milestone-", "milestone-") if date_mode == "current" else item["key"],
                    text=(f"<b>{item['label']}</b> · Est. {item['start'].strftime('%d/%m/%Y')}" if date_mode == "estimated" else f"Est. {item['start'].strftime('%d/%m/%Y')}"), showarrow=False,
                    xanchor="left", yanchor="middle", xshift=18,
                    font={"size": 9, "color": "#c2410c"},
                )

    phase_items = [item for item in chart_items if item["kind"] == ("phase" if include_target else "estimate")]
    if phase_items:
        for item in phase_items:
            figure.add_annotation(
                x=item["start"], y=item["key"], xref="x", yref="y",
                text=item["start"].strftime("%d/%m/%Y"), showarrow=False,
                xanchor="right", yanchor="middle", xshift=-8,
                font={"size": 10, "color": "#334155"},
            )
            estimate = next((candidate for candidate in chart_items if candidate["key"] == f"estimate-{item['key'].removeprefix('phase-')}"), None) if item["kind"] == "phase" else None
            if estimate:
                if estimate["start"] != item["start"]:
                    figure.add_annotation(x=estimate["start"], y=item["key"], text=f"Est. {estimate['start'].strftime('%d/%m/%Y')}", showarrow=False, xanchor="right", yanchor="middle", font={"size": 9, "color": "#c2410c"})
                if estimate["finish"] != item["finish"]:
                    figure.add_annotation(x=estimate["end"], y=item["key"], text=f"Est. {estimate['finish'].strftime('%d/%m/%Y')}", showarrow=False, xanchor="left", yanchor="middle", font={"size": 9, "color": "#c2410c"})
            figure.add_annotation(
                x=item["end"], y=item["key"], xref="x", yref="y",
                text=item["finish"].strftime("%d/%m/%Y"), showarrow=False,
                xanchor="left", yanchor="middle", xshift=8,
                font={"size": 10, "color": "#334155"},
            )
    start_date = min(item["start"] for item in chart_items)
    end_date = max(item["end"] for item in chart_items)
    if end_date == start_date:
        if end_date < date.max:
            end_date = shift_date(end_date, 1)
        elif start_date > date.min:
            start_date = shift_date(start_date, -1)
    axis_padding = timedelta(days=max(7, int((end_date - start_date).days * 0.15)))
    axis_start_date = shift_date(start_date, -axis_padding.days)
    axis_end_date = shift_date(end_date, axis_padding.days)
    if axis_start_date == axis_end_date:
        axis_start_date = shift_date(axis_start_date, -1)
        axis_end_date = shift_date(axis_end_date, 1)
    keys = []
    for item in chart_items:
        if item["kind"] in ("phase", "estimate"):
            row_key = item["key"].replace("estimate-", "phase-") if date_mode == "current" else item["key"]
        elif item["kind"] == "milestone_estimate":
            row_key = item["key"].replace("estimate-milestone-", "milestone-") if date_mode == "current" else item["key"]
        else:
            row_key = item["key"]
        if row_key not in keys:
            keys.append(row_key)
    figure.update_layout(
        height=max(250, len(keys) * 44 + 90),
        autosize=True,
        margin={"l": 12, "r": 16, "t": 25, "b": 52},
        paper_bgcolor="white",
        plot_bgcolor="white",
        font={"family": "Inter, ui-sans-serif, system-ui", "size": 12, "color": "#475569"},
        legend={"orientation": "h", "y": -0.18, "x": 0},
        showlegend=color_mode != "custom",
        bargap=0.20,
    )
    figure.update_xaxes(
        type="date",
        range=[axis_start_date.isoformat(), axis_end_date.isoformat()],
        tickformat="%d/%m/%Y" if (axis_end_date - axis_start_date).days <= 90 else "%b %Y",
        showgrid=True,
        gridcolor="#e2e8f0",
        zeroline=False,
        title=None,
    )
    figure.update_yaxes(
        type="category",
        categoryorder="array",
        categoryarray=keys,
        showticklabels=False,
        ticks="",
        autorange="reversed",
        showgrid=True,
        gridcolor="#f1f5f9",
        title=None,
    )
    today = timezone.localdate()
    if date_mode == "current" and start_date <= today <= end_date:
        today_iso = today.isoformat()
        figure.add_shape(
            type="line", x0=today_iso, x1=today_iso, y0=0, y1=1,
            xref="x", yref="paper", layer="above",
            line={"color": "#e11d48", "width": 2, "dash": "dash"},
        )
        figure.add_annotation(
            x=today_iso, y=1, xref="x", yref="paper", yshift=12,
            text="Aujourd’hui", showarrow=False,
            font={"size": 10, "color": "#be123c"},
            bgcolor="rgba(255,255,255,0.9)",
        )
    if return_figure:
        return figure
    return to_html(figure, full_html=False, include_plotlyjs=include_plotlyjs, config={"responsive": True, "displayModeBar": False})


def project_planning(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    lots = list(project.lots.all())

    requested_lot_id = request.POST.get("lot_id") or request.GET.get("lot")
    selected_lot = get_object_or_404(ProjectLot, pk=requested_lot_id, project=project) if requested_lot_id else (lots[0] if lots else None)
    requested_plan_id = request.POST.get("planning_id") or request.GET.get("plan")
    selected_plan = get_object_or_404(ProjectPlan, pk=requested_plan_id, lot=selected_lot) if requested_plan_id and selected_lot else (selected_lot.plannings.first() if selected_lot else None)

    def build_planning_tabs(error_kind=None, error_instance=None, error_form=None):
        tabs = []
        for lot in lots:
            plans = list(lot.plannings.all())
            current_plan = selected_plan if selected_lot and lot.pk == selected_lot.pk else (plans[0] if plans else None)
            lot_phases = list(current_plan.phases.all()) if current_plan else []
            lot_milestones = list(current_plan.milestones.all()) if current_plan else []
            tabs.append({
                "lot": lot,
                "plans": plans,
                "selected_plan": current_plan,
                "phase_rows": [{"item": phase, "form": error_form if error_kind == "phase" and error_instance and phase.pk == error_instance.pk else ProjectPhaseForm(instance=phase)} for phase in lot_phases],
                "milestone_rows": [{"item": milestone, "form": error_form if error_kind == "milestone" and error_instance and milestone.pk == error_instance.pk else ProjectMilestoneForm(instance=milestone)} for milestone in lot_milestones],
                "gantt_html": build_planning_gantt(lot_phases, lot_milestones, color_mode=request.GET.get("color_mode", "progress"), date_mode=request.GET.get("gantt_dates", "current")),
            })
        return tabs

    planning_create_form = ProjectPlanForm()

    if request.method == "POST":
        kind = request.POST.get("kind")
        action = request.POST.get("action", "save")
        if kind == "rename_plan":
            plan = get_object_or_404(ProjectPlan, pk=request.POST.get("planning_id"), lot=selected_lot)
            rename_form = ProjectPlanForm(request.POST, instance=plan)
            if rename_form.is_valid():
                rename_form.save()
                messages.success(request, "Nom du planning modifié.")
            else:
                messages.error(request, "Saisissez un nom de planning valide.")
            return redirect(f"{reverse('project_planning', args=[project.pk])}?lot={selected_lot.pk}&plan={plan.pk}")
        if kind == "planning":
            planning_create_form = ProjectPlanForm(request.POST)
            if selected_lot and planning_create_form.is_valid():
                plan = planning_create_form.save(commit=False)
                plan.lot = selected_lot
                plan.save()
                messages.success(request, "Planning créé.")
                return redirect(f"{reverse('project_planning', args=[project.pk])}?lot={selected_lot.pk}&plan={plan.pk}")
            messages.error(request, "Saisissez un nom de planning valide.")
            context = {"selected_project": project, "active_module": "planning", "lots": lots, "selected_lot": selected_lot, "selected_plan": selected_plan, "planning_tabs": build_planning_tabs(), "planning_create_form": planning_create_form, "phase_create_form": ProjectPhaseForm(), "milestone_create_form": ProjectMilestoneForm()}
            return render(request, "actions/project_planning.html", context)

        model = ProjectPhase if kind == "phase" else ProjectMilestone if kind == "milestone" else None
        if model is None:
            messages.error(request, "Type d’élément inconnu.")
            return redirect(f"{reverse('project_planning', args=[project.pk])}?lot={selected_lot.pk}" if selected_lot else reverse("project_planning", args=[project.pk]))
        if selected_plan is None:
            messages.error(request, "Créez un planning avant d’ajouter des phases ou des jalons.")
            return redirect("project_planning", project_id=project.pk)
        if action == "delete":
            get_object_or_404(model, pk=request.POST.get("item_id"), project=project, lot=selected_lot, planning=selected_plan).delete()
            messages.success(request, "Élément du planning supprimé.")
            return redirect(f"{reverse('project_planning', args=[project.pk])}?lot={selected_lot.pk}&plan={selected_plan.pk}")
        instance = None
        if request.POST.get("item_id"):
            instance = get_object_or_404(model, pk=request.POST["item_id"], project=project, lot=selected_lot, planning=selected_plan)
        form_class = ProjectPhaseForm if kind == "phase" else ProjectMilestoneForm
        form = form_class(request.POST, instance=instance)
        if form.is_valid():
            item = form.save(commit=False)
            item.project = project
            item.lot = selected_lot
            item.planning = selected_plan
            item.save()
            if request.headers.get("x-requested-with") == "XMLHttpRequest":
                if instance is None:
                    return JsonResponse({"ok": True, "created": True})
                plan_phases = list(selected_plan.phases.all())
                plan_milestones = list(selected_plan.milestones.all())
                figure = build_planning_gantt(plan_phases, plan_milestones, return_figure=True, color_mode=request.POST.get("color_mode", "progress"), date_mode=request.POST.get("gantt_dates", "current"))
                return JsonResponse({"ok": True, "created": False, "figure": json.loads(figure.to_json())})
            messages.success(request, "Élément du planning enregistré.")
            return redirect(f"{reverse('project_planning', args=[project.pk])}?lot={selected_lot.pk}&plan={selected_plan.pk}")
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"ok": False, "errors": form.errors}, status=400)
        messages.error(request, "Vérifiez les champs du formulaire.")
        if instance:
            context = {"selected_project": project, "active_module": "planning", "lots": lots, "selected_lot": selected_lot, "selected_plan": selected_plan, "planning_tabs": build_planning_tabs(kind, instance, form), "planning_create_form": planning_create_form, "phase_create_form": ProjectPhaseForm(), "milestone_create_form": ProjectMilestoneForm()}
            return render(request, "actions/project_planning.html", context)
        elif kind == "phase":
            context = {"selected_project": project, "active_module": "planning", "lots": lots, "selected_lot": selected_lot, "selected_plan": selected_plan, "planning_tabs": build_planning_tabs(), "planning_create_form": planning_create_form, "phase_create_form": form, "milestone_create_form": ProjectMilestoneForm()}
            return render(request, "actions/project_planning.html", context)
        else:
            context = {"selected_project": project, "active_module": "planning", "lots": lots, "selected_lot": selected_lot, "selected_plan": selected_plan, "planning_tabs": build_planning_tabs(), "planning_create_form": planning_create_form, "phase_create_form": ProjectPhaseForm(), "milestone_create_form": form}
            return render(request, "actions/project_planning.html", context)
    context = {
        "selected_project": project, "active_module": "planning", "lots": lots, "selected_lot": selected_lot, "selected_plan": selected_plan, "planning_tabs": build_planning_tabs(), "planning_create_form": planning_create_form, "phase_create_form": ProjectPhaseForm(), "milestone_create_form": ProjectMilestoneForm(),
    }
    return render(request, "actions/project_planning.html", context)


def project_deliverables(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    action = request.POST.get("action") if request.method == "POST" else ""
    kind = request.POST.get("kind") if request.method == "POST" else ""
    lot = get_object_or_404(ProjectLot, pk=request.POST.get("lot_id") or request.GET.get("lot"), project=project) if request.POST.get("lot_id") or request.GET.get("lot") else None
    item = None
    if request.GET.get("deliverable"):
        item = get_object_or_404(Deliverable, pk=request.GET["deliverable"], lot__project=project)
        lot = item.lot
    if request.method == "POST":
        if action == "deliver":
            item = get_object_or_404(Deliverable, pk=request.POST.get("item_id"), lot__project=project)
            delivery_form = DeliverableDeliveryForm(request.POST)
            if delivery_form.is_valid():
                item.delivery_actual_date = delivery_form.cleaned_data["delivery_actual_date"]
                item.status = Deliverable.Status.DELIVERED
                item.save(update_fields=["delivery_actual_date", "status"])
                messages.success(request, "Livrable marqué comme livré.")
                return redirect("project_deliverables", project_id=project.pk)
            messages.error(request, "Saisissez une date de livraison valide.")
            return redirect("project_deliverables", project_id=project.pk)
        if action == "delete":
            if kind == "deliverable":
                get_object_or_404(Deliverable, pk=request.POST.get("item_id"), lot__project=project).delete()
            messages.success(request, "Élément supprimé.")
            return redirect("project_deliverables", project_id=project.pk)
        editing_item = get_object_or_404(Deliverable, pk=request.POST["item_id"], lot__project=project) if request.POST.get("item_id") else None
        item = editing_item
        lot = get_object_or_404(ProjectLot, pk=request.POST.get("lot_id"), project=project)
        form = (DeliverableForm if editing_item else DeliverableCreateForm)(request.POST, instance=editing_item)
        if form.is_valid():
            saved_item = form.save(commit=False)
            saved_item.lot = lot
            saved_item.save()
            messages.success(request, "Livrable enregistré.")
            return redirect("project_deliverables", project_id=project.pk)
    else:
        form = DeliverableForm(instance=item) if item else None
    form_errors = bool(request.method == "POST" and kind == "deliverable" and not item)
    lots = list(project.lots.prefetch_related("deliverables", "phases", "milestones"))
    lot_tabs = []
    for deliverable_lot in lots:
        lot_deliverables = list(deliverable_lot.deliverables.all())
        lot_tabs.append({
            "lot": deliverable_lot,
            "in_progress": [d for d in lot_deliverables if d.status not in [Deliverable.Status.VALIDATION, Deliverable.Status.DELIVERED]],
            "validation": [d for d in lot_deliverables if d.status == Deliverable.Status.VALIDATION],
            "delivered": [d for d in lot_deliverables if d.status == Deliverable.Status.DELIVERED],
        })
    active_lot_id = lot.pk if lot else None
    if not active_lot_id and lots:
        active_lot_id = lots[0].pk
    context = {"selected_project": project, "active_module": "deliverables", "lots": lots, "lot_tabs": lot_tabs, "active_lot_id": active_lot_id, "deliverable_form": form if request.method == "POST" and kind == "deliverable" else DeliverableForm(instance=item), "new_deliverable_form": form if form_errors else DeliverableCreateForm(), "editing_deliverable": item, "editing_deliverable_lot": lot, "deliverable_form_errors": form_errors, "delivery_form": delivery_form if request.method == "POST" and action == "deliver" else DeliverableDeliveryForm()}
    return render(request, "actions/project_deliverables.html", context)


def project_lots(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    return_to = request.POST.get("return_to", request.GET.get("return", "planning"))
    if return_to not in {"planning", "deliverables"}:
        return_to = "planning"
    return_url = reverse("project_deliverables" if return_to == "deliverables" else "project_planning", args=[project.pk])
    editing_lot = None
    if request.method == "POST":
        action = request.POST.get("action", "save")
        if action == "delete":
            lot = get_object_or_404(ProjectLot, pk=request.POST.get("lot_id"), project=project)
            lot.delete()
            messages.success(request, "Lot et éléments associés supprimés.")
            return redirect(f"{return_url}?lots_updated=1")
        editing_lot = get_object_or_404(ProjectLot, pk=request.POST.get("item_id"), project=project) if request.POST.get("item_id") else None
        form = ProjectLotForm(request.POST, instance=editing_lot)
        if form.is_valid():
            is_new_lot = editing_lot is None
            lot = form.save(commit=False)
            lot.project = project
            lot.save()
            if is_new_lot:
                ProjectPlan.objects.get_or_create(lot=lot, name="Planning")
            messages.success(request, "Lot enregistré.")
            return redirect(f"{return_url}?lot={lot.pk}")
    else:
        editing_lot = get_object_or_404(ProjectLot, pk=request.GET.get("edit_lot"), project=project) if request.GET.get("edit_lot") else None
        form = ProjectLotForm(instance=editing_lot)
    context = {
        "selected_project": project,
        "active_module": "planning" if return_to == "planning" else "deliverables",
        "return_to": return_to,
        "return_url": return_url,
        "lots": project.lots.all(),
        "editing_lot": editing_lot,
        "lot_form": form,
    }
    return render(request, "actions/project_lots.html", context)


def jira_export(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    result_groups = []
    selected_filter_id = ""
    selected_filter_name = ""
    selected_snapshot = None
    is_snapshot = False
    coefficients = {}
    conversion_data = []
    missing_participants = []
    total_original_estimate_days = 0
    total_remaining_days = 0
    total_landing_days = 0
    total_delta_days = 0
    posted_sold_values = None
    action = request.POST.get("action") if request.method == "POST" else ""
    if request.method == "POST":
        if action == "create":
            name = request.POST.get("name", "").strip()
            filter_id = request.POST.get("filter_id", "").strip()
            if not name or not filter_id:
                messages.error(request, "Le nom et l’ID du filtre sont obligatoires.")
            else:
                JiraFilter.objects.update_or_create(project=project, filter_id=filter_id, defaults={"name": name})
                messages.success(request, "Filtre Jira enregistré.")
            return redirect(f"{reverse('jira_export', args=[project.pk])}?manage=1")
        if action == "delete":
            JiraFilter.objects.filter(project=project, pk=request.POST.get("filter_pk", "")).delete()
            messages.success(request, "Filtre supprimé.")
            return redirect(f"{reverse('jira_export', args=[project.pk])}?manage=1")
        if action in {"rename_snapshot", "delete_snapshot"}:
            snapshot = get_object_or_404(JiraExportSnapshot, pk=request.POST.get("snapshot_pk", ""), project=project)
            return_snapshot_id = request.POST.get("return_snapshot_id", "").strip()
            if action == "rename_snapshot":
                new_name = request.POST.get("snapshot_name", "").strip()
                if not new_name:
                    messages.error(request, "Le nom du snapshot est obligatoire.")
                else:
                    snapshot.name = new_name
                    snapshot.save(update_fields=["name"])
                    messages.success(request, "Nom du snapshot modifié.")
            else:
                deleted_snapshot_id = snapshot.pk
                snapshot.delete()
                messages.success(request, "Snapshot supprimé.")
                if return_snapshot_id == str(deleted_snapshot_id):
                    return_snapshot_id = ""
            if return_snapshot_id == "manage":
                return redirect(f"{reverse('jira_export', args=[project.pk])}?manage_snapshots=1")
            if return_snapshot_id and JiraExportSnapshot.objects.filter(pk=return_snapshot_id, project=project).exists():
                return redirect(f"{reverse('jira_export', args=[project.pk])}?snapshot_id={return_snapshot_id}")
            return redirect("jira_export", project_id=project.pk)
        if action == "save_snapshot":
            name = request.POST.get("snapshot_name", "").strip()
            pending = request.session.get("jira_export_pending")
            if not name:
                messages.error(request, "Le nom du snapshot est obligatoire.")
            elif not pending or pending.get("project_id") != project.pk:
                messages.error(request, "Aucun résultat d’export à enregistrer. Lancez d’abord un export.")
            else:
                snapshot = JiraExportSnapshot.objects.create(
                    project=project,
                    name=name,
                    filter_id=pending["filter_id"],
                    filter_name=pending["filter_name"],
                    data=pending["data"],
                )
                request.session.pop("jira_export_pending", None)
                messages.success(request, "Snapshot enregistré.")
                return redirect(f"{reverse('jira_export', args=[project.pk])}?snapshot_id={snapshot.pk}")
            if pending and pending.get("project_id") == project.pk:
                result_groups = pending["data"]["result_groups"]
                selected_filter_id = str(pending.get("filter_pk", ""))
                selected_filter_name = pending.get("filter_name", "")
        if action == "save_snapshot_sold":
            selected_snapshot = get_object_or_404(JiraExportSnapshot, pk=request.POST.get("snapshot_id", ""), project=project)
            snapshot_labels = sorted({
                label
                for group in selected_snapshot.data.get("result_groups", [])
                for label in (group.get("labels") or ["Sans label"])
            }, key=str.casefold)
            posted_sold_values = {}
            errors = []
            for index, expected_label in enumerate(snapshot_labels):
                label = request.POST.get(f"label_key_{index}", "")
                raw_value = request.POST.get(f"sold_{index}", "").strip()
                if label != expected_label:
                    errors.append("La liste des labels a changé. Rechargez le snapshot puis réessayez.")
                    break
                if not raw_value:
                    continue
                try:
                    sold_value = Decimal(raw_value.replace(",", "."))
                    if not sold_value.is_finite() or sold_value < 0:
                        raise InvalidOperation
                except (InvalidOperation, ValueError):
                    errors.append(f"La valeur Vendu pour « {expected_label} » doit être un nombre positif ou nul.")
                    continue
                posted_sold_values[expected_label] = str(sold_value)
            if errors:
                for error in errors:
                    messages.error(request, error)
            else:
                snapshot_data = dict(selected_snapshot.data)
                snapshot_data["label_sold_days"] = posted_sold_values
                selected_snapshot.data = snapshot_data
                selected_snapshot.save(update_fields=["data"])
                messages.success(request, "Les valeurs Vendu du snapshot ont été enregistrées.")
                return redirect(f"{reverse('jira_export', args=[project.pk])}?snapshot_id={selected_snapshot.pk}")
        if action == "export":
            request.session.pop("jira_export_pending", None)
            selected_filter_id = request.POST.get("filter_pk", "")
            saved_filter = get_object_or_404(JiraFilter, project=project, pk=selected_filter_id)
            selected_filter_name = saved_filter.name
            try:
                result_groups = fetch_filter_worklogs(saved_filter.filter_id)
            except JiraExportError as exc:
                messages.error(request, str(exc))
    snapshot_id = request.GET.get("snapshot_id") if request.method == "GET" else request.POST.get("snapshot_id")
    if (request.method == "GET" and snapshot_id) or (action == "save_snapshot_sold" and selected_snapshot):
        selected_snapshot = selected_snapshot or get_object_or_404(JiraExportSnapshot, pk=snapshot_id, project=project)
        is_snapshot = True
        snapshot_data = selected_snapshot.data
        result_groups = snapshot_data["result_groups"]
        conversion_data = snapshot_data["conversion_data"]
        coefficients = snapshot_data["coefficients"]
        total_original_estimate_days = snapshot_data["total_original_estimate_days"]
        total_landing_days = snapshot_data["total_landing_days"]
        total_delta_days = snapshot_data["total_delta_days"]
        total_remaining_days = snapshot_data.get(
            "total_remaining_days",
            sum(group.get("remaining_estimate_days", 0) for group in result_groups),
        )
        selected_filter_id = str(snapshot_data.get("filter_pk", ""))
        selected_filter_name = selected_snapshot.filter_name
    elif result_groups:
        coefficient_records = JiraParticipantCoefficient.objects.all()
        coefficients = {record.participant_name: float(record.hours_per_day) for record in coefficient_records}
        missing_participants_set = set()
        for index, group in enumerate(result_groups):
            conversion_worklogs = []
            real_days = 0
            for worklog in group["worklogs"]:
                author = worklog["author"]
                hours = worklog["seconds"] / 3600
                coefficient = coefficients.get(author, 8)
                worklog["hours"] = hours
                worklog["days"] = hours / coefficient
                real_days += hours / coefficient
                conversion_worklogs.append({"author": author, "hours": hours})
                if author and author not in coefficients:
                    missing_participants_set.add(author)
            group["actual_days"] = real_days
            group["original_estimate_days"] = group["original_estimate_hours"] / 8
            group["remaining_estimate_days"] = group["remaining_estimate_hours"] / 8
            group["landing_days"] = group["actual_days"] + group["remaining_estimate_days"]
            group["delta_days"] = group["landing_days"] - group["original_estimate_days"]
            conversion_data.append({
                "index": index,
                "worklogs": conversion_worklogs,
                "original_estimate_hours": group["original_estimate_hours"],
                "remaining_estimate_hours": group["remaining_estimate_hours"],
            })
        missing_participants = sorted(missing_participants_set)
        total_original_estimate_days = sum(group["original_estimate_days"] for group in result_groups)
        total_remaining_days = sum(group["remaining_estimate_days"] for group in result_groups)
        total_landing_days = sum(group["landing_days"] for group in result_groups)
        total_delta_days = total_landing_days - total_original_estimate_days
        if action == "export":
            pending_data = {
                "result_groups": result_groups,
                "conversion_data": conversion_data,
                "coefficients": coefficients,
                "total_original_estimate_days": total_original_estimate_days,
                "total_remaining_days": total_remaining_days,
                "total_landing_days": total_landing_days,
                "total_delta_days": total_delta_days,
                "filter_id": saved_filter.filter_id,
                "filter_pk": saved_filter.pk,
            }
            request.session["jira_export_pending"] = {
                "project_id": project.pk,
                "filter_id": saved_filter.filter_id,
                "filter_name": selected_filter_name,
                "filter_pk": saved_filter.pk,
                "data": pending_data,
            }
    for group in result_groups:
        weeks = {}
        for worklog in group.get("worklogs", []):
            author = worklog.get("author") or "Auteur inconnu"
            started = worklog.get("started") or "Date inconnue"
            try:
                work_date = datetime.strptime(started, "%Y-%m-%d").date()
                week_start = work_date - timedelta(days=work_date.weekday())
                iso_week = work_date.isocalendar()
                week_key = week_start.isoformat()
                week_label = f"Semaine {iso_week.week} ({iso_week.year}) · {week_start:%d/%m/%Y} – {week_start + timedelta(days=6):%d/%m/%Y}"
            except ValueError:
                week_key = ""
                week_label = "Semaine inconnue"
            week = weeks.setdefault(week_key, {"label": week_label, "authors": {}})
            dates = week["authors"].setdefault(author, {})
            dates.setdefault(started, []).append(worklog)
        group["week_groups"] = [
            {
                "label": week["label"],
                "author_groups": [
                    {
                        "author": author,
                        "date_groups": [
                            {
                                "date": datetime.strptime(started, "%Y-%m-%d").strftime("%d/%m/%Y") if started != "Date inconnue" else started,
                                "hours": sum(worklog.get("hours", worklog.get("seconds", 0) / 3600) for worklog in entries),
                                "days": sum(worklog.get("days", 0) for worklog in entries),
                            }
                            for started, entries in sorted(dates.items(), reverse=True)
                        ],
                    }
                    for author, dates in sorted(week["authors"].items(), key=lambda item: item[0].casefold())
                ],
            }
            for _, week in sorted(weeks.items(), key=lambda item: (item[0] != "", item[0]), reverse=True)
        ]
    label_totals = {}
    for group in result_groups:
        labels = group.get("labels") or []
        for label in labels or ["Sans label"]:
            total = label_totals.setdefault(label, {"label": label, "actual_days": 0, "original_estimate_days": 0, "remaining_estimate_days": 0, "landing_days": 0, "delta_days": 0})
            for key in ("actual_days", "original_estimate_days", "remaining_estimate_days", "landing_days", "delta_days"):
                total[key] += group.get(key, 0)
    stored_sold_values = (selected_snapshot.data.get("label_sold_days", {}) if selected_snapshot else {})
    if posted_sold_values is not None:
        stored_sold_values = posted_sold_values
    for label, row in label_totals.items():
        row["sold_days"] = stored_sold_values.get(label, "")
        try:
            row["delta_sold_days"] = row["landing_days"] - float(row["sold_days"]) if row["sold_days"] != "" else None
        except (TypeError, ValueError):
            row["delta_sold_days"] = None
    return render(request, "actions/jira_export.html", {
        "selected_project": project, "active_module": "jira_export",
        "jira_filters": project.jira_filters.all(), "result_groups": result_groups,
        "selected_filter_id": selected_filter_id,
        "total_original_estimate_days": total_original_estimate_days,
        "total_remaining_days": total_remaining_days,
        "total_landing_days": total_landing_days,
        "total_delta_days": total_delta_days,
        "coefficients": coefficients,
        "conversion_data": conversion_data,
        "missing_participants": missing_participants,
        "jira_snapshots": project.jira_snapshots.all(),
        "selected_filter_name": selected_filter_name,
        "selected_snapshot": selected_snapshot,
        "is_snapshot": is_snapshot,
        "manage_filters": request.GET.get("manage") == "1",
        "manage_snapshots": request.GET.get("manage_snapshots") == "1",
        "label_totals": sorted(label_totals.values(), key=lambda row: row["label"].casefold()),
    })


@require_POST
def save_jira_participant_coefficient(request):
    participant_name = request.POST.get("participant_name", "").strip()
    raw_hours = request.POST.get("hours_per_day", "").strip()
    if not participant_name:
        return JsonResponse({"error": "Le nom du participant est obligatoire."}, status=400)
    try:
        hours_per_day = Decimal(raw_hours)
    except (InvalidOperation, ValueError):
        return JsonResponse({"error": "Saisissez un coefficient numérique valide."}, status=400)
    if not hours_per_day.is_finite():
        return JsonResponse({"error": "Saisissez un coefficient numérique valide."}, status=400)
    record = JiraParticipantCoefficient.objects.filter(participant_name=participant_name).first()
    if record is None:
        record = JiraParticipantCoefficient(participant_name=participant_name)
    record.hours_per_day = hours_per_day
    try:
        record.full_clean()
    except ValidationError as exc:
        return JsonResponse({"error": " ".join(exc.messages)}, status=400)
    record.save()
    update_pending_jira_export(request, record.participant_name, float(record.hours_per_day))
    return JsonResponse({
        "participant_name": record.participant_name,
        "hours_per_day": float(record.hours_per_day),
    })


def update_pending_jira_export(request, participant_name, hours_per_day):
    pending = request.session.get("jira_export_pending")
    if not pending:
        return
    data = pending["data"]
    coefficients = data["coefficients"]
    coefficients[participant_name] = hours_per_day
    for group in data["result_groups"]:
        actual_days = 0
        for worklog in group["worklogs"]:
            coefficient = coefficients.get(worklog.get("author", ""), 8)
            worklog["days"] = worklog["hours"] / coefficient
            actual_days += worklog["days"]
        group["actual_days"] = actual_days
        group["landing_days"] = actual_days + group["remaining_estimate_days"]
        group["delta_days"] = group["landing_days"] - group["original_estimate_days"]
    data["total_landing_days"] = sum(group["landing_days"] for group in data["result_groups"])
    data["total_delta_days"] = data["total_landing_days"] - data["total_original_estimate_days"]
    request.session["jira_export_pending"] = pending


def jira_members_index(request):
    if request.method == "POST":
        member_id = request.POST.get("member_id", "").strip()
        member = get_object_or_404(JiraParticipantCoefficient, pk=member_id) if member_id else JiraParticipantCoefficient()
        member.participant_name = request.POST.get("participant_name", "").strip()
        try:
            member.hours_per_day = Decimal(request.POST.get("hours_per_day", "").strip())
            if not member.hours_per_day.is_finite():
                raise InvalidOperation
            member.full_clean()
        except (InvalidOperation, ValueError, ValidationError) as exc:
            detail = " ".join(exc.messages) if isinstance(exc, ValidationError) else "Saisissez un coefficient numérique valide."
            messages.error(request, detail)
            return redirect("jira_members_index")
        messages.success(request, "Membre enregistré.")
        member.save()
        return redirect("jira_members_index")
    return render(request, "actions/jira_members.html", {
        "active_module": "admin_members",
        "jira_members": JiraParticipantCoefficient.objects.all(),
    })


def useful_links_index(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    return render(request, "actions/useful_links.html", {
        "selected_project": project,
        "active_module": "useful_links",
        "useful_links": project.useful_links.all(),
        "is_global_links": False,
        "title": "Liens utiles",
    })


def global_useful_links_index(request):
    links = UsefulLink.objects.filter(project__isnull=True)
    return render(request, "actions/useful_links.html", {
        "active_module": "global_useful_links",
        "useful_links": links,
        "is_global_links": True,
        "title": "Liens utiles transverses",
    })


def todo_index(request):
    status_filter = request.GET.get("status", "open")
    sort_filter = request.GET.get("sort", "date_asc")
    tasks = TodoTask.objects.select_related("project").annotate(comment_count=Count("comments"))
    project_filter = request.GET.get("project", "")
    filtered_project = Project.objects.filter(pk=project_filter).first() if project_filter.isdigit() else None
    if filtered_project:
        tasks = tasks.filter(project=filtered_project)
    valid_statuses = {value for value, _label in TodoTask.Status.choices}
    if status_filter == "open":
        tasks = tasks.exclude(status=TodoTask.Status.DONE)
    elif status_filter in valid_statuses:
        tasks = tasks.filter(status=status_filter)
    else:
        status_filter = "all"
    if sort_filter == "date_desc":
        tasks = tasks.order_by("-planned_date", "-id")
    else:
        sort_filter = "date_asc"
        tasks = tasks.order_by("planned_date", "-id")
    return render(request, "actions/todo_index.html", {
        "active_module": "todo",
        "tasks": tasks,
        "todo_form": TodoTaskForm(initial={"planned_date": timezone.localdate(), "project": filtered_project}),
        "status_filter": status_filter,
        "sort_filter": sort_filter,
        "project_filter": filtered_project,
        "status_choices": TodoTask.Status.choices,
        "today": timezone.localdate(),
        "title": "ToDo transverse",
    })


@require_POST
def todo_create(request):
    form = TodoTaskForm(request.POST)
    if not form.is_valid():
        panel_mode = request.GET.get("project_panel") == "1"
        response = render(request, "actions/partials/project_todo_create_errors.html" if panel_mode else "actions/partials/todo_create_errors.html", {"form": form})
        response["HX-Retarget"] = "#project-todo-feedback" if panel_mode else "#todo-form-feedback"
        response["HX-Reswap"] = "innerHTML"
        return response
    task = form.save()
    task.comment_count = 0
    panel_mode = request.GET.get("project_panel") == "1"
    response = render(request, "actions/partials/project_todo_row.html" if panel_mode else "actions/partials/todo_row.html", {"task": task, "today": timezone.localdate(), "is_new": panel_mode})
    response["HX-Trigger"] = "todoCreated"
    return response


def todo_row(request, pk):
    task = get_object_or_404(TodoTask.objects.select_related("project").annotate(comment_count=Count("comments")), pk=pk)
    panel_mode = request.GET.get("project_panel") == "1"
    return render(request, "actions/partials/project_todo_row.html" if panel_mode else "actions/partials/todo_row.html", {"task": task, "today": timezone.localdate()})


def todo_task_change_response(request, task, next_task=None):
    current_url = request.headers.get("HX-Current-URL", "")
    query = parse_qs(urlsplit(current_url).query)
    status_filter = query.get("status", ["open"])[0]
    project_filter = query.get("project", [""])[0]
    show_task = (
        (status_filter == "all" or status_filter == task.status or
         (status_filter == "open" and task.status != TodoTask.Status.DONE))
        and (not project_filter.isdigit() or str(task.project_id or "") == project_filter)
    )
    show_next_occurrence = (
        status_filter in ("open", "all", TodoTask.Status.STARTING)
        and (not project_filter.isdigit() or str(next_task.project_id or "") == project_filter if next_task else False)
    )
    return render(request, "actions/partials/todo_change_response.html", {
        "task": task,
        "next_task": next_task if show_next_occurrence else None,
        "show_task": show_task,
    })


def todo_edit(request, pk):
    task = get_object_or_404(TodoTask.objects.select_related("project").annotate(comment_count=Count("comments")), pk=pk)
    form = TodoTaskForm(request.POST or None, instance=task)
    if request.method == "POST" and form.is_valid():
        was_completed = task.status == TodoTask.Status.DONE
        task = form.save()
        next_task = TodoTask.objects.filter(recurrence_parent=task).annotate(comment_count=Count("comments")).first() if not was_completed and task.status == TodoTask.Status.DONE else None
        if request.GET.get("project_panel") == "1":
            if task.status == TodoTask.Status.DONE:
                return render(request, "actions/partials/project_todo_completed.html", {"task": task, "next_task": next_task, "today": timezone.localdate()})
            return render(request, "actions/partials/project_todo_row.html", {"task": task, "today": timezone.localdate()})
        return todo_task_change_response(request, task, next_task)
    panel_mode = request.GET.get("project_panel") == "1"
    return render(request, "actions/partials/project_todo_edit_row.html" if panel_mode else "actions/partials/todo_edit_row.html", {"task": task, "form": form})


@require_POST
def todo_complete(request, pk):
    task = get_object_or_404(TodoTask.objects.select_related("project").annotate(comment_count=Count("comments")), pk=pk)
    was_completed = task.status == TodoTask.Status.DONE
    task.status = TodoTask.Status.DONE
    task.save(update_fields={"status"})
    next_task = TodoTask.objects.filter(recurrence_parent=task).annotate(comment_count=Count("comments")).first() if not was_completed else None
    if request.GET.get("project_panel") == "1":
        return render(request, "actions/partials/project_todo_completed.html", {"task": task, "next_task": next_task, "today": timezone.localdate()})
    return todo_task_change_response(request, task, next_task)


@require_POST
def meeting_todo_complete(request, pk):
    task = get_object_or_404(TodoTask, pk=pk)
    task.status = TodoTask.Status.DONE
    task.save(update_fields={"status"})
    return render(request, "actions/partials/meeting_todo_completed_response.html", {"task": task})


def meeting_rida_comments(request, pk):
    entry = get_object_or_404(Entry.objects.annotate(comment_count=Count("comments")), pk=pk, kind=Entry.Kind.ACTION)
    return render(request, "actions/partials/meeting_rida_comments_response.html", {
        "entry": entry,
        "comments": entry.comments.all(),
        "form": CommentForm(),
        "update_button": False,
    })


@require_POST
def meeting_rida_add_comment(request, pk):
    entry = get_object_or_404(Entry.objects.annotate(comment_count=Count("comments")), pk=pk, kind=Entry.Kind.ACTION)
    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.entry = entry
        comment.date = timezone.localdate()
        comment.save()
        entry.comment_count += 1
    return render(request, "actions/partials/meeting_rida_comments_response.html", {
        "entry": entry,
        "comments": entry.comments.all(),
        "form": form if not form.is_valid() else CommentForm(),
        "update_button": form.is_valid(),
    })


def todo_comments(request, pk):
    task = get_object_or_404(TodoTask.objects.annotate(comment_count=Count("comments")), pk=pk)
    return render(request, "actions/partials/todo_comments_response.html", {
        "task": task,
        "comments": task.comments.all(),
        "form": TodoCommentForm(),
        "todo_button_oob": True,
    })


@require_POST
def todo_add_comment(request, pk):
    task = get_object_or_404(TodoTask.objects.annotate(comment_count=Count("comments")), pk=pk)
    form = TodoCommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.task = task
        comment.save()
        task.comment_count += 1
        form = TodoCommentForm()
    return render(request, "actions/partials/todo_comments_response.html", {
        "task": task,
        "comments": task.comments.all(),
        "form": form,
        "todo_button_oob": True,
    })


@require_POST
def todo_delete(request, pk):
    task = get_object_or_404(TodoTask, pk=pk)
    task.delete()
    return HttpResponse("")


def create_global_useful_link(request):
    form = UsefulLinkForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        link = form.save(commit=False)
        link.project = None
        link.save()
        messages.success(request, "Lien utile transverse ajouté.")
        return redirect("global_useful_links_index")
    return render(request, "actions/useful_link_form.html", {
        "form": form, "active_module": "global_useful_links", "is_global_links": True,
        "title": "Ajouter un lien utile transverse", "submit_label": "Ajouter le lien",
    })


def create_useful_link(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    form = UsefulLinkForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        link = form.save(commit=False)
        link.project = project
        link.save()
        messages.success(request, "Lien utile ajouté.")
        return redirect("useful_links_index", project_id=project.pk)
    return render(request, "actions/useful_link_form.html", {
        "form": form, "selected_project": project, "active_module": "useful_links",
        "is_global_links": False, "title": "Ajouter un lien utile", "submit_label": "Ajouter le lien",
    })


def edit_useful_link(request, pk):
    link = get_object_or_404(UsefulLink.objects.select_related("project"), pk=pk)
    form = UsefulLinkForm(request.POST or None, instance=link)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Lien utile mis à jour.")
        if link.project_id:
            return redirect("useful_links_index", project_id=link.project_id)
        return redirect("global_useful_links_index")
    return render(request, "actions/useful_link_form.html", {
        "form": form, "selected_project": link.project,
        "active_module": "useful_links" if link.project_id else "global_useful_links",
        "is_global_links": not bool(link.project_id),
        "title": "Modifier le lien", "submit_label": "Enregistrer",
    })


@require_POST
def delete_useful_link(request, pk):
    link = get_object_or_404(UsefulLink.objects.select_related("project"), pk=pk)
    project_id = link.project_id
    link.delete()
    messages.success(request, "Lien utile supprimé.")
    if project_id:
        return redirect("useful_links_index", project_id=project_id)
    return redirect("global_useful_links_index")


def rida_index(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    entries, query, status, kind = filtered_entries(request, selected_project)
    sort = request.GET.get("sort", "date_asc")
    sort_orderings = {
        "date_asc": ("due_date", "reference"),
        "date_desc": ("-due_date", "reference"),
        "priority": ("priority", "due_date", "reference"),
        "priority_desc": ("-priority", "due_date", "reference"),
    }
    if sort not in sort_orderings:
        sort = "date_asc"
    priority_order = Case(
        When(priority=Entry.Priority.CRITICAL, then=0),
        When(priority=Entry.Priority.HIGH, then=1),
        When(priority=Entry.Priority.LOW, then=2),
        default=3,
        output_field=IntegerField(),
    )
    if sort.startswith("priority"):
        entries = entries.order_by(priority_order.desc() if sort == "priority_desc" else priority_order, "due_date", "reference")
    else:
        entries = entries.order_by(*sort_orderings[sort])
    all_entries = Entry.objects.filter(project=selected_project)
    count_entries = all_entries
    if query:
        count_entries = count_entries.filter(
            Q(reference__icontains=query) | Q(theme__icontains=query) | Q(measure__icontains=query)
            | Q(owner__icontains=query) | Q(comments__text__icontains=query)
        ).distinct()
    if status == "active":
        count_entries = count_entries.exclude(status=Entry.Status.DONE)
    elif status:
        count_entries = count_entries.filter(status=status)
    kind_counts = {
        entry_kind: count_entries.filter(kind=entry_kind).count()
        for entry_kind, _label in Entry.Kind.choices
    }
    context = {
        "entries": entries, "query": query, "selected_status": status, "selected_kind": kind, "sort": sort,
        "action_count": kind_counts[Entry.Kind.ACTION],
        "decision_count": kind_counts[Entry.Kind.DECISION],
        "information_count": kind_counts[Entry.Kind.INFORMATION],
        "selected_project": selected_project, "active_module": "rida",
        "total": all_entries.count(),
        "open_count": all_entries.filter(kind=Entry.Kind.ACTION).exclude(status=Entry.Status.DONE).count(),
        "closed_count": all_entries.filter(status=Entry.Status.DONE).count(),
        "title": selected_project.name,
    }
    return render(request, "actions/index.html", context)


@require_POST
def update_entry_priority(request, pk):
    entry = get_object_or_404(Entry, pk=pk, kind=Entry.Kind.ACTION)
    priority = request.POST.get("priority")
    if priority not in Entry.Priority.values:
        return JsonResponse({"error": "Priorité invalide."}, status=400)
    entry.priority = priority
    entry.save(update_fields=["priority"])
    return JsonResponse({"priority": entry.priority, "label": entry.get_priority_display()})


def risk_index(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    risks = list(selected_project.risks.prefetch_related("comments"))
    impact_levels = [Risk.Impact.CRITICAL, Risk.Impact.HIGH, Risk.Impact.MODERATE, Risk.Impact.LOW]
    probability_levels = [
        Risk.Probability.LOW,
        Risk.Probability.MODERATE,
        Risk.Probability.HIGH,
        Risk.Probability.CRITICAL,
    ]
    impact_rank = {level: index for index, level in enumerate(impact_levels)}
    probability_rank = {level: index for index, level in enumerate(probability_levels)}
    matrix_rows = []
    for impact in impact_levels:
        cells = []
        for probability in probability_levels:
            score = (3 - impact_rank[impact]) + probability_rank[probability]
            tone = "emerald" if score <= 1 else "amber" if score <= 3 else "orange" if score <= 5 else "rose"
            cells.append({
                "probability": probability,
                "tone": tone,
                "risks": [risk for risk in risks if risk.impact == impact and risk.probability == probability],
            })
        matrix_rows.append({"impact": impact, "cells": cells})
    return render(request, "actions/risk_index.html", {
        "selected_project": selected_project,
        "active_module": "risks",
        "risks": risks,
        "probability_levels": probability_levels,
        "matrix_rows": matrix_rows,
        "title": f"Risques · {selected_project.name}",
    })


def export_risks_excel(request, project_id):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    project = get_object_or_404(Project, pk=project_id)
    risks = project.risks.prefetch_related("comments").all()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Risques"
    headers = [
        "Référence", "Risque", "Probabilité", "Impact", "Date d’ouverture",
        "Tendance", "Date de mise à jour", "Date du dernier commentaire", "Dernier commentaire",
    ]
    widths = [14, 58, 18, 18, 20, 20, 22, 27, 72]
    dark = "343B56"
    accent = "5D5CE2"
    thin_gray = Side(style="thin", color="E6E9EC")

    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title = sheet.cell(1, 1, f"Risques — {project.name}")
    title.font = Font(name="Aptos Display", size=18, bold=True, color="FFFFFF")
    title.fill = PatternFill("solid", fgColor=dark)
    title.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 32
    sheet.cell(2, 1, f"Exporté le {timezone.localdate().strftime('%d/%m/%Y')}").font = Font(italic=True, color="75808A", size=10)

    for column, (header, width) in enumerate(zip(headers, widths), start=1):
        cell = sheet.cell(4, column, header)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = PatternFill("solid", fgColor=accent)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.column_dimensions[cell.column_letter].width = width
    sheet.row_dimensions[4].height = 30

    for row_number, risk in enumerate(risks, start=5):
        last_comment = next(iter(risk.comments.all()), None)
        values = [
            risk.reference, risk.title, risk.probability, risk.impact, risk.opened_at,
            risk.trend, risk.updated_on,
            last_comment.date if last_comment else None,
            last_comment.text if last_comment else "—",
        ]
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(row_number, column, value)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = Border(bottom=thin_gray)
            if column in (5, 7, 8) and value:
                cell.number_format = "dd/mm/yyyy"
        trend_cell = sheet.cell(row_number, 6)
        trend_cell.font = Font(bold=True, color={
            Risk.Trend.IMPROVING: "16845B",
            Risk.Trend.STABLE: "68737D",
            Risk.Trend.DEGRADING: "D13D55",
        }.get(risk.trend, dark), size=10)
        sheet.row_dimensions[row_number].height = 36

    last_row = max(4, sheet.max_row)
    sheet.freeze_panes = "A5"
    sheet.auto_filter.ref = f"A4:I{last_row}"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_margins.left = 0.25
    sheet.page_margins.right = 0.25
    sheet.page_margins.top = 0.5
    sheet.page_margins.bottom = 0.5

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="Risques-{slugify(project.name) or "projet"}.xlsx"'
    return response


def flash_report_index(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    reports = selected_project.flash_reports.all()
    return render(request, "actions/flash_report_index.html", {
        "selected_project": selected_project,
        "active_module": "flash_reports",
        "flash_reports": reports,
        "title": f"Flash reports · {selected_project.name}",
    })


def global_flash_report_index(request):
    reports = FlashReport.objects.select_related("project").order_by("-created_at", "-id")
    projects = Project.objects.order_by("name")
    project_id = request.GET.get("project", "")
    created_from = request.GET.get("date_from", "")
    created_to = request.GET.get("date_to", "")
    if project_id:
        reports = reports.filter(project_id=project_id)
    parsed_from = parse_date(created_from) if created_from else None
    parsed_to = parse_date(created_to) if created_to else None
    if parsed_from:
        reports = reports.filter(created_at__date__gte=parsed_from)
    if parsed_to:
        reports = reports.filter(created_at__date__lte=parsed_to)
    return render(request, "actions/global_flash_report_index.html", {
        "flash_reports": reports, "projects": projects, "selected_project_id": project_id,
        "date_from": created_from, "date_to": created_to,
        "active_module": "global_flash_reports", "title": "Flash reports",
    })


@require_POST
def delete_flash_report(request, pk):
    report = get_object_or_404(FlashReport, pk=pk)
    report.delete()
    messages.success(request, "Flash report supprimé.")
    return redirect("global_flash_report_index")


@require_POST
def duplicate_flash_report(request, pk):
    original = get_object_or_404(FlashReport.objects.prefetch_related("jira_snapshots", "planning_plans"), pk=pk)
    duplicate = FlashReport.objects.create(
        project=original.project,
        title=f"{original.title[:192]} (copie)",
        report_date=original.report_date,
        weather=original.weather,
        trend=original.trend,
        **{field: getattr(original, field) for field in FlashReport.RICH_TEXT_FIELDS},
        planning_gantt_color_mode=original.planning_gantt_color_mode,
        planning_gantt_date_mode=original.planning_gantt_date_mode,
        jira_consolidation=original.jira_consolidation,
    )
    duplicate.jira_snapshots.set(original.jira_snapshots.all())
    duplicate.planning_plans.set(original.planning_plans.all())
    messages.success(request, "Le flash report a été dupliqué.")
    return redirect("edit_flash_report", pk=duplicate.pk)


def meeting_index(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    meetings = selected_project.meetings.annotate(
        todo_count=Count("todo_tasks", distinct=True),
        rida_count=Count("rida_items", distinct=True),
    ).order_by("meeting_date", "meeting_time", "name", "id")
    today = timezone.localdate()
    meeting_sections = {
        "past": meetings.filter(meeting_date__lt=today),
        "today": meetings.filter(meeting_date=today),
        "upcoming": meetings.filter(meeting_date__gt=today),
    }
    return render(request, "actions/meeting_index.html", {
        "selected_project": selected_project,
        "active_module": "meetings",
        "meetings": meetings,
        "meeting_sections": meeting_sections,
        "today": today,
        "title": f"Meetings · {selected_project.name}",
    })


def global_meeting_index(request):
    meetings = Meeting.objects.select_related("project").annotate(
        todo_count=Count("todo_tasks", distinct=True),
        rida_count=Count("rida_items", distinct=True),
    ).order_by("project__name", "meeting_date", "meeting_time", "name", "id")
    grouped_meetings = {}
    for meeting in meetings:
        grouped_meetings.setdefault(meeting.project, []).append(meeting)
    meeting_groups = [
        {"project": project, "meetings": grouped_meetings[project]}
        for project in sorted(grouped_meetings, key=lambda project: (project is None, project.name.casefold() if project else ""))
    ]
    today = timezone.localdate()
    dated_meetings = {"past": [], "today": [], "upcoming": []}
    for meeting in meetings:
        section = "past" if meeting.meeting_date < today else "today" if meeting.meeting_date == today else "upcoming"
        dated_meetings[section].append(meeting)
    dated_meeting_groups = {}
    for section, section_meetings in dated_meetings.items():
        grouped = {}
        for meeting in section_meetings:
            grouped.setdefault(meeting.project, []).append(meeting)
        dated_meeting_groups[section] = [
            {"project": project, "meetings": grouped[project]}
            for project in sorted(grouped, key=lambda project: (project is None, project.name.casefold() if project else ""))
        ]
    requested_week = request.GET.get("week", "")
    try:
        week_start = date.fromisoformat(requested_week)
        if week_start.weekday() != 0:
            raise ValueError
    except (TypeError, ValueError):
        week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    day_meetings = {}
    week_meetings = meetings.filter(meeting_date__range=(week_start, week_end)).order_by("meeting_date", "meeting_time", "project__name", "name", "id")
    for meeting in week_meetings:
        day_meetings.setdefault(meeting.meeting_date, []).append(meeting)
    week_days = [week_start + timedelta(days=offset) for offset in range(7)]
    previous_week = (week_start - timedelta(days=7)).isoformat()
    next_week = (week_start + timedelta(days=7)).isoformat()
    week_label = f"du {week_start:%d/%m/%Y} au {week_end:%d/%m/%Y}"
    return render(request, "actions/meeting_index.html", {
        "active_module": "global_meetings",
        "meeting_groups": meeting_groups,
        "dated_meeting_groups": dated_meeting_groups,
        "is_global_meetings": True,
        "title": "Meetings",
        "meeting_view": "list" if request.GET.get("view") == "list" else "agenda",
        "week_days": [
            {"date": day, "meetings": day_meetings.get(day, [])}
            for day in week_days
        ],
        "week_label": week_label,
        "previous_week": previous_week,
        "next_week": next_week,
        "current_week": week_start.isoformat(),
        "today": today,
    })


@require_POST
def delete_meeting(request, pk):
    meeting = get_object_or_404(Meeting, pk=pk)
    project_id = meeting.project_id
    meeting.delete()
    messages.success(request, "Meeting supprimé.")
    if project_id:
        return redirect("meeting_index", project_id=project_id)
    return redirect(f"{reverse('global_meeting_index')}?view=list")


@require_POST
def autosave_meeting_notes(request, pk):
    meeting = get_object_or_404(Meeting, pk=pk)
    meeting.notes = request.POST.get("notes", "")
    meeting.save(update_fields={"notes"})
    return JsonResponse({"saved": True})


def export_meeting_ics(request, pk):
    meeting = get_object_or_404(
        Meeting.objects.select_related("project").prefetch_related("todo_tasks", "rida_items"), pk=pk
    )
    title = f"{meeting.project.name} - {meeting.name}" if meeting.project else meeting.name
    agenda_items = [task.title for task in meeting.todo_tasks.all()]
    agenda_items.extend(item.measure for item in meeting.rida_items.all())
    notes_html = re.sub(r"<br\s*/?>", "\n", meeting.notes or "", flags=re.IGNORECASE)
    notes_html = re.sub(r"</(p|div|li|h[1-6])\s*>", "\n", notes_html, flags=re.IGNORECASE)
    notes = unescape(strip_tags(notes_html)).strip()
    plain_agenda = ["Ordre du jour :"]
    plain_agenda.extend(f"• {item}" for item in agenda_items)
    if notes:
        plain_agenda.extend(["", notes])
    description = "\n".join(plain_agenda)
    html_agenda = "<b>Ordre du jour :</b>"
    if agenda_items:
        html_agenda += "<ul>" + "".join(f"<li>{item}</li>" for item in agenda_items) + "</ul>"
    if notes:
        html_agenda += "<br>" + (meeting.notes or "")

    # Outlook needs an end time; use a one-hour default when no duration is stored.
    local_start = datetime.combine(meeting.meeting_date, meeting.meeting_time or datetime.min.time())
    start = timezone.make_aware(local_start, timezone.get_current_timezone()).astimezone(datetime_timezone.utc)
    end = start + timedelta(hours=1)

    def ical_escape(value):
        return str(value).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "")

    def ical_line(name, value):
        line = f"{name}:{ical_escape(value)}"
        # Fold long UTF-8 lines as required by RFC 5545.
        chunks, current, size = [], "", 0
        for char in line:
            encoded_size = len(char.encode("utf-8"))
            if size + encoded_size > 73:
                chunks.append(current)
                current, size = " ", 1
            current += char
            size += encoded_size
        chunks.append(current)
        return "\r\n".join(chunks)

    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//RIDA App//Meeting//FR", "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT", ical_line("UID", f"meeting-{meeting.pk}@rida-app"),
        ical_line("DTSTAMP", datetime.now(datetime_timezone.utc).strftime("%Y%m%dT%H%M%SZ")),
        ical_line("DTSTART", start.strftime("%Y%m%dT%H%M%SZ")),
        ical_line("DTEND", end.strftime("%Y%m%dT%H%M%SZ")),
        ical_line("SUMMARY", title), ical_line("DESCRIPTION", description),
        ical_line("X-ALT-DESC;FMTTYPE=text/html", html_agenda),
        "END:VEVENT", "END:VCALENDAR",
    ]
    response = HttpResponse("\r\n".join(lines) + "\r\n", content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{slugify(title) or "meeting"}.ics"'
    return response


def export_meeting_email(request, pk):
    meeting = get_object_or_404(Meeting.objects.select_related("project"), pk=pk)
    title = f"{meeting.project.name} - {meeting.name}" if meeting.project else meeting.name
    notes_html = re.sub(r"<br\s*/?>", "\n", meeting.notes or "", flags=re.IGNORECASE)
    notes_html = re.sub(r"<li\b[^>]*>", "\n• ", notes_html, flags=re.IGNORECASE)
    notes_html = re.sub(r"</li\s*>", "\n", notes_html, flags=re.IGNORECASE)
    notes_html = re.sub(r"</(p|div|ul|ol|h[1-6])\s*>", "\n", notes_html, flags=re.IGNORECASE)
    notes = unescape(strip_tags(notes_html)).strip()
    message = EmailMessage(policy=SMTP)
    message["Subject"] = f"Compte rendu – {title}"
    message["X-Unsent"] = "1"
    message.set_content(notes, subtype="plain", charset="utf-8")
    html_body = (
        '<html><head><meta charset="utf-8"></head>'
        '<body style="font-family: Arial, sans-serif; font-size: 11pt; color: #1f2937;">'
        f"{meeting.notes or ''}"
        "</body></html>"
    )
    message.add_alternative(html_body, subtype="html", charset="utf-8")
    response = HttpResponse(message.as_bytes(), content_type="message/rfc822")
    response["Content-Disposition"] = f'attachment; filename="{slugify(title) or "meeting"}-email.eml"'
    return response


def meeting_selection_context(form, project):
    def selected_ids(field_name):
        values = form[field_name].value() or []
        if isinstance(values, (str, int)):
            values = [values]
        return {int(value) for value in values if str(value).isdigit()}

    todo_tasks = TodoTask.objects.select_related("project").annotate(comment_count=Count("comments")).order_by("planned_date", "id")
    rida_items = Entry.objects.select_related("project").filter(kind=Entry.Kind.ACTION).exclude(status=Entry.Status.DONE).annotate(comment_count=Count("comments")).order_by("due_date", "reference")
    todo_ids = selected_ids("todo_tasks")
    todo_tasks = todo_tasks.filter(~Q(status=TodoTask.Status.DONE) | Q(pk__in=todo_ids))
    if project:
        todo_tasks = todo_tasks.filter(project=project)
        rida_items = rida_items.filter(project=project)
    todo_tasks = list(todo_tasks)
    rida_items = list(rida_items)
    rida_ids = selected_ids("rida_items")
    return {
        "associated_todo_tasks": [task for task in todo_tasks if task.pk in todo_ids],
        "available_todo_tasks": [task for task in todo_tasks if task.pk not in todo_ids],
        "associated_rida_items": [item for item in rida_items if item.pk in rida_ids],
        "available_rida_items": [item for item in rida_items if item.pk not in rida_ids],
    }


def meeting_add_todo(request, pk):
    meeting = get_object_or_404(Meeting.objects.select_related("project"), pk=pk)
    initial = {"planned_date": timezone.localdate(), "project": meeting.project}
    data = request.POST.copy() if request.method == "POST" else None
    if data is not None and meeting.project_id:
        data["project"] = str(meeting.project_id)
    form = TodoTaskForm(data, initial=initial)
    form.fields["status"].choices = [
        choice for choice in form.fields["status"].choices
        if choice[0] != TodoTask.Status.DONE
    ]
    if meeting.project_id:
        form.fields["project"].queryset = Project.objects.filter(pk=meeting.project_id)
    if request.method == "POST" and form.is_valid():
        task = form.save()
        meeting.todo_tasks.add(task)
        task.comment_count = 0
        response = render(request, "actions/partials/meeting_created_todo.html", {"meeting": meeting, "task": task})
        response["HX-Trigger-After-Settle"] = "meetingItemCreated"
        return response
    return render(request, "actions/partials/meeting_add_todo_form.html", {"meeting": meeting, "form": form})


def meeting_add_rida(request, pk):
    meeting = get_object_or_404(Meeting.objects.select_related("project"), pk=pk)
    data = request.POST.copy() if request.method == "POST" else None
    if data is not None:
        data["kind"] = Entry.Kind.ACTION
        data["status"] = Entry.Status.TODO
        data["created_at"] = timezone.localdate().isoformat()
        data["closed_at"] = ""
        if meeting.project_id:
            data["project"] = str(meeting.project_id)
    initial = {"kind": Entry.Kind.ACTION, "status": Entry.Status.TODO, "created_at": timezone.localdate()}
    if meeting.project_id:
        initial["project"] = meeting.project_id
    form = EntryForm(data, initial=initial)
    if meeting.project_id:
        form.fields["project"].queryset = Project.objects.filter(pk=meeting.project_id)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.kind = Entry.Kind.ACTION
        item.status = Entry.Status.TODO
        item.closed_at = None
        item.save()
        form.save_m2m()
        meeting.rida_items.add(item)
        item.comment_count = 0
        response = render(request, "actions/partials/meeting_created_rida.html", {"meeting": meeting, "item": item})
        response["HX-Trigger-After-Settle"] = "meetingItemCreated"
        return response
    return render(request, "actions/partials/meeting_add_rida_form.html", {"meeting": meeting, "form": form})


def create_meeting(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    form = MeetingForm(request.POST or None, project=selected_project, initial={"meeting_date": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        meeting = form.save(commit=False)
        meeting.project = selected_project
        meeting.save()
        form.save_m2m()
        messages.success(request, "Meeting créé.")
        return redirect("edit_meeting", pk=meeting.pk)
    return render(request, "actions/meeting_form.html", {
        "form": form,
        "selected_project": selected_project,
        "active_module": "meetings",
        "title": "Nouveau meeting",
        "back_url": f"/projet/{selected_project.pk}/meetings/",
        **meeting_selection_context(form, selected_project),
    })


def create_global_meeting(request):
    form = MeetingForm(request.POST or None, initial={"meeting_date": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        meeting = form.save(commit=False)
        meeting.project = None
        meeting.save()
        form.save_m2m()
        messages.success(request, "Meeting créé.")
        return redirect("edit_meeting", pk=meeting.pk)
    return render(request, "actions/meeting_form.html", {
        "form": form,
        "active_module": "global_meetings",
        "is_global_meetings": True,
        "title": "Nouveau meeting",
        "back_url": "/meetings-transverses/",
        **meeting_selection_context(form, None),
    })


def edit_meeting(request, pk):
    meeting = get_object_or_404(Meeting.objects.select_related("project"), pk=pk)
    form = MeetingForm(request.POST or None, instance=meeting, project=meeting.project)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Meeting mis à jour.")
        return redirect("edit_meeting", pk=meeting.pk)
    return render(request, "actions/meeting_form.html", {
        "form": form,
        "meeting": meeting,
        "selected_project": meeting.project,
        "active_module": "meetings" if meeting.project_id else "global_meetings",
        "is_global_meetings": not bool(meeting.project_id),
        "title": meeting.name,
        "back_url": f"/projet/{meeting.project_id}/meetings/" if meeting.project_id else "/meetings-transverses/",
        **meeting_selection_context(form, meeting.project),
    })


def create_flash_report(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    today = timezone.localdate()
    form = FlashReportForm(request.POST or None, project=selected_project, initial={
        "report_date": today,
        "title": f"Flash report du {today.strftime('%d/%m/%Y')}",
    })
    if request.method == "POST" and form.is_valid():
        report = form.save(commit=False)
        report.project = selected_project
        report.save()
        form.save_m2m()
        messages.success(request, "Flash report créé.")
        return redirect("edit_flash_report", pk=report.pk)
    return render(request, "actions/flash_report_form.html", {
        "form": form,
        "selected_project": selected_project,
        "active_module": "flash_reports",
        "title": "Nouveau flash report",
        "back_url": f"/projet/{selected_project.pk}/flash-reports/",
    })


def edit_flash_report(request, pk):
    report = get_object_or_404(FlashReport, pk=pk)
    form = FlashReportForm(request.POST or None, instance=report, project=report.project)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Flash report mis à jour.")
        return redirect("edit_flash_report", pk=report.pk)
    return render(request, "actions/flash_report_form.html", {
        "form": form,
        "flash_report": report,
        "selected_project": report.project,
        "active_module": "flash_reports",
        "title": report.title,
        "back_url": f"/projet/{report.project_id}/flash-reports/",
    })


@require_POST
def autosave_flash_report(request, project_id=None, pk=None):
    if pk is not None:
        report = get_object_or_404(FlashReport, pk=pk)
        project = report.project
    else:
        project = get_object_or_404(Project, pk=project_id)
        report = FlashReport(project=project)
    form = FlashReportForm(request.POST, instance=report, project=project)
    if not form.is_valid():
        errors = {name: [str(error) for error in field_errors] for name, field_errors in form.errors.items()}
        return JsonResponse({"saved": False, "errors": errors}, status=400)
    report = form.save(commit=False)
    report.project = project
    report.save()
    form.save_m2m()
    return JsonResponse({"saved": True, "id": report.pk, "url": reverse("edit_flash_report", args=[report.pk])})


def export_flash_report_pdf(request, pk):
    import unicodedata
    from html import escape
    from html.parser import HTMLParser

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    report = get_object_or_404(FlashReport.objects.select_related("project").prefetch_related("jira_snapshots", "planning_plans__phases", "planning_plans__milestones", "planning_plans__lot"), pk=pk)
    project = report.project
    risks = list(project.risks.prefetch_related("comments").all())
    remediation_actions = list(
        project.entries.filter(kind=Entry.Kind.ACTION, risks__project=project)
        .distinct().prefetch_related("risks").order_by("due_date", "reference")
    )
    jira_data = flash_report_jira_data(report)

    def safe_text(value):
        value = unicodedata.normalize("NFKC", str(value or ""))
        return value.encode("cp1252", "replace").decode("cp1252")

    class TextExtractor(HTMLParser):
        def __init__(self):
            super().__init__()
            self.parts = []

        def handle_starttag(self, tag, attrs):
            if tag in ("br", "p", "div", "li"):
                self.parts.append("\n")
                if tag == "li":
                    self.parts.append("• ")

        def handle_endtag(self, tag):
            if tag in ("p", "div", "li"):
                self.parts.append("\n")

        def handle_data(self, data):
            self.parts.append(data)

    def rich_text(value):
        extractor = TextExtractor()
        extractor.feed(value or "")
        lines = [line.strip() for line in "".join(extractor.parts).splitlines() if line.strip()]
        if not lines:
            return "<font color='#94a3b8'>Non renseigné</font>"
        return "<br/>".join(escape(safe_text(line)) for line in lines)

    buffer = BytesIO()
    page_width, page_height = landscape(A4)
    left_margin = right_margin = 17 * mm
    usable_width = page_width - left_margin - right_margin
    palette = {
        "indigo": colors.HexColor("#4f46e5"), "ink": colors.HexColor("#1e293b"),
        "text": colors.HexColor("#334155"), "muted": colors.HexColor("#64748b"),
        "line": colors.HexColor("#cbd5e1"), "soft": colors.HexColor("#f1f5f9"),
        "emerald": colors.HexColor("#d1fae5"), "amber": colors.HexColor("#fef3c7"),
        "orange": colors.HexColor("#ffedd5"), "rose": colors.HexColor("#ffe4e6"),
    }
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=21, leading=25, textColor=palette["ink"], alignment=0, spaceAfter=4))
    styles.add(ParagraphStyle(name="SectionHeading", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=palette["ink"], spaceBefore=13, spaceAfter=6, keepWithNext=True))
    styles.add(ParagraphStyle(name="SectionMarker", parent=styles["BodyText"], fontName="Helvetica-Bold", fontSize=8, leading=12, textColor=colors.white, alignment=TA_CENTER))
    styles.add(ParagraphStyle(name="StatusValue", parent=styles["BodyText"], fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=palette["ink"], alignment=TA_CENTER))
    styles.add(ParagraphStyle(name="FieldHeading", parent=styles["Heading3"], fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=palette["ink"], spaceBefore=1, spaceAfter=3, keepWithNext=True))
    styles.add(ParagraphStyle(name="ReportBody", parent=styles["BodyText"], fontName="Helvetica", fontSize=8.5, leading=12, textColor=palette["text"], spaceAfter=2))
    styles.add(ParagraphStyle(name="TableText", parent=styles["BodyText"], fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=palette["text"]))
    styles.add(ParagraphStyle(name="TableHeader", parent=styles["TableText"], fontName="Helvetica-Bold", textColor=palette["ink"], alignment=0))
    styles.add(ParagraphStyle(name="TableTotal", parent=styles["TableText"], fontName="Helvetica-Bold", textColor=palette["ink"]))
    styles.add(ParagraphStyle(name="TableTotalNumber", parent=styles["TableTotal"], alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name="TableNumber", parent=styles["TableText"], alignment=TA_RIGHT))
    styles.add(ParagraphStyle(name="DeltaText", parent=styles["TableNumber"], fontName="Helvetica-Bold"))
    styles.add(ParagraphStyle(name="MatrixCell", parent=styles["TableText"], alignment=TA_CENTER, fontName="Helvetica-Bold"))

    def para(value, style="ReportBody"):
        return Paragraph(escape(safe_text(value)), styles[style])

    def delta_para(value):
        value = float(value or 0)
        tone = "#be123c" if value > 0 else "#047857" if value < 0 else "#64748b"
        text = f"{value:+.2f}" if value > 0 else f"{value:.2f}"
        return Paragraph(f'<font color="{tone}">{escape(safe_text(text))}</font>', styles["DeltaText"])

    def total_para(value):
        return Paragraph(escape(safe_text(value)), styles["TableTotal"])

    def number_para(value, total=False):
        return Paragraph(escape(safe_text(value)), styles["TableTotalNumber" if total else "TableNumber"])

    def section_heading(label):
        heading = Table([[Paragraph("", styles["SectionMarker"]), Paragraph(escape(safe_text(label)), styles["SectionHeading"])]], colWidths=[3 * mm, usable_width - 3 * mm], hAlign="LEFT")
        heading.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (0, 0), palette["indigo"]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (0, 0), 0), ("RIGHTPADDING", (0, 0), (0, 0), 0),
            ("LEFTPADDING", (1, 0), (1, 0), 7), ("RIGHTPADDING", (1, 0), (1, 0), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return heading

    def info_card(label, value, width=None):
        width = width or usable_width / 2 - 16 * mm
        body = rich_text(value) if value else "<font color='#64748b'>—</font>"
        return Table([[Paragraph(escape(safe_text(label)), styles["FieldHeading"])], [Paragraph(body, styles["ReportBody"])]], colWidths=[width], hAlign="LEFT")
    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#e2e8f0"))
        canvas.setLineWidth(0.5)
        canvas.line(left_margin, page_height - 12 * mm, page_width - right_margin, page_height - 12 * mm)
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(left_margin, page_height - 9 * mm, safe_text(project.name))
        canvas.drawRightString(page_width - right_margin, 9 * mm, f"{doc.page}")
        canvas.restoreState()

    weather_labels = {"soleil": "Soleil", "nuage": "Nuage", "pluie": "Pluie", "orage": "Orage"}
    trend_labels = {"improving": "Am\u00e9lioration", "stable": "Stable", "degrading": "D\u00e9gradation"}

    class WeatherIcon(Flowable):
        def __init__(self, weather):
            super().__init__()
            self.weather = weather
            self.width = 18 * mm
            self.height = 18 * mm

        def draw(self):
            canvas = self.canv
            stroke = "#f59e0b" if self.weather == "soleil" else "#0284c7" if self.weather == "pluie" else "#4f46e5" if self.weather == "orage" else "#64748b"
            canvas.setStrokeColor(colors.HexColor(stroke))
            canvas.setLineWidth(1.7)
            canvas.setLineCap(1)
            if self.weather == "soleil":
                center_x, center_y, radius = 9 * mm, 9 * mm, 3 * mm
                canvas.circle(center_x, center_y, radius, stroke=1, fill=0)
                for angle in range(0, 360, 45):
                    import math
                    radians = math.radians(angle)
                    canvas.line(center_x + 4.5 * mm * math.cos(radians), center_y + 4.5 * mm * math.sin(radians), center_x + 6.2 * mm * math.cos(radians), center_y + 6.2 * mm * math.sin(radians))
                return
            cloud = canvas.beginPath()
            cloud.moveTo(3 * mm, 7 * mm)
            cloud.curveTo(1 * mm, 7 * mm, 1 * mm, 10.5 * mm, 4 * mm, 10.5 * mm)
            cloud.curveTo(4 * mm, 13 * mm, 7 * mm, 14 * mm, 9 * mm, 12 * mm)
            cloud.curveTo(12 * mm, 14 * mm, 16 * mm, 12 * mm, 15 * mm, 9.5 * mm)
            cloud.curveTo(15 * mm, 7.5 * mm, 13 * mm, 6 * mm, 11 * mm, 7 * mm)
            cloud.curveTo(9 * mm, 3.5 * mm, 4 * mm, 4 * mm, 4 * mm, 7 * mm)
            cloud.close()
            canvas.drawPath(cloud, stroke=1, fill=0)
            if self.weather in {"pluie", "orage"}:
                for x in (5 * mm, 9 * mm, 13 * mm):
                    canvas.line(x, 5 * mm, x - 1 * mm, 3 * mm)
            if self.weather == "orage":
                bolt = canvas.beginPath()
                bolt.moveTo(10 * mm, 7 * mm)
                bolt.lineTo(7.5 * mm, 4 * mm)
                bolt.lineTo(9.5 * mm, 4 * mm)
                bolt.lineTo(8 * mm, 1.5 * mm)
                canvas.drawPath(bolt, stroke=1, fill=0)

    class TrendChevron(Flowable):
        def __init__(self, trend):
            super().__init__()
            self.trend = trend
            self.width = 18 * mm
            self.height = 18 * mm

        def draw(self):
            canvas = self.canv
            canvas.setStrokeColor(colors.HexColor("#059669" if self.trend == "improving" else "#e11d48" if self.trend == "degrading" else "#64748b"))
            canvas.setLineWidth(2.5)
            canvas.setLineCap(1)
            path = canvas.beginPath()
            if self.trend == "improving":
                path.moveTo(4 * mm, 6 * mm)
                path.lineTo(9 * mm, 12 * mm)
                path.lineTo(14 * mm, 6 * mm)
            elif self.trend == "degrading":
                path.moveTo(4 * mm, 12 * mm)
                path.lineTo(9 * mm, 6 * mm)
                path.lineTo(14 * mm, 12 * mm)
            else:
                path.moveTo(4 * mm, 9 * mm)
                path.lineTo(14 * mm, 9 * mm)
            canvas.drawPath(path, stroke=1, fill=0)

    weather_card = Table([
        [Paragraph("MÉTÉO", styles["FieldHeading"])],
        [WeatherIcon(report.weather)],
        [Paragraph(escape(safe_text(weather_labels.get(report.weather, report.weather))), styles["StatusValue"])],
    ], colWidths=[38 * mm], hAlign="CENTER")
    trend_card = Table([
        [Paragraph("TENDANCE", styles["FieldHeading"])],
        [TrendChevron(report.trend)],
        [Paragraph(escape(safe_text(trend_labels.get(report.trend, report.trend))), styles["StatusValue"])],
    ], colWidths=[44 * mm], hAlign="CENTER")
    for status_card in (weather_card, trend_card):
        status_card.setStyle(TableStyle([
            ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ]))
    status_cards = Table([[weather_card, trend_card]], colWidths=[38 * mm, 44 * mm], hAlign="RIGHT")
    status_cards.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), palette["soft"]),
        ("BOX", (0, 0), (-1, -1), 0.6, palette["line"]),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, palette["line"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    title_block = Table([
        [Paragraph(escape(safe_text(report.title)), styles["ReportTitle"])],
        [Paragraph(escape(safe_text(f"{project.name} · {report.report_date:%d/%m/%Y}")), styles["ReportBody"])],
    ], colWidths=[usable_width * .62], hAlign="LEFT")
    header_block = Table([[title_block, status_cards]], colWidths=[usable_width * .64, usable_width * .36], hAlign="LEFT")
    header_block.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    metadata = [[
        info_card("Code projet", project.project_code or "—", usable_width / 3 - 10 * mm),
        info_card("Chef de projet", project.project_manager or "—", usable_width / 3 - 10 * mm),
        info_card("Directeur de projet", project.project_director or "—", usable_width / 3 - 10 * mm),
    ]]
    metadata_table = Table(metadata, colWidths=[usable_width / 3] * 3, hAlign="LEFT")
    metadata_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ("BOX", (0, 0), (-1, -1), 0.5, palette["line"]),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, palette["line"]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story = [header_block, Spacer(1, 4), metadata_table, Spacer(1, 4), section_heading("Synth\\u00e8se globale")]
    global_fields = [
        ("Messages cl\u00e9s", report.key_messages), ("Points d’attention", report.points_attention),
    ]
    project_fields = [
        ("Planning", report.planning), ("Scope", report.scope), ("Budget", report.budget),
        ("Qualit\u00e9", report.quality), ("Risques", report.risks_summary), ("\u00c9quipe", report.team),
        ("Relation Client", report.client_relation), ("D\u00e9cisions", report.decisions),
    ]
    global_cards = [info_card(label, value) for label, value in global_fields]
    global_table = Table([global_cards], colWidths=[usable_width / 2] * 2, hAlign="LEFT")
    global_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white), ("BOX", (0, 0), (-1, -1), 0.5, palette["line"]),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, palette["line"]), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(global_table)
    story.append(section_heading("Indicateurs cl\u00e9s du projet"))
    indicator_cards = [info_card(label, value) for label, value in project_fields]
    indicator_rows = [indicator_cards[index:index + 2] for index in range(0, len(indicator_cards), 2)]
    indicator_table = Table(indicator_rows, colWidths=[usable_width / 2] * 2, hAlign="LEFT")
    indicator_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.white), ("BOX", (0, 0), (-1, -1), 0.5, palette["line"]),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, palette["line"]), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(indicator_table)
    planning_plans = report.planning_plans.all()
    if planning_plans:
        story.append(section_heading("Plannings des lots"))
        for plan in planning_plans:
            story.append(para(safe_text(f"{plan.lot.name} — {plan.name}"), "FieldHeading"))
            planning_rows = []
            def report_planning_date(target, estimated):
                if report.planning_gantt_date_mode == FlashReport.PlanningGanttDateMode.ESTIMATED:
                    value = estimated or target
                    return value.strftime("%d/%m/%Y") if value else "—"
                target_text = target.strftime("%d/%m/%Y") if target else "—"
                if report.planning_gantt_date_mode == FlashReport.PlanningGanttDateMode.CURRENT and estimated and estimated != target:
                    return f"{target_text} (cible) / {estimated.strftime('%d/%m/%Y')} (estimé)"
                return target_text

            for phase in plan.phases.all():
                phase_name = safe_text(phase.name)
                if report.planning_gantt_color_mode == FlashReport.PlanningGanttColorMode.CUSTOM:
                    phase_name = Paragraph(f'<font color="{phase.color}">{escape(phase_name)}</font>', styles["TableText"])
                else:
                    phase_name = para(phase_name, "TableText")
                planning_rows.append([
                    para("Phase", "TableText"), phase_name,
                    para(report_planning_date(phase.start_date, phase.estimated_start_date), "TableText"),
                    para(report_planning_date(phase.end_date, phase.estimated_end_date), "TableText"), para(safe_text(phase.get_status_display()), "TableText"),
                ])
            for milestone in plan.milestones.all():
                milestone_name = safe_text(milestone.name)
                if report.planning_gantt_color_mode == FlashReport.PlanningGanttColorMode.CUSTOM:
                    milestone_name = Paragraph(f'<font color="{milestone.color}">{escape(milestone_name)}</font>', styles["TableText"])
                else:
                    milestone_name = para(milestone_name, "TableText")
                planning_rows.append([
                    para("Jalon", "TableText"), milestone_name,
                    para("—", "TableText"), para(report_planning_date(milestone.due_date, milestone.estimated_due_date), "TableText"),
                    para(safe_text(milestone.get_status_display()), "TableText"),
                ])
            if not planning_rows:
                planning_rows.append([para("Aucune phase ni jalon dans ce planning.", "TableText"), "", "", "", ""])
            planning_table = Table(
                [[para(label, "TableHeader") for label in ("Élément", "Nom", "Début", "Fin / échéance", "Statut")] , *planning_rows],
                colWidths=[usable_width * fraction for fraction in (.12, .38, .16, .19, .15)], repeatRows=1, hAlign="LEFT",
            )
            planning_table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), palette["soft"]), ("GRID", (0, 0), (-1, -1), 0.4, palette["line"]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            story.append(planning_table)
            story.append(Spacer(1, 5))
    story.append(section_heading("Matrice des risques"))
    impact_levels = [Risk.Impact.CRITICAL, Risk.Impact.HIGH, Risk.Impact.MODERATE, Risk.Impact.LOW]
    probability_levels = [Risk.Probability.LOW, Risk.Probability.MODERATE, Risk.Probability.HIGH, Risk.Probability.CRITICAL]
    impact_rank = {level: index for index, level in enumerate(impact_levels)}
    probability_rank = {level: index for index, level in enumerate(probability_levels)}
    tone_colors = {"emerald": palette["emerald"], "amber": palette["amber"], "orange": palette["orange"], "rose": palette["rose"]}
    matrix_data = [[para("Impact / Probabilité", "TableHeader")] + [para(safe_text(level), "TableHeader") for level in probability_levels]]
    matrix_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), palette["soft"]),
        ("BACKGROUND", (0, 1), (0, -1), palette["soft"]),
        ("GRID", (0, 0), (-1, -1), 0.5, palette["line"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]
    for row_index, impact in enumerate(impact_levels, start=1):
        matrix_data.append([para(safe_text(impact), "FieldHeading")])
        for col_index, probability in enumerate(probability_levels, start=1):
            matched = [risk.reference for risk in risks if risk.impact == impact and risk.probability == probability]
            matrix_data[-1].append(Paragraph("<br/>".join(escape(safe_text(ref)) for ref in matched) or "—", styles["MatrixCell"]))
            score = (3 - impact_rank[impact]) + probability_rank[probability]
            tone = "emerald" if score <= 1 else "amber" if score <= 3 else "orange" if score <= 5 else "rose"
            matrix_styles.append(("BACKGROUND", (col_index, row_index), (col_index, row_index), tone_colors[tone]))
    col_widths = [37 * mm] + [(usable_width - 37 * mm) / 4] * 4
    matrix_table = Table(matrix_data, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
    matrix_table.setStyle(TableStyle(matrix_styles))
    story.append(matrix_table)
    story.append(para("Les références affichées dans la matrice correspondent aux risques du projet."))

    def report_table(title, headers, rows, col_widths, empty_text, total_row=None, cell_tones=None):
        story.append(section_heading(title))
        data = [[Paragraph(escape(safe_text(label)), styles["TableHeader"]) for label in headers]]
        data.extend(rows)
        if not rows:
            data.append([Paragraph(escape(safe_text(empty_text)), styles["TableText"])] + [""] * (len(headers) - 1))
        if total_row:
            data.append(total_row)
        table = Table(data, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
        table_style = [
            ("BACKGROUND", (0, 0), (-1, 0), palette["soft"]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.4, palette["line"]),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
        if total_row:
            total_index = len(data) - 1
            table_style.extend([("BACKGROUND", (0, total_index), (-1, total_index), palette["soft"]), ("LINEABOVE", (0, total_index), (-1, total_index), 0.8, palette["indigo"])])
        for row_index, column_index, tone in cell_tones or []:
            table_style.append(("BACKGROUND", (column_index, row_index + 1), (column_index, row_index + 1), tone))
        if not rows:
            table_style.append(("SPAN", (0, 1), (-1, 1)))
        table.setStyle(TableStyle(table_style))
        story.append(table)

    for snapshot_data in jira_data["snapshots"]:
        if not snapshot_data["show_parent"] and not snapshot_data["show_label"]:
            continue
        story.append(section_heading(f"Consolidation Jira · {snapshot_data['snapshot'].name}"))
        if snapshot_data["show_parent"]:
            parent_rows = []
            for group in snapshot_data["parent_groups"]:
                parent_rows.append([
                    para(group.get("key", ""), "TableText"), para(group.get("summary", ""), "TableText"),
                    number_para(f'{group.get("actual_days", 0):.2f}'), number_para(f'{group.get("original_estimate_days", 0):.2f}'),
                    number_para(f'{group.get("remaining_estimate_days", 0):.2f}'), number_para(f'{group.get("landing_days", 0):.2f}'),
                    delta_para(group.get("delta_days", 0)),
                ])
            parent_totals = snapshot_data["parent_totals"]
            parent_total_row = [total_para("Total"), total_para(""), number_para(f'{parent_totals["actual_days"]:.2f}', True), number_para(f'{parent_totals["original_estimate_days"]:.2f}', True), number_para(f'{parent_totals["remaining_estimate_days"]:.2f}', True), number_para(f'{parent_totals["landing_days"]:.2f}', True), delta_para(parent_totals["delta_days"])]
            report_table("Par issue parente", ["Issue", "R\u00e9sum\u00e9", "R\u00e9el (j)", "Original (j)", "Reste (j)", "Atterrissage (j)", "Delta Original (j)"], parent_rows, [24*mm, 65*mm, 24*mm, 28*mm, 24*mm, 29*mm, usable_width-194*mm], "Aucune donn\u00e9e Jira.", total_row=parent_total_row)
        if snapshot_data["show_label"]:
            label_rows = []
            for row in snapshot_data["label_groups"]:
                cells = [para(row["label"], "TableText")]
                if snapshot_data["show_sold"]:
                    cells.append(number_para(f'{float(row["sold_days"]):.2f}') if row["sold_days"] not in (None, "") else para("—", "TableText"))
                cells.extend([
                    number_para(f'{row["original_estimate_days"]:.2f}'), number_para(f'{row["actual_days"]:.2f}'),
                    number_para(f'{row["remaining_estimate_days"]:.2f}'), number_para(f'{row["landing_days"]:.2f}'),
                    delta_para(row["delta_days"]),
                ])
                if snapshot_data["show_sold"]:
                    cells.append(delta_para(row["delta_sold_days"]) if row.get("sold_days") not in (None, "") else para("—", "TableText"))
                label_rows.append(cells)
            label_totals = snapshot_data["label_totals"]
            label_total_row = [total_para("Total du snapshot")]
            if snapshot_data["show_sold"]:
                label_total_row.append(number_para(f'{snapshot_data["sold_total"]:.2f}', True))
            label_total_row.extend([
                number_para(f'{label_totals["original_estimate_days"]:.2f}', True), number_para(f'{label_totals["actual_days"]:.2f}', True),
                number_para(f'{label_totals["remaining_estimate_days"]:.2f}', True), number_para(f'{label_totals["landing_days"]:.2f}', True),
                delta_para(label_totals["delta_days"]),
            ])
            if snapshot_data["show_sold"]:
                label_total_row.append(delta_para(snapshot_data["delta_sold_total"]))
            label_headers = ["Label"]
            numeric_widths = []
            if snapshot_data["show_sold"]:
                label_headers.append("Vendu (j)")
                numeric_widths.append(27 * mm)
            label_headers.extend(["Original (j)", "R\u00e9el (j)", "Reste (j)", "Atterrissage (j)", "Delta Original (j)"])
            numeric_widths.extend([27 * mm, 27 * mm, 25 * mm, 30 * mm, 32 * mm])
            if snapshot_data["show_sold"]:
                label_headers.append("Delta Vendu (j)")
                numeric_widths.append(32 * mm)
            label_widths = [usable_width - sum(numeric_widths)] + numeric_widths
            report_table("Par label", label_headers, label_rows, label_widths, "Aucun label.", total_row=label_total_row)
    risk_rows = []
    risk_cell_tones = []
    probability_tones = {Risk.Probability.CRITICAL: palette["rose"], Risk.Probability.HIGH: palette["orange"], Risk.Probability.MODERATE: palette["amber"], Risk.Probability.LOW: palette["emerald"]}
    impact_tones = {Risk.Impact.CRITICAL: palette["rose"], Risk.Impact.HIGH: palette["orange"], Risk.Impact.MODERATE: palette["amber"], Risk.Impact.LOW: palette["emerald"]}
    trend_tones = {Risk.Trend.IMPROVING: palette["emerald"], Risk.Trend.STABLE: palette["soft"], Risk.Trend.DEGRADING: palette["rose"]}
    for risk_index, risk in enumerate(risks):
        last_comment = next(iter(risk.comments.all()), None)
        comment_text = f"{last_comment.date:%d/%m/%Y} · {last_comment.text}" if last_comment else "—"
        risk_rows.append([
            para(risk.reference, "TableText"), para(risk.title, "TableText"),
            para(risk.probability, "TableText"), para(risk.impact, "TableText"),
            para(risk.opened_at.strftime("%d/%m/%Y"), "TableText"), para(risk.trend, "TableText"),
            para(risk.updated_on.strftime("%d/%m/%Y") if risk.updated_on else "—", "TableText"),
            para(comment_text, "TableText"),
        ])
        risk_cell_tones.extend([
            (risk_index, 2, probability_tones.get(risk.probability, colors.white)),
            (risk_index, 3, impact_tones.get(risk.impact, colors.white)),
            (risk_index, 5, trend_tones.get(risk.trend, colors.white)),
        ])
    risk_widths = [15, 58, 28, 24, 23, 30, 27, usable_width / mm - 205]
    report_table(
        "Liste détaillée des risques",
        ["Réf.", "Risque", "Probabilité", "Impact", "Ouvert le", "Tendance", "Mis à jour", "Dernier commentaire"],
        risk_rows, [width * mm for width in risk_widths], "Aucun risque enregistré pour ce projet.", cell_tones=risk_cell_tones,
    )

    remediation_rows = []
    for entry in remediation_actions:
        linked_risks = ", ".join(risk.reference for risk in entry.risks.all()) or "—"
        remediation_rows.append([
            para(entry.reference, "TableText"), para(entry.measure, "TableText"),
            para(linked_risks, "TableText"), para(entry.owner or "—", "TableText"),
            para(entry.status or "—", "TableText"),
            para(entry.due_date.strftime("%d/%m/%Y") if entry.due_date else "—", "TableText"),
        ])
    report_table(
        "Actions de remédiation identifiées",
        ["Réf.", "Action RIDA", "Risques associés", "Responsable", "Statut", "Échéance"],
        remediation_rows,
        [16 * mm, 85 * mm, 48 * mm, 36 * mm, 30 * mm, usable_width - 215 * mm],
        "Aucune action RIDA liée aux risques du projet.",
    )

    document = SimpleDocTemplate(
        buffer, pagesize=landscape(A4), rightMargin=right_margin, leftMargin=left_margin,
        topMargin=18 * mm, bottomMargin=16 * mm, title=safe_text(report.title), author=safe_text(project.name),
    )
    document.build(story, onFirstPage=on_page, onLaterPages=on_page)
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="Flash-report-{slugify(project.name) or "projet"}-{slugify(report.title) or report.pk}.pdf"'
    return response


def flash_report_jira_data(report):
    def totals(rows):
        return {key: sum(row.get(key, 0) for row in rows) for key in ("actual_days", "original_estimate_days", "remaining_estimate_days", "landing_days", "delta_days")}
    snapshots = []
    for snapshot in report.jira_snapshots.filter(project_id=report.project_id):
        data = snapshot.data or {}
        groups = data.get("result_groups", [])
        sold_values = data.get("label_sold_days", {})
        labels = {}
        for group in groups:
            for label in group.get("labels") or ["Sans label"]:
                row = labels.setdefault(label, {"label": label, "actual_days": 0, "original_estimate_days": 0, "remaining_estimate_days": 0, "landing_days": 0, "delta_days": 0})
                for key in ("actual_days", "original_estimate_days", "remaining_estimate_days", "landing_days", "delta_days"):
                    row[key] += group.get(key, 0)
        for label, row in labels.items():
            row["sold_days"] = sold_values.get(label, "")
            try:
                row["delta_sold_days"] = row["landing_days"] - float(row["sold_days"]) if row["sold_days"] not in (None, "") else None
            except (TypeError, ValueError):
                row["delta_sold_days"] = None
        has_sold_values = any(value not in (None, "") for value in sold_values.values())
        try:
            sold_total = sum(float(value) for value in sold_values.values() if value not in (None, ""))
        except (TypeError, ValueError):
            sold_total = 0
        show_parent = report.jira_consolidation in {FlashReport.JiraConsolidation.PARENT, FlashReport.JiraConsolidation.BOTH}
        show_label = report.jira_consolidation in {FlashReport.JiraConsolidation.LABEL, FlashReport.JiraConsolidation.BOTH}
        snapshots.append({
            "snapshot": snapshot,
            "show_parent": show_parent,
            "show_label": show_label,
            "show_sold": has_sold_values and show_label,
            "parent_groups": groups,
            "label_groups": sorted(labels.values(), key=lambda row: row["label"].casefold()),
            "parent_totals": totals(groups),
            "label_totals": totals(groups),
            "sold_total": sold_total,
            "delta_sold_total": totals(groups)["landing_days"] - sold_total,
        })
    return {
        "snapshots": snapshots,
    }


def export_flash_report_html(request, pk, preview=False):
    report = get_object_or_404(FlashReport.objects.select_related("project").prefetch_related("jira_snapshots", "planning_plans__phases", "planning_plans__milestones", "planning_plans__lot"), pk=pk)
    planning_plans = list(report.planning_plans.all())
    planning_gantts = []
    plotly_loaded = False
    for plan in planning_plans:
        phases = list(plan.phases.all())
        milestones = list(plan.milestones.all())
        gantt_html = build_planning_gantt(
            phases, milestones, include_plotlyjs="cdn" if not plotly_loaded else False,
            color_mode=report.planning_gantt_color_mode,
            date_mode=report.planning_gantt_date_mode,
        )
        if gantt_html:
            plotly_loaded = True
        planning_gantts.append({"lot": plan.lot, "plan": plan, "gantt_html": gantt_html})
    risks = list(report.project.risks.prefetch_related("comments").all())
    impact_levels = [Risk.Impact.CRITICAL, Risk.Impact.HIGH, Risk.Impact.MODERATE, Risk.Impact.LOW]
    probability_levels = [Risk.Probability.LOW, Risk.Probability.MODERATE, Risk.Probability.HIGH, Risk.Probability.CRITICAL]
    impact_rank = {level: index for index, level in enumerate(impact_levels)}
    probability_rank = {level: index for index, level in enumerate(probability_levels)}
    matrix_rows = []
    for impact in impact_levels:
        cells = []
        for probability in probability_levels:
            score = (3 - impact_rank[impact]) + probability_rank[probability]
            tone = "emerald" if score <= 1 else "amber" if score <= 3 else "orange" if score <= 5 else "rose"
            cells.append({"probability": probability, "tone": tone, "risks": [risk for risk in risks if risk.impact == impact and risk.probability == probability]})
        matrix_rows.append({"impact": impact, "cells": cells})
    probability_tones = {Risk.Probability.CRITICAL: "rose", Risk.Probability.HIGH: "orange", Risk.Probability.MODERATE: "amber", Risk.Probability.LOW: "emerald"}
    impact_tones = {Risk.Impact.CRITICAL: "rose", Risk.Impact.HIGH: "orange", Risk.Impact.MODERATE: "amber", Risk.Impact.LOW: "emerald"}
    trend_tones = {Risk.Trend.IMPROVING: "emerald", Risk.Trend.STABLE: "slate", Risk.Trend.DEGRADING: "rose"}
    for risk in risks:
        risk.probability_tone = probability_tones.get(risk.probability, "slate")
        risk.impact_tone = impact_tones.get(risk.impact, "slate")
        risk.trend_tone = trend_tones.get(risk.trend, "slate")
    remediation_actions = report.project.entries.filter(kind=Entry.Kind.ACTION, risks__project=report.project).distinct().prefetch_related("risks").order_by("due_date", "reference")
    response = render(request, "actions/flash_report_export.html", {
        "report": report, "project": report.project, "risks": risks,
        "probability_levels": probability_levels, "matrix_rows": matrix_rows,
        "remediation_actions": remediation_actions, "jira_data": flash_report_jira_data(report),
        "preview_mode": preview,
        "planning_gantts": planning_gantts,
        "project_fields": [
            ("planning", "Planning", report.planning), ("scope", "Scope", report.scope), ("budget", "Budget", report.budget),
            ("quality", "Qualité", report.quality), ("risks", "Risques", report.risks_summary), ("team", "Équipe", report.team),
            ("client", "Relation Client", report.client_relation), ("decisions", "Décisions", report.decisions),
        ],
    })
    if preview:
        response["Content-Disposition"] = "inline"
    else:
        client_name = report.project.client.name if report.project.client_id else "Sans client"
        project_code = report.project.project_code or report.project.name
        def filename_part(value):
            return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", str(value)).strip(" .") or "inconnu"
        filename = "_".join((filename_part(client_name), "Flash report", filename_part(project_code), report.report_date.strftime("%Y%m%d")))
        response["Content-Disposition"] = f'attachment; filename="{filename}.html"'
    return response


def preview_flash_report_html(request, pk):
    return export_flash_report_html(request, pk, preview=True)


def create_risk(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    form = RiskForm(request.POST or None, initial={"opened_at": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        risk = form.save(commit=False)
        risk.project = selected_project
        risk.save()
        messages.success(request, f"Risque {risk.reference} créé.")
        return redirect("edit_risk", pk=risk.pk)
    return render(request, "actions/risk_form.html", {
        "form": form,
        "selected_project": selected_project,
        "active_module": "risks",
        "title": "Nouveau risque",
        "back_url": f"/projet/{selected_project.pk}/risques/",
    })


def edit_risk(request, pk):
    risk = get_object_or_404(Risk.objects.prefetch_related("comments", "history"), pk=pk)
    form = RiskForm(request.POST or None, instance=risk)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Risque {risk.reference} mis à jour.")
        return redirect("edit_risk", pk=risk.pk)
    return render(request, "actions/risk_form.html", {
        "form": form,
        "risk": risk,
        "selected_project": risk.project,
        "active_module": "risks",
        "title": risk.reference,
        "back_url": f"/projet/{risk.project_id}/risques/",
        "comment_form": RiskCommentForm(),
        "linked_actions": risk.actions.filter(kind=Entry.Kind.ACTION).order_by("due_date", "reference"),
        "risk_history": risk.history.filter(is_hidden=False),
        "hidden_risk_history": risk.history.filter(is_hidden=True),
    })


@require_POST
def toggle_risk_history_visibility(request, pk):
    change = get_object_or_404(RiskHistory, pk=pk)
    change.is_hidden = not change.is_hidden
    change.save(update_fields=["is_hidden"])
    messages.success(request, "Entrée masquée de l’historique." if change.is_hidden else "Entrée réaffichée dans l’historique.")
    return redirect("edit_risk", pk=change.risk_id)


@require_POST
def add_risk_comment(request, pk):
    risk = get_object_or_404(Risk, pk=pk)
    form = RiskCommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.risk = risk
        comment.save()
        messages.success(request, "Commentaire ajouté.")
    else:
        messages.error(request, "Le commentaire ne peut pas être vide.")
    return redirect("edit_risk", pk=risk.pk)


def export_excel(request, project_id):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    project = get_object_or_404(Project, pk=project_id)
    entries, _, _, _ = filtered_entries(request, project)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "RIDA"
    headers = ["Réf.", "Thématique", "Mesure à prendre", "Responsable", "Créé le", "Échéance", "Statut", "Dernier commentaire"]
    widths = [12, 22, 72, 24, 16, 16, 18, 72]
    dark = "343B56"
    accent = "5D5CE2"
    thin_gray = Side(style="thin", color="E6E9EC")

    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title = sheet.cell(1, 1, f"Suivi RIDA — {project.name}")
    title.font = Font(name="Aptos Display", size=18, bold=True, color="FFFFFF")
    title.fill = PatternFill("solid", fgColor=dark)
    title.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 32
    sheet.cell(2, 1, f"Exporté le {timezone.localdate().strftime('%d/%m/%Y')}").font = Font(italic=True, color="75808A", size=10)

    for column, (header, width) in enumerate(zip(headers, widths), start=1):
        cell = sheet.cell(4, column, header)
        cell.font = Font(bold=True, color="FFFFFF", size=10)
        cell.fill = PatternFill("solid", fgColor=accent)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.column_dimensions[cell.column_letter].width = width
    sheet.row_dimensions[4].height = 28

    for row_number, entry in enumerate(entries, start=5):
        status_label = entry.kind if entry.kind != Entry.Kind.ACTION else (entry.status or Entry.Status.TODO)
        values = [
            entry.reference, entry.theme or "—", entry.measure, entry.owner or "—",
            entry.created_at, entry.due_date, status_label, entry.last_comment_text or "—",
        ]
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(row_number, column, value)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = Border(bottom=thin_gray)
            if isinstance(value, str):
                cell.data_type = "s"
            if column in (5, 6) and value:
                cell.number_format = "dd/mm/yyyy"
        status_cell = sheet.cell(row_number, 7)
        status_cell.font = Font(bold=True, color="FFFFFF" if status_label == Entry.Status.DONE else dark, size=10)
        if status_label == Entry.Status.DONE:
            status_cell.fill = PatternFill("solid", fgColor="21845B")
        elif status_label == Entry.Status.DOING:
            status_cell.fill = PatternFill("solid", fgColor="FFF4D8")
            status_cell.font = Font(bold=True, color="9C6900", size=10)
        elif status_label == Entry.Status.TODO:
            status_cell.fill = PatternFill("solid", fgColor="F0F1F3")
            status_cell.font = Font(bold=True, color="69737D", size=10)
        else:
            status_cell.fill = PatternFill("solid", fgColor="EFEFFF")
            status_cell.font = Font(bold=True, color="5554C5", size=10)

    last_row = max(4, sheet.max_row)
    sheet.freeze_panes = "A5"
    sheet.auto_filter.ref = f"A4:H{last_row}"
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_margins.left = 0.25
    sheet.page_margins.right = 0.25
    sheet.page_margins.top = 0.5
    sheet.page_margins.bottom = 0.5

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="RIDA-{slugify(project.name) or "projet"}.xlsx"'
    return response


def _project_export_response(workbook, filename):
    buffer = BytesIO()
    workbook.save(buffer)
    response = HttpResponse(buffer.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
    return response


def _export_sheet(workbook, title, headers, rows):
    from openpyxl.styles import Alignment, Font, PatternFill
    sheet = workbook.active if workbook.active.title == "Sheet" else workbook.create_sheet()
    sheet.title = title[:31]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="343B56")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for row in rows:
        sheet.append([str(value) if isinstance(value, (dict, list, tuple)) else value for value in row])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.sheet_view.showGridLines = False
    for column in sheet.columns:
        letter = column[0].column_letter
        width = min(60, max(14, max((len(str(cell.value or "")) for cell in column), default=12) + 2))
        sheet.column_dimensions[letter].width = width
        for cell in column[1:]:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    return sheet


def project_exports(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    return render(request, "actions/project_exports.html", {
        "selected_project": project,
        "snapshots": JiraExportSnapshot.objects.filter(project=project),
    })


def project_export_download(request, project_id, export_type):
    from openpyxl import Workbook
    project = get_object_or_404(Project, pk=project_id)
    workbook = Workbook()
    if export_type == "planning":
        phases = ProjectPhase.objects.filter(project=project).select_related("lot", "planning").order_by("start_date", "id")
        milestones = ProjectMilestone.objects.filter(project=project).select_related("lot", "planning").order_by("due_date", "id")
        records = [(p.start_date, ["Phase", p.lot.name, p.planning.name, p.name, p.start_date, p.end_date, p.estimated_start_date, p.estimated_end_date, p.status]) for p in phases]
        records += [(m.due_date, ["Jalon", m.lot.name, m.planning.name, m.name, m.due_date, m.due_date, m.estimated_due_date, m.estimated_due_date, m.status]) for m in milestones]
        records.sort(key=lambda row: (row[0], row[1][0], row[1][3]))
        _export_sheet(workbook, "Phases et jalons", ["Type", "Lot", "Planning", "Nom", "Date cible début / échéance", "Date cible fin", "Date estimée début / échéance", "Date estimée fin", "Statut"], [r[1] for r in records])
    elif export_type == "deliverables":
        objects = Deliverable.objects.filter(lot__project=project).select_related("lot").order_by("lot__name", "name")
        fields = [f for f in Deliverable._meta.concrete_fields]
        headers = [f.verbose_name.title() for f in fields]
        rows = [[(obj.lot.name if f.name == "lot" else getattr(obj, f.attname)) for f in fields] for obj in objects]
        _export_sheet(workbook, "Livrables", headers, rows)
    else:
        model_map = {"risks": (Risk, Risk.objects.filter(project=project)), "rida": (Entry, Entry.objects.filter(project=project)), "todo": (TodoTask, TodoTask.objects.filter(project=project))}
        if export_type not in model_map:
            return HttpResponse(status=404)
        model, objects = model_map[export_type]
        fields = list(model._meta.concrete_fields)
        headers = [f.verbose_name.title() for f in fields]
        rows = []
        for obj in objects.order_by("pk"):
            row = [getattr(obj, f.attname) for f in fields]
            if model is Entry:
                row.append(", ".join(obj.risks.order_by("reference").values_list("reference", flat=True)))
            rows.append(row)
        if model is Entry:
            headers.append("Risques associés")
        _export_sheet(workbook, {"risks": "Risques", "rida": "RIDA", "todo": "ToDo"}[export_type], headers, rows)
    return _project_export_response(workbook, f"{export_type}-{slugify(project.name) or 'projet'}")


def project_snapshot_export(request, project_id, snapshot_id):
    from openpyxl import Workbook
    project = get_object_or_404(Project, pk=project_id)
    snapshot = get_object_or_404(JiraExportSnapshot, pk=snapshot_id, project=project)
    data = snapshot.data or {}
    workbook = Workbook()
    groups = data.get("result_groups", [])
    _export_sheet(workbook, "Par issue", ["Clé", "Résumé", "Labels", "Réel (j)", "Original (j)", "Reste (j)", "Atterrissage (j)", "Delta (j)"], [[g.get("key", ""), g.get("summary", ""), ", ".join(g.get("labels") or []), g.get("actual_days", 0), g.get("original_estimate_days", 0), g.get("remaining_estimate_days", 0), g.get("landing_days", 0), g.get("delta_days", 0)] for g in groups])
    labels = {}
    sold = data.get("label_sold_days", {})
    for group in groups:
        for label in group.get("labels") or ["Sans label"]:
            row = labels.setdefault(label, [label, sold.get(label, ""), 0, 0, 0, 0, 0])
            for i, key in enumerate(("original_estimate_days", "actual_days", "remaining_estimate_days", "landing_days", "delta_days"), 2):
                row[i] += group.get(key, 0)
    for row in labels.values():
        row.append(row[5] - float(row[1]) if row[1] not in ("", None) else None)
    _export_sheet(workbook, "Par label", ["Label", "Vendu (j)", "Original (j)", "Réel (j)", "Reste (j)", "Atterrissage (j)", "Delta original (j)", "Delta vendu (j)"], labels.values())
    return _project_export_response(workbook, f"snapshot-{slugify(snapshot.name) or snapshot.pk}")


def create_project(request):
    form = ProjectForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        project = form.save()
        messages.success(request, f"Projet « {project.name} » créé.")
        return redirect("project_home", project_id=project.pk)
    return render(request, "actions/project_form.html", {"form": form, "title": "Nouveau projet", "cancel_url": "/"})


@require_POST
def create_client(request):
    form = ClientForm(request.POST)
    if not form.is_valid():
        name = request.POST.get("name", "").strip()
        existing = Client.objects.filter(name__iexact=name).first() if name else None
        if existing:
            return JsonResponse({"id": existing.pk, "name": existing.name})
        return JsonResponse({"error": "Saisissez un nom de client valide."}, status=400)
    client = form.save(commit=False)
    client.name = client.name.strip()
    existing = Client.objects.filter(name__iexact=client.name).first()
    if existing:
        client = existing
    else:
        client.save()
    return JsonResponse({"id": client.pk, "name": client.name})


def edit_project(request, project_id):
    project = get_object_or_404(Project, pk=project_id)
    form = ProjectForm(request.POST or None, instance=project)
    if request.method == "POST" and form.is_valid():
        project = form.save()
        messages.success(request, "Nom du projet mis à jour.")
        return redirect("project_home", project_id=project.pk)
    return render(request, "actions/project_form.html", {
        "form": form,
        "title": "Modifier le projet",
        "selected_project": project,
        "cancel_url": f"/projet/{project.pk}/",
    })


def create_entry(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    initial = {"project": selected_project.pk, "created_at": timezone.localdate()}
    linked_risk_id = request.GET.get("risk")
    if linked_risk_id:
        linked_risk = get_object_or_404(Risk, pk=linked_risk_id, project=selected_project)
        initial.update({"kind": Entry.Kind.ACTION, "risks": [linked_risk.pk]})
    form = EntryForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        entry = form.save()
        messages.success(request, f"Entrée {entry.reference} créée.")
        return redirect("edit_entry", pk=entry.pk)
    project = project_for_id(form["project"].value()) or selected_project
    return render(request, "actions/entry_form.html", {"form": form, "title": "Nouvelle entrée", "selected_project": project, "active_module": "rida", "is_entry_create": True, "back_url": f"/projet/{project.pk}/rida/"})


@require_POST
def close_entry(request, pk):
    entry = get_object_or_404(Entry, pk=pk, kind=Entry.Kind.ACTION)
    if entry.status == Entry.Status.DONE:
        messages.info(request, f"L’action {entry.reference} est déjà clôturée.")
        return redirect("edit_entry", pk=entry.pk)
    text = request.POST.get("close_comment", "").strip()
    if not text:
        messages.error(request, "Ajoutez un commentaire pour clôturer l’action.")
        return redirect("edit_entry", pk=entry.pk)
    today = timezone.localdate()
    entry.status = Entry.Status.DONE
    entry.closed_at = today
    with transaction.atomic():
        entry.save()
        Comment.objects.create(entry=entry, date=today, text=text)
    messages.success(request, f"Action {entry.reference} clôturée.")
    return redirect("edit_entry", pk=entry.pk)


def edit_entry(request, pk):
    entry = get_object_or_404(Entry.objects.prefetch_related("comments"), pk=pk)
    form = EntryForm(request.POST or None, instance=entry)
    comment_form = CommentForm()
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Modifications enregistrées.")
        return redirect("edit_entry", pk=entry.pk)
    return render(request, "actions/entry_form.html", {"form": form, "entry": entry, "comment_form": comment_form, "title": entry.reference, "selected_project": entry.project, "active_module": "rida", "back_url": f"/projet/{entry.project_id}/rida/"})


@require_POST
def delete_entry(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    reference = entry.reference
    project_id = entry.project_id
    entry.delete()
    messages.success(request, f"Entrée {reference} supprimée.")
    return redirect("rida_index", project_id=project_id)


@require_POST
def add_comment(request, pk):
    entry = get_object_or_404(Entry, pk=pk)
    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.entry = entry
        comment.date = timezone.localdate()
        comment.save()
        messages.success(request, "Commentaire ajouté.")
    return redirect("edit_entry", pk=pk)


@require_POST
def delete_comment(request, pk):
    comment = get_object_or_404(Comment, pk=pk)
    entry_id = comment.entry_id
    comment.delete()
    return redirect("edit_entry", pk=entry_id)


