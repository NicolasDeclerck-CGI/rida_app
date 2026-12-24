from django import forms
from django.core.validators import URLValidator
from django.core.exceptions import ValidationError
from django.db.models import Q
import re
from .models import Client, Comment, Deliverable, ProjectLot, ProjectPlan, Entry, FlashReport, JiraExportSnapshot, Meeting, Project, ProjectMilestone, ProjectPhase, Presentation, PresentationSlide, Risk, RiskComment, TodoComment, TodoTask, UsefulLink, TrackingTable, TrackingItem, TrackingItemComment
from .richtext import sanitize_rich_text


class EntryForm(forms.ModelForm):
    class Meta:
        model = Entry
        fields = ["project", "theme", "kind", "measure", "owner", "priority", "status", "created_at", "due_date", "closed_at", "risks"]
        widgets = {
            "measure": forms.Textarea(attrs={"rows": 4}),
            "created_at": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "due_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "closed_at": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "risks": forms.SelectMultiple(attrs={"size": 5}),
        }
        labels = {"created_at": "Créé le", "due_date": "Échéance", "closed_at": "Fermé le"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "field"
        self.fields["measure"].required = True
        self.fields["status"].required = True
        self.fields["priority"].required = False
        self.fields["priority"].choices = [("", "—")] + list(Entry.Priority.choices)
        self.fields["project"].queryset = Project.objects.all()
        self.fields["project"].empty_label = "Choisir un projet"
        self.fields["project"].widget.attrs["class"] = "field"
        project_id = self.data.get("project") if self.is_bound else self.initial.get("project") or getattr(self.instance, "project_id", None)
        risk_queryset = Risk.objects.all()
        self.fields["risks"].queryset = risk_queryset.filter(project_id=project_id) if project_id else risk_queryset.none()
        self.fields["risks"].help_text = "Sélectionnez un ou plusieurs risques de ce projet."

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("kind") != Entry.Kind.ACTION and cleaned_data.get("risks"):
            self.add_error("risks", "Seules les actions peuvent être associées à des risques.")
        return cleaned_data


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = ["name", "project_code", "client", "project_manager", "project_director"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "field", "placeholder": "Ex. Migration CRM"}),
            "project_code": forms.TextInput(attrs={"class": "field", "placeholder": "Code du projet"}),
            "client": forms.Select(attrs={"class": "field"}),
            "project_manager": forms.TextInput(attrs={"class": "field", "placeholder": "Nom du chef de projet"}),
            "project_director": forms.TextInput(attrs={"class": "field", "placeholder": "Nom du directeur de projet"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["client"].queryset = Client.objects.all()
        self.fields["client"].required = False


class ProjectPhaseForm(forms.ModelForm):
    class Meta:
        model = ProjectPhase
        fields = ["name", "start_date", "end_date", "estimated_start_date", "estimated_end_date", "status", "color"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "field", "placeholder": "Nom de la phase"}),
            "start_date": forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
            "estimated_start_date": forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
            "estimated_end_date": forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
            "status": forms.Select(attrs={"class": "field"}),
            "color": forms.TextInput(attrs={"type": "color", "class": "h-5 w-5 shrink-0 cursor-pointer rounded border border-slate-200 bg-white p-0", "title": "Choisir une couleur ou saisir son code hexadécimal", "aria-label": "Couleur personnalisée"}),
        }

    def clean(self):
        data = super().clean()
        if data.get("start_date") and data.get("end_date") and data["end_date"] < data["start_date"]:
            self.add_error("end_date", "La fin doit être égale ou postérieure au début.")
        if data.get("estimated_start_date") and data.get("estimated_end_date") and data["estimated_end_date"] < data["estimated_start_date"]:
            self.add_error("estimated_end_date", "La fin estimée doit être égale ou postérieure au début estimé.")
        if bool(data.get("estimated_start_date")) != bool(data.get("estimated_end_date")):
            self.add_error("estimated_end_date" if data.get("estimated_start_date") else "estimated_start_date", "Saisissez les deux dates estimées.")
        return data

    def clean_color(self):
        value = self.cleaned_data["color"]
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValidationError("Saisissez une couleur au format hexadécimal #RRGGBB.")
        return value


class ProjectMilestoneForm(forms.ModelForm):
    class Meta:
        model = ProjectMilestone
        fields = ["name", "due_date", "estimated_due_date", "status", "color"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "field", "placeholder": "Nom du jalon"}),
            "due_date": forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
            "estimated_due_date": forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
            "status": forms.Select(attrs={"class": "field"}),
            "color": forms.TextInput(attrs={"type": "color", "class": "h-5 w-5 shrink-0 cursor-pointer rounded border border-slate-200 bg-white p-0", "title": "Choisir une couleur ou saisir son code hexadécimal", "aria-label": "Couleur personnalisée"}),
        }

    def clean_color(self):
        value = self.cleaned_data["color"]
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValidationError("Saisissez une couleur au format hexadécimal #RRGGBB.")
        return value


