from io import BytesIO
from datetime import date, datetime, timedelta, timezone as datetime_timezone
from html import unescape
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import strip_tags
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .forms import ClientForm, CommentForm, EntryForm, FlashReportForm, MeetingForm, ProjectForm, RiskCommentForm, RiskForm, TodoCommentForm, TodoTaskForm, UsefulLinkForm
from .models import Client, Comment, Entry, FlashReport, JiraExportSnapshot, JiraFilter, JiraParticipantCoefficient, Meeting, Project, Risk, RiskComment, RiskHistory, TodoTask, UsefulLink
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
        if action == "export":
            request.session.pop("jira_export_pending", None)
            selected_filter_id = request.POST.get("filter_pk", "")
            saved_filter = get_object_or_404(JiraFilter, project=project, pk=selected_filter_id)
            selected_filter_name = saved_filter.name
            try:
                result_groups = fetch_filter_worklogs(saved_filter.filter_id)
            except JiraExportError as exc:
                messages.error(request, str(exc))
    if request.method == "GET" and request.GET.get("snapshot_id"):
        selected_snapshot = get_object_or_404(JiraExportSnapshot, pk=request.GET["snapshot_id"], project=project)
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
    return render(request, "actions/todo_index.html", {
        "active_module": "todo",
        "tasks": tasks,
        "todo_form": TodoTaskForm(initial={"planned_date": timezone.localdate(), "project": filtered_project}),
        "status_filter": status_filter,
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
        "entries": entries, "query": query, "selected_status": status, "selected_kind": kind,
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


def meeting_index(request, project_id):
    selected_project = get_object_or_404(Project, pk=project_id)
    meetings = selected_project.meetings.annotate(
        todo_count=Count("todo_tasks", distinct=True),
        rida_count=Count("rida_items", distinct=True),
    )
    return render(request, "actions/meeting_index.html", {
        "selected_project": selected_project,
        "active_module": "meetings",
        "meetings": meetings,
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
    form = FlashReportForm(request.POST or None, initial={
        "report_date": today,
        "title": f"Flash report du {today.strftime('%d/%m/%Y')}",
    })
    if request.method == "POST" and form.is_valid():
        report = form.save(commit=False)
        report.project = selected_project
        report.save()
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
    form = FlashReportForm(request.POST or None, instance=report)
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


def export_flash_report_pdf(request, pk):
    import unicodedata
    from html import escape
    from html.parser import HTMLParser

    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    report = get_object_or_404(FlashReport.objects.select_related("project"), pk=pk)
    project = report.project
    risks = list(project.risks.prefetch_related("comments").all())
    remediation_actions = list(
        project.entries.filter(kind=Entry.Kind.ACTION, risks__project=project)
        .distinct().prefetch_related("risks").order_by("due_date", "reference")
    )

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
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ReportTitle", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=19, leading=23, textColor=colors.HexColor("#252a31"), alignment=0, spaceAfter=5))
    styles.add(ParagraphStyle(name="SectionHeading", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=colors.HexColor("#4f46b8"), spaceBefore=13, spaceAfter=6, keepWithNext=True))
    styles.add(ParagraphStyle(name="FieldHeading", parent=styles["Heading3"], fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=colors.HexColor("#334155"), spaceBefore=5, spaceAfter=2, keepWithNext=True))
    styles.add(ParagraphStyle(name="ReportBody", parent=styles["BodyText"], fontName="Helvetica", fontSize=8.5, leading=12, textColor=colors.HexColor("#334155"), spaceAfter=3))
    styles.add(ParagraphStyle(name="TableText", parent=styles["BodyText"], fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=colors.HexColor("#334155")))
    styles.add(ParagraphStyle(name="TableHeader", parent=styles["TableText"], fontName="Helvetica-Bold", textColor=colors.white, alignment=0))
    styles.add(ParagraphStyle(name="MatrixCell", parent=styles["TableText"], alignment=TA_CENTER, fontName="Helvetica-Bold"))

    def para(value, style="ReportBody"):
        return Paragraph(escape(safe_text(value)), styles[style])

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

    story = [
        Paragraph(escape(safe_text(report.title)), styles["ReportTitle"]),
        para(project.name, "ReportBody"),
        Spacer(1, 4),
    ]
    weather_labels = {"soleil": "Soleil", "nuage": "Nuage", "pluie": "Pluie", "orage": "Orage"}
    trend_labels = {"improving": "Amélioration", "stable": "Stable", "degrading": "Dégradation"}
    metadata = [
        [para("Date", "FieldHeading"), para(report.report_date.strftime("%d/%m/%Y"))],
        [para("Météo globale", "FieldHeading"), para(weather_labels.get(report.weather, report.weather))],
        [para("Tendance", "FieldHeading"), para(trend_labels.get(report.trend, report.trend))],
    ]
    metadata_table = Table(metadata, colWidths=[35 * mm, usable_width - 35 * mm], hAlign="LEFT")
    metadata_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#e2e8f0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([metadata_table, Paragraph("Synthèse globale", styles["SectionHeading"])])
    global_fields = [
        ("Messages clés", report.key_messages), ("Points d’attention", report.points_attention),
    ]
    project_fields = [
        ("Planning", report.planning), ("Scope", report.scope), ("Budget", report.budget),
        ("Qualité", report.quality), ("Risques", report.risks_summary), ("Équipe", report.team),
        ("Relation Client", report.client_relation), ("Décisions", report.decisions),
    ]
    for label, value in global_fields:
        story.extend([Paragraph(escape(label), styles["FieldHeading"]), Paragraph(rich_text(value), styles["ReportBody"])])
    story.append(Paragraph("Indicateurs clés du projet", styles["SectionHeading"]))
    for label, value in project_fields:
        story.extend([Paragraph(escape(label), styles["FieldHeading"]), Paragraph(rich_text(value), styles["ReportBody"])])

    story.append(Paragraph("Matrice des risques", styles["SectionHeading"]))
    impact_levels = [Risk.Impact.CRITICAL, Risk.Impact.HIGH, Risk.Impact.MODERATE, Risk.Impact.LOW]
    probability_levels = [Risk.Probability.LOW, Risk.Probability.MODERATE, Risk.Probability.HIGH, Risk.Probability.CRITICAL]
    impact_rank = {level: index for index, level in enumerate(impact_levels)}
    probability_rank = {level: index for index, level in enumerate(probability_levels)}
    tone_colors = {
        "emerald": colors.HexColor("#d1fae5"), "amber": colors.HexColor("#fef3c7"),
        "orange": colors.HexColor("#ffedd5"), "rose": colors.HexColor("#ffe4e6"),
    }
    matrix_data = [[para("Impact / Probabilité", "TableHeader")] + [para(safe_text(level), "TableHeader") for level in probability_levels]]
    matrix_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#5b3ab3")),
        ("BACKGROUND", (0, 1), (0, -1), colors.HexColor("#f1f5f9")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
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

    def report_table(title, headers, rows, col_widths, empty_text):
        story.append(Paragraph(title, styles["SectionHeading"]))
        data = [[Paragraph(escape(safe_text(label)), styles["TableHeader"]) for label in headers]]
        data.extend(rows)
        if not rows:
            data.append([Paragraph(escape(safe_text(empty_text)), styles["TableText"])] + [""] * (len(headers) - 1))
        table = Table(data, colWidths=col_widths, repeatRows=1, hAlign="LEFT")
        table_style = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#5b3ab3")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]
        if not rows:
            table_style.append(("SPAN", (0, 1), (-1, 1)))
        table.setStyle(TableStyle(table_style))
        story.append(table)

    risk_rows = []
    for risk in risks:
        last_comment = next(iter(risk.comments.all()), None)
        comment_text = f"{last_comment.date:%d/%m/%Y} · {last_comment.text}" if last_comment else "—"
        risk_rows.append([
            para(risk.reference, "TableText"), para(risk.title, "TableText"),
            para(risk.probability, "TableText"), para(risk.impact, "TableText"),
            para(risk.opened_at.strftime("%d/%m/%Y"), "TableText"), para(risk.trend, "TableText"),
            para(risk.updated_on.strftime("%d/%m/%Y") if risk.updated_on else "—", "TableText"),
            para(comment_text, "TableText"),
        ])
    risk_widths = [15, 58, 28, 24, 23, 30, 27, usable_width / mm - 205]
    report_table(
        "Liste détaillée des risques",
        ["Réf.", "Risque", "Probabilité", "Impact", "Ouvert le", "Tendance", "Mis à jour", "Dernier commentaire"],
        risk_rows, [width * mm for width in risk_widths], "Aucun risque enregistré pour ce projet.",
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


