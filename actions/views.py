from io import BytesIO
from email.message import EmailMessage
from email.policy import SMTP
from datetime import date, datetime, timedelta, timezone as datetime_timezone
from html import escape, unescape
import json
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Case, Count, IntegerField, OuterRef, Q, Subquery, When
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

from .forms import ClientForm, CommentForm, DeliverableCreateForm, DeliverableDeliveryForm, DeliverableForm, ProjectLotForm, ProjectPlanForm, EntryForm, FlashReportForm, MeetingForm, ProjectForm, ProjectMilestoneForm, ProjectPhaseForm, RiskCommentForm, RiskForm, TodoCommentForm, TodoTaskForm, UsefulLinkForm
from .models import Client, Comment, Deliverable, ProjectLot, ProjectPlan, Entry, FlashReport, JiraExportSnapshot, JiraFilter, JiraParticipantCoefficient, Meeting, Project, ProjectMilestone, ProjectPhase, Risk, RiskComment, RiskHistory, TodoTask, UsefulLink
from .jira import JiraExportError, fetch_filter_worklogs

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
    open_todo_tasks = TodoTask.objects.exclude(status=TodoTask.Status.DONE).select_related("project").order_by("project__name", "planned_date", "id")
    upcoming_meetings = Meeting.objects.filter(meeting_date__gte=today).select_related("project").order_by("meeting_date", "meeting_time", "name", "id")
    home_week_days, home_week_end = home_meeting_week(upcoming_meetings, today)
    context = {
        "projects": projects,
        "due_actions": due_actions,
        "todo_tasks": open_todo_tasks[:10],
        "todo_task_count": open_todo_tasks.count(),
        "home_week_days": home_week_days,
        "upcoming_meetings": upcoming_meetings.filter(meeting_date__gt=home_week_end),
        "range_expanded": expanded,
        "week_start": week_start,
        "period_end": end_date,
        "title": "Vue d’ensemble",
    }
    return render(request, "actions/dashboard.html", context)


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
        "meeting_count": selected_project.meetings.count(),
        "home_week_days": home_week_days,
        "upcoming_meetings": upcoming_meetings.filter(meeting_date__gt=home_week_end),
        "useful_link_count": selected_project.useful_links.count(),
        "useful_links": selected_project.useful_links.all(),
        "project_todo_tasks": selected_project.todo_tasks.exclude(status=TodoTask.Status.DONE).order_by("planned_date", "id"),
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