class ProjectLotForm(forms.ModelForm):
    class Meta:
        model = ProjectLot
        fields = ["name"]
        widgets = {"name": forms.TextInput(attrs={"class": "field", "placeholder": "Nom du lot"})}


class ProjectPlanForm(forms.ModelForm):
    class Meta:
        model = ProjectPlan
        fields = ["name"]
        widgets = {"name": forms.TextInput(attrs={"class": "field planning-name-input", "placeholder": "Nom du planning"})}


class DeliverableForm(forms.ModelForm):
    class Meta:
        model = Deliverable
        fields = ["name", "validation_target_date", "validation_estimated_date", "delivery_target_date", "delivery_estimated_date", "status"]
        widgets = {field: forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d") for field in ["validation_target_date", "validation_estimated_date", "delivery_target_date", "delivery_estimated_date"]}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "field"
        if self.instance.status != Deliverable.Status.DELIVERED:
            self.fields["status"].choices = [choice for choice in self.fields["status"].choices if choice[0] != Deliverable.Status.DELIVERED]


class DeliverableDeliveryForm(forms.Form):
    delivery_actual_date = forms.DateField(
        label="Date de livraison réelle",
        widget=forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
    )


class DeliverableCreateForm(forms.ModelForm):
    class Meta:
        model = Deliverable
        fields = ["name", "validation_target_date", "delivery_target_date"]
        widgets = {field: forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d") for field in ["validation_target_date", "delivery_target_date"]}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "field"


class ClientForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = ["name"]


class UsefulLinkForm(forms.ModelForm):
    class Meta:
        model = UsefulLink
        fields = ["name", "url", "description"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "field", "placeholder": "Ex. Documentation projet"}),
            "url": forms.URLInput(attrs={"class": "field", "placeholder": "https://…"}),
            "description": forms.Textarea(attrs={"class": "field", "rows": 4, "placeholder": "À quoi sert ce lien ?"}),
        }

    def clean_url(self):
        url = self.cleaned_data["url"]
        if not url.lower().startswith(("http://", "https://")):
            raise forms.ValidationError("Le lien doit commencer par http:// ou https://.")
        try:
            URLValidator(schemes=["http", "https"])(url)
        except ValidationError as error:
            raise forms.ValidationError("Saisissez une adresse web commençant par http:// ou https://.") from error
        return url


class TodoTaskForm(forms.ModelForm):
    class Meta:
        model = TodoTask
        fields = ["title", "project", "status", "planned_date", "is_recurring", "recurrence_frequency", "custom_interval_days"]
        widgets = {
            "title": forms.TextInput(attrs={"class": "field", "placeholder": "Nouvelle tâche"}),
            "project": forms.Select(attrs={"class": "field"}),
            "status": forms.Select(attrs={"class": "field"}),
            "planned_date": forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
            "is_recurring": forms.CheckboxInput(attrs={"class": "h-4 w-4 rounded border-slate-300 text-accent focus:ring-accent", "data-recurring-toggle": "true"}),
            "recurrence_frequency": forms.Select(attrs={"class": "field", "data-recurrence-frequency": "true", "style": "width:auto;min-width:11rem"}),
            "custom_interval_days": forms.NumberInput(attrs={"class": "field", "min": "1", "placeholder": "Nombre de jours", "style": "width:8rem"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["project"].queryset = Project.objects.all()
        self.fields["project"].required = False
        self.fields["project"].empty_label = "Transverse · aucun projet"
        self.fields["recurrence_frequency"].choices = [
            ("", "Choisir une fréquence"),
            *[(value, label) for value, label in TodoTask.Frequency.choices],
        ]
        self.fields["planned_date"].input_formats = ["%Y-%m-%d"]

    def clean(self):
        cleaned_data = super().clean()
        recurring = cleaned_data.get("is_recurring")
        frequency = cleaned_data.get("recurrence_frequency")
        interval = cleaned_data.get("custom_interval_days")
        if recurring and not frequency:
            self.add_error("recurrence_frequency", "Choisissez une fréquence.")
        if recurring and frequency == TodoTask.Frequency.CUSTOM and not interval:
            self.add_error("custom_interval_days", "Indiquez le nombre de jours entre deux tâches.")
        if interval is not None and interval < 1:
            self.add_error("custom_interval_days", "L’intervalle doit être d’au moins un jour.")
        if not recurring:
            cleaned_data["recurrence_frequency"] = ""
            cleaned_data["custom_interval_days"] = None
        elif frequency != TodoTask.Frequency.CUSTOM:
            cleaned_data["custom_interval_days"] = None
        return cleaned_data


class TodoCommentForm(forms.ModelForm):
    class Meta:
        model = TodoComment
        fields = ["text"]
        widgets = {"text": forms.Textarea(attrs={"class": "field", "rows": 3, "placeholder": "Écrire un commentaire…"})}


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["text"]
        widgets = {"text": forms.Textarea(attrs={"rows": 2, "placeholder": "Ajouter un commentaire…", "class": "field"})}


class RiskForm(forms.ModelForm):
    class Meta:
        model = Risk
        fields = ["title", "impact", "probability", "opened_at", "trend"]
        widgets = {
            "opened_at": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "field"


class RiskCommentForm(forms.ModelForm):
    class Meta:
        model = RiskComment
        fields = ["text"]
        widgets = {"text": forms.Textarea(attrs={"rows": 3, "placeholder": "Ajouter un commentaire…", "class": "field"})}


class FlashReportForm(forms.ModelForm):
    class Meta:
        model = FlashReport
        fields = [
            "title", "report_date", "weather", "trend", "jira_snapshots", "planning_plans", "planning_gantt_color_mode", "planning_gantt_date_mode", "jira_consolidation", "key_messages", "points_attention",
            "planning", "scope", "budget", "quality", "risks_summary", "team",
            "client_relation", "decisions",
        ]
        widgets = {
            "report_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            **{name: forms.Textarea(attrs={"rows": 5, "data-rich-source": "true"}) for name in FlashReport.RICH_TEXT_FIELDS},
        }

    def __init__(self, *args, **kwargs):
        project = kwargs.pop("project", None)
        super().__init__(*args, **kwargs)
        project = project or getattr(self.instance, "project", None)
        self.fields["jira_snapshots"].queryset = project.jira_snapshots.all() if project else JiraExportSnapshot.objects.none()
        self.fields["jira_snapshots"].widget.attrs.update({"size": 6})
        self.fields["planning_plans"].queryset = ProjectPlan.objects.filter(lot__project=project).select_related("lot") if project else ProjectPlan.objects.none()
        self.fields["planning_plans"].widget = forms.CheckboxSelectMultiple(choices=self.fields["planning_plans"].choices)
        for field in self.fields.values():
            field.widget.attrs["class"] = "field"
        self.fields["planning_plans"].widget.attrs["class"] = "h-4 w-4 rounded border-slate-300 text-indigo-600"

    def clean(self):
        cleaned_data = super().clean()
        for field_name in FlashReport.RICH_TEXT_FIELDS:
            if field_name in cleaned_data:
                cleaned_data[field_name] = sanitize_rich_text(cleaned_data[field_name])
        return cleaned_data


class PresentationForm(forms.ModelForm):
    class Meta:
        model = Presentation
        fields = ["project", "title"]
        widgets = {"project": forms.Select(attrs={"class": "field"}), "title": forms.TextInput(attrs={"class": "field", "placeholder": "Ex. Comité de pilotage"})}


class PresentationSlideForm(forms.ModelForm):
    class Meta:
        model = PresentationSlide
        fields = ["title", "layout", "content_type", "planning", "tracking_table", "jira_snapshot", "jira_consolidation", "rida_kind_filter", "rida_priority_filter", "planning_gantt_color_mode", "planning_gantt_date_mode", "text_content", "second_content_type", "second_planning", "second_tracking_table", "second_jira_snapshot", "second_jira_consolidation", "second_rida_kind_filter", "second_rida_priority_filter", "second_text_content"]
        widgets = {
            "title": forms.TextInput(attrs={"class": "field", "placeholder": "Titre du slide"}),
            "layout": forms.Select(attrs={"class": "field", "data-slide-layout": "true"}),
            "content_type": forms.Select(attrs={"class": "field", "data-slide-content": "true"}),
            "planning": forms.Select(attrs={"class": "field"}),
            "tracking_table": forms.Select(attrs={"class": "field"}),
            "jira_snapshot": forms.Select(attrs={"class": "field"}),
            "jira_consolidation": forms.Select(attrs={"class": "field"}),
            "rida_kind_filter": forms.Select(attrs={"class": "field"}),
            "rida_priority_filter": forms.Select(attrs={"class": "field"}),
            "planning_gantt_color_mode": forms.Select(attrs={"class": "field"}),
            "planning_gantt_date_mode": forms.Select(attrs={"class": "field"}),
            "text_content": forms.Textarea(attrs={"class": "field", "rows": 5, "data-rich-source": "true", "placeholder": "Ajouter du texte, des listes ou des liens…"}),
            "second_content_type": forms.Select(attrs={"class": "field", "data-slide-content": "true", "data-slot": "second"}),
            "second_planning": forms.Select(attrs={"class": "field"}),
            "second_tracking_table": forms.Select(attrs={"class": "field"}),
            "second_jira_snapshot": forms.Select(attrs={"class": "field"}),
            "second_jira_consolidation": forms.Select(attrs={"class": "field"}),
            "second_rida_kind_filter": forms.Select(attrs={"class": "field"}),
            "second_rida_priority_filter": forms.Select(attrs={"class": "field"}),
            "second_text_content": forms.Textarea(attrs={"class": "field", "rows": 5, "data-rich-source": "true", "placeholder": "Ajouter du texte, des listes ou des liens…"}),
        }

    def __init__(self, *args, **kwargs):
        presentation = kwargs.pop("presentation")
        super().__init__(*args, **kwargs)
        self.fields["planning"].queryset = ProjectPlan.objects.filter(lot__project=presentation.project).select_related("lot")
        self.fields["tracking_table"].queryset = TrackingTable.objects.filter(project=presentation.project)
        self.fields["second_tracking_table"].queryset = TrackingTable.objects.filter(project=presentation.project)
        self.fields["second_planning"].queryset = ProjectPlan.objects.filter(lot__project=presentation.project).select_related("lot")
        self.fields["jira_snapshot"].queryset = presentation.project.jira_snapshots.all()
        self.fields["second_jira_snapshot"].queryset = presentation.project.jira_snapshots.all()
        self.fields["planning"].required = False
        self.fields["tracking_table"].required = False
        self.fields["second_tracking_table"].required = False
        self.fields["jira_snapshot"].required = False
        self.fields["second_planning"].required = False
        self.fields["second_jira_snapshot"].required = False

    def clean(self):
        data = super().clean()
        if data.get("content_type") == PresentationSlide.ContentType.PLANNING and not data.get("planning"):
            self.add_error("planning", "Choisissez le planning à afficher.")
        if data.get("content_type") == PresentationSlide.ContentType.TRACKING_TABLE and not data.get("tracking_table"):
            self.add_error("tracking_table", "Choisissez le tableau de suivi à afficher.")
        if data.get("content_type") == PresentationSlide.ContentType.JIRA and not data.get("jira_snapshot"):
            self.add_error("jira_snapshot", "Choisissez le snapshot Jira à afficher.")
        if data.get("content_type") != PresentationSlide.ContentType.PLANNING:
            data["planning"] = None
        if data.get("content_type") != PresentationSlide.ContentType.TRACKING_TABLE:
            data["tracking_table"] = None
        if data.get("content_type") != PresentationSlide.ContentType.JIRA:
            data["jira_snapshot"] = None
        if data.get("content_type") != PresentationSlide.ContentType.RIDA:
            data["rida_kind_filter"] = ""
            data["rida_priority_filter"] = ""
        elif data.get("rida_kind_filter") not in ("", Entry.Kind.ACTION):
            data["rida_priority_filter"] = ""
        if data.get("content_type") != PresentationSlide.ContentType.TEXT:
            data["text_content"] = ""
        if data.get("layout") == PresentationSlide.Layout.TWO_COLUMNS:
            if data.get("second_content_type") == PresentationSlide.ContentType.PLANNING and not data.get("second_planning"):
                self.add_error("second_planning", "Choisissez le planning à afficher.")
            if data.get("second_content_type") == PresentationSlide.ContentType.TRACKING_TABLE and not data.get("second_tracking_table"):
                self.add_error("second_tracking_table", "Choisissez le tableau de suivi à afficher.")
            if data.get("second_content_type") == PresentationSlide.ContentType.JIRA and not data.get("second_jira_snapshot"):
                self.add_error("second_jira_snapshot", "Choisissez le snapshot Jira à afficher.")
        else:
            data["second_content_type"] = ""
            data["second_planning"] = None
            data["second_tracking_table"] = None
            data["second_jira_snapshot"] = None
            data["second_rida_kind_filter"] = ""
            data["second_rida_priority_filter"] = ""
            data["second_text_content"] = ""
        if data.get("second_content_type") != PresentationSlide.ContentType.PLANNING:
            data["second_planning"] = None
        if data.get("second_content_type") != PresentationSlide.ContentType.TRACKING_TABLE:
            data["second_tracking_table"] = None
        if data.get("second_content_type") != PresentationSlide.ContentType.JIRA:
            data["second_jira_snapshot"] = None
        if data.get("second_content_type") != PresentationSlide.ContentType.RIDA:
            data["second_rida_kind_filter"] = ""
            data["second_rida_priority_filter"] = ""
        elif data.get("second_rida_kind_filter") not in ("", Entry.Kind.ACTION):
            data["second_rida_priority_filter"] = ""
        if data.get("second_content_type") != PresentationSlide.ContentType.TEXT:
            data["second_text_content"] = ""
        if "text_content" in data:
            data["text_content"] = sanitize_rich_text(data["text_content"])
        if "second_text_content" in data:
            data["second_text_content"] = sanitize_rich_text(data["second_text_content"])
        return data


class MeetingForm(forms.ModelForm):
    class Meta:
        model = Meeting
        fields = ["name", "meeting_date", "meeting_time", "notes", "todo_tasks", "rida_items"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "field", "placeholder": "Ex. Comité de pilotage"}),
            "meeting_date": forms.DateInput(attrs={"class": "field", "type": "date"}, format="%Y-%m-%d"),
            "meeting_time": forms.TimeInput(attrs={"class": "field", "type": "time"}, format="%H:%M"),
            "notes": forms.Textarea(attrs={"class": "field", "rows": 8, "data-rich-source": "true"}),
            "todo_tasks": forms.SelectMultiple(attrs={"class": "field", "size": 7}),
            "rida_items": forms.SelectMultiple(attrs={"class": "field", "size": 7}),
        }

    def __init__(self, *args, **kwargs):
        project = kwargs.pop("project", None)
        super().__init__(*args, **kwargs)
        project = project or getattr(self.instance, "project", None)
        self.fields["meeting_date"].input_formats = ["%Y-%m-%d"]
        todo_queryset = TodoTask.objects.filter(project=project) if project else TodoTask.objects.all()
        todo_queryset = todo_queryset.exclude(status=TodoTask.Status.DONE)
        if self.instance.pk:
            todo_queryset = (TodoTask.objects.filter(project=project) if project else TodoTask.objects.all()).filter(
                ~Q(status=TodoTask.Status.DONE) | Q(pk__in=self.instance.todo_tasks.values("pk"))
            )
        self.fields["todo_tasks"].queryset = todo_queryset
        rida_queryset = Entry.objects.filter(kind=Entry.Kind.ACTION).exclude(status=Entry.Status.DONE)
        self.fields["rida_items"].queryset = rida_queryset.filter(project=project) if project else rida_queryset
        self.fields["todo_tasks"].required = False
        self.fields["rida_items"].required = False
        self.fields["todo_tasks"].help_text = "Sélectionnez les tâches ToDo de ce projet à associer au meeting."
        self.fields["rida_items"].help_text = "Sélectionnez les éléments RIDA de ce projet à associer au meeting."

    def clean_notes(self):
        return sanitize_rich_text(self.cleaned_data.get("notes", ""))


class TrackingTableForm(forms.ModelForm):
    class Meta:
        model = TrackingTable
        fields = ["name", "show_created_at", "show_updated_at", "show_status", "show_responsible", "show_theme", "show_detail", "show_due_date"]
        widgets = {"name": forms.TextInput(attrs={"class": "field"})}


class TrackingItemForm(forms.ModelForm):
    class Meta:
        model = TrackingItem
        fields = ["subject", "responsible", "theme", "status", "detail", "due_date"]
        widgets = {
            "subject": forms.TextInput(attrs={"class": "field"}),
            "responsible": forms.TextInput(attrs={"class": "field"}),
            "theme": forms.TextInput(attrs={"class": "field"}),
            "status": forms.Select(attrs={"class": "field"}),
            "detail": forms.Textarea(attrs={"class": "field", "rows": 4, "data-tracking-rich": "true"}),
            "due_date": forms.DateInput(attrs={"class": "field", "type": "date"}),
        }

    def __init__(self, *args, table, **kwargs):
        super().__init__(*args, **kwargs)
        for field in ("responsible", "theme", "status", "detail", "due_date"):
            if not getattr(table, {"responsible":"show_responsible", "theme":"show_theme", "status":"show_status", "detail":"show_detail", "due_date":"show_due_date"}[field]):
                self.fields.pop(field)


class TrackingItemCommentForm(forms.ModelForm):
    class Meta:
        model = TrackingItemComment
        fields = ["text"]
        widgets = {"text": forms.Textarea(attrs={"class": "field", "rows": 2})}
