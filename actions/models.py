import calendar
from datetime import timedelta

from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone

from .richtext import sanitize_rich_text


class Client(models.Model):
    name = models.CharField("Client", max_length=180, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "client"
        verbose_name_plural = "clients"

    def __str__(self):
        return self.name


class UsefulLink(models.Model):
    project = models.ForeignKey("Project", on_delete=models.CASCADE, null=True, blank=True, related_name="useful_links", verbose_name="Projet")
    name = models.CharField("Nom", max_length=180)
    url = models.URLField("Lien", max_length=500)
    description = models.TextField("Description", blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "lien utile"
        verbose_name_plural = "liens utiles"

    def __str__(self):
        return self.name


class Project(models.Model):
    name = models.CharField("Nom du projet", max_length=180, unique=True)
    project_code = models.CharField("Code projet", max_length=50, blank=True)
    client = models.ForeignKey(Client, on_delete=models.SET_NULL, null=True, blank=True, related_name="projects", verbose_name="Client")
    project_manager = models.CharField("Chef de projet", max_length=150, blank=True)
    project_director = models.CharField("Directeur de projet", max_length=150, blank=True)
    created_at = models.DateTimeField("Créé le", auto_now_add=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "projet"
        verbose_name_plural = "projets"

    def __str__(self):
        return self.name


class TrackingTable(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="tracking_tables")
    name = models.CharField("Nom du tableau", max_length=180)
    show_created_at = models.BooleanField("Créé le", default=True)
    show_updated_at = models.BooleanField("Mis à jour le", default=True)
    show_status = models.BooleanField("Statut", default=False)
    show_responsible = models.BooleanField("Responsable", default=False)
    show_theme = models.BooleanField("Thème", default=False)
    show_detail = models.BooleanField("Détail", default=False)
    show_due_date = models.BooleanField("Échéance", default=False)
    column_order = models.JSONField("Ordre des colonnes", default=list, blank=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return self.name


class TrackingItem(models.Model):
    class Status(models.TextChoices):
        STARTING = "starting", "A débuter"
        DOING = "doing", "En cours"
        TO_VALIDATE = "to_validate", "A valider"
        DONE = "done", "Terminé"
        VALIDATED = "validated", "Validé"
        BLOCKED = "blocked", "Bloqué"

    table = models.ForeignKey(TrackingTable, on_delete=models.CASCADE, related_name="items")
    subject = models.CharField("Sujet", max_length=240)
    responsible = models.CharField("Responsable", max_length=180, blank=True)
    theme = models.CharField("Thème", max_length=180, blank=True)
    status = models.CharField("Statut", max_length=20, choices=Status.choices, blank=True)
    detail = models.TextField("Détail", blank=True)
    due_date = models.DateField("Échéance", null=True, blank=True)
    created_at = models.DateTimeField("Créé le", auto_now_add=True)
    updated_at = models.DateTimeField("Mis à jour le", auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]

    def save(self, *args, **kwargs):
        self.detail = sanitize_rich_text(self.detail)
        super().save(*args, **kwargs)


class TrackingItemComment(models.Model):
    item = models.ForeignKey(TrackingItem, on_delete=models.CASCADE, related_name="comments")
    text = models.TextField("Commentaire")
    created_at = models.DateTimeField("Ajouté le", auto_now_add=True)
    class Meta:
        ordering = ["created_at", "id"]


class JiraFilter(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="jira_filters", verbose_name="Projet")
    name = models.CharField("Nom du filtre", max_length=180)
    filter_id = models.CharField("ID du filtre Jira", max_length=40)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "filter_id"], name="unique_jira_filter_per_project")]
        verbose_name = "filtre Jira"
        verbose_name_plural = "filtres Jira"

    def __str__(self):
        return f"{self.name} ({self.filter_id})"


class JiraParticipantCoefficient(models.Model):
    participant_name = models.CharField("Participant Jira", max_length=180, unique=True)
    hours_per_day = models.DecimalField(
        "Heures par jour",
        max_digits=6,
        decimal_places=2,
        validators=[MinValueValidator(0.01)],
    )

    class Meta:
        ordering = ["participant_name"]
        verbose_name = "coefficient de conversion Jira"
        verbose_name_plural = "coefficients de conversion Jira"

    def __str__(self):
        return f"{self.participant_name} · {self.hours_per_day} h/j"


class JiraExportSnapshot(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="jira_snapshots", verbose_name="Projet")
    name = models.CharField("Nom du snapshot", max_length=180)
    filter_id = models.CharField("ID du filtre Jira", max_length=40)
    filter_name = models.CharField("Nom du filtre", max_length=180)
    data = models.JSONField("Données exportées")
    created_at = models.DateTimeField("Créé le", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "snapshot d’export Jira"
        verbose_name_plural = "snapshots d’export Jira"

    def __str__(self):
        return f"{self.name} · {self.project.name}"


class TodoTask(models.Model):
    class Status(models.TextChoices):
        STARTING = "starting", "A démarrer"
        DOING = "doing", "En Cours"
        DONE = "done", "Terminé"

    class Frequency(models.TextChoices):
        WEEKLY = "weekly", "Hebdomadaire"
        MONTHLY = "monthly", "Mensuelle"
        CUSTOM = "custom", "Tous les x jours"

    title = models.CharField("Tâche", max_length=240)
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="todo_tasks", verbose_name="Projet")
    status = models.CharField("Statut", max_length=12, choices=Status.choices, default=Status.STARTING)
    planned_date = models.DateField("Date prévue")
    is_recurring = models.BooleanField("Rendre périodique", default=False)
    recurrence_frequency = models.CharField("Fréquence", max_length=10, choices=Frequency.choices, blank=True)
    custom_interval_days = models.PositiveSmallIntegerField("Intervalle en jours", null=True, blank=True)
    completed_at = models.DateField("Terminée le", null=True, blank=True, editable=False)
    created_at = models.DateTimeField("Créée le", auto_now_add=True)
    recurrence_parent = models.OneToOneField("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="next_occurrence", editable=False)

    class Meta:
        ordering = ["planned_date", "-id"]
        verbose_name = "tâche ToDo"
        verbose_name_plural = "tâches ToDo"

    def save(self, *args, **kwargs):
        was_adding = self._state.adding
        previous_status = None
        if self.pk and not was_adding:
            previous_status = type(self).objects.filter(pk=self.pk).values_list("status", flat=True).first()
        previous_completed_at = self.completed_at
        if self.status == self.Status.DONE:
            if self.completed_at is None:
                self.completed_at = timezone.localdate()
        else:
            self.completed_at = None
        if kwargs.get("update_fields") is not None and previous_completed_at != self.completed_at:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"completed_at"}
        super().save(*args, **kwargs)
        if previous_status and previous_status != self.Status.DONE and self.status == self.Status.DONE:
            self.create_next_occurrence()

    def create_next_occurrence(self):
        if not self.is_recurring or not self.completed_at:
            return None
        next_date = self.completed_at
        if self.recurrence_frequency == self.Frequency.WEEKLY:
            next_date += timedelta(days=7)
        elif self.recurrence_frequency == self.Frequency.MONTHLY:
            month_index = next_date.year * 12 + next_date.month
            year, month = divmod(month_index, 12)
            month += 1
            next_date = next_date.replace(year=year, month=month, day=min(next_date.day, calendar.monthrange(year, month)[1]))
        elif self.recurrence_frequency == self.Frequency.CUSTOM and self.custom_interval_days:
            next_date += timedelta(days=self.custom_interval_days)
        else:
            return None
        occurrence, _created = type(self).objects.get_or_create(
            recurrence_parent=self,
            defaults={
                "title": self.title,
                "project": self.project,
                "status": self.Status.STARTING,
                "planned_date": next_date,
                "is_recurring": True,
                "recurrence_frequency": self.recurrence_frequency,
                "custom_interval_days": self.custom_interval_days,
            },
        )
        return occurrence

    def __str__(self):
        return self.title


class TodoComment(models.Model):
    task = models.ForeignKey(TodoTask, on_delete=models.CASCADE, related_name="comments", verbose_name="Tâche")
    text = models.TextField("Commentaire")
    created_at = models.DateTimeField("Ajouté le", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "commentaire ToDo"
        verbose_name_plural = "commentaires ToDo"

    def __str__(self):
        return f"Commentaire sur {self.task.title}"


class Entry(models.Model):
    class Kind(models.TextChoices):
        ACTION = "Action", "Action"
        DECISION = "Décision", "Décision"
        INFORMATION = "Information", "Information"

    class Status(models.TextChoices):
        TODO = "À faire", "À faire"
        STARTING = "À démarrer", "À démarrer"
        DOING = "En cours", "En cours"
        DONE = "Terminé", "Terminé"

    class Priority(models.TextChoices):
        CRITICAL = "Critique", "Critique"
        HIGH = "Haute", "Haute"
        LOW = "Faible", "Faible"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="entries", verbose_name="Projet")
    reference = models.CharField("Référence", max_length=12, blank=True)
    theme = models.CharField("Thématique", max_length=120, blank=True)
    kind = models.CharField("Type", max_length=20, choices=Kind.choices, default=Kind.ACTION)
    measure = models.TextField("Mesure à prendre / contenu")
    owner = models.CharField("Responsable", max_length=120, blank=True)
    created_at = models.DateField("Créé le", null=True, blank=True)
    due_date = models.DateField("Échéance", null=True, blank=True)
    status = models.CharField("Statut", max_length=20, choices=Status.choices, blank=True, default=Status.TODO)
    priority = models.CharField("Priorité", max_length=10, choices=Priority.choices, default=Priority.LOW)
    closed_at = models.DateField("Fermé le", null=True, blank=True)
    risks = models.ManyToManyField("Risk", related_name="actions", blank=True, verbose_name="Risques associés")

    class Meta:
        ordering = ["-created_at", "reference"]
        verbose_name = "entrée"
        verbose_name_plural = "entrées"
        constraints = [models.UniqueConstraint(fields=["project", "reference"], name="unique_entry_reference_per_project")]

    def save(self, *args, **kwargs):
        if self.kind != self.Kind.ACTION:
            self.status = ""
            self.closed_at = None
            self.priority = ""
        else:
            if self._state.adding and self.created_at is None:
                self.created_at = timezone.localdate()
            if not self.status:
                self.status = self.Status.TODO
            if self.status == self.Status.DONE and not self.closed_at:
                self.closed_at = timezone.localdate()
            elif self.status != self.Status.DONE:
                self.closed_at = None
        if not self.reference:
            prefix = {self.Kind.ACTION: "A", self.Kind.DECISION: "D", self.Kind.INFORMATION: "I"}[self.kind]
            existing = Entry.objects.filter(project=self.project, reference__startswith=prefix).values_list("reference", flat=True)
            number = max((int(value[1:]) for value in existing if value[1:].isdigit()), default=0) + 1
            self.reference = f"{prefix}{number:03d}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.reference} · {self.measure[:60]}"


class Comment(models.Model):
    entry = models.ForeignKey(Entry, related_name="comments", on_delete=models.CASCADE)
    date = models.DateField("Date", null=True, blank=True)
    text = models.TextField("Commentaire")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"Commentaire sur {self.entry.reference}"


class Risk(models.Model):
    class Impact(models.TextChoices):
        CRITICAL = "Critique", "Critique"
        HIGH = "Fort", "Fort"
        MODERATE = "Modéré", "Modéré"
        LOW = "Faible", "Faible"

    class Probability(models.TextChoices):
        CRITICAL = "Critique", "Critique"
        HIGH = "Forte", "Forte"
        MODERATE = "Modérée", "Modérée"
        LOW = "Faible", "Faible"

    class Trend(models.TextChoices):
        IMPROVING = "Amélioration", "Amélioration"
        STABLE = "Stable", "Stable"
        DEGRADING = "Dégradation", "Dégradation"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="risks", verbose_name="Projet")
    reference = models.CharField("Référence", max_length=12, blank=True)
    title = models.CharField("Titre", max_length=240)
    impact = models.CharField("Niveau d’impact", max_length=12, choices=Impact.choices)
    probability = models.CharField("Probabilité", max_length=12, choices=Probability.choices)
    opened_at = models.DateField("Date d’ouverture", default=timezone.localdate)
    trend = models.CharField("Tendance", max_length=20, choices=Trend.choices, default=Trend.STABLE)
    updated_on = models.DateField("Date de mise à jour", null=True, blank=True, editable=False)

    class Meta:
        ordering = ["reference"]
        verbose_name = "risque"
        verbose_name_plural = "risques"
        constraints = [models.UniqueConstraint(fields=["project", "reference"], name="unique_risk_reference_per_project")]

    def save(self, *args, **kwargs):
        tracked_fields = ("impact", "probability", "trend")
        update_fields = ("title", "opened_at", "impact", "probability", "trend")
        using = kwargs.get("using") or self._state.db
        previous = None
        if self.pk and not self._state.adding:
            previous = Risk.objects.using(using).filter(pk=self.pk).values(*update_fields).first()
        persisted_fields = set(update_fields if kwargs.get("update_fields") is None else kwargs["update_fields"])
        changed = previous and any(
            field in persisted_fields and previous[field] != getattr(self, field)
            for field in update_fields
        )
        if self._state.adding and self.updated_on is None:
            self.updated_on = timezone.localdate()
        elif changed:
            self.updated_on = timezone.localdate()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"updated_on"}
        if not self.reference:
            existing = Risk.objects.filter(project=self.project, reference__startswith="R").values_list("reference", flat=True)
            number = max((int(value[1:]) for value in existing if value[1:].isdigit()), default=0) + 1
            self.reference = f"R{number:03d}"
        super().save(*args, **kwargs)
        if previous:
            for field_name in tracked_fields:
                if field_name not in persisted_fields:
                    continue
                old_value = previous[field_name]
                new_value = getattr(self, field_name)
                if old_value != new_value:
                    RiskHistory.objects.using(self._state.db).create(
                        risk=self,
                        field_name=field_name,
                        old_value=old_value,
                        new_value=new_value,
                    )

    def __str__(self):
        return f"{self.reference} · {self.title}"


class RiskComment(models.Model):
    risk = models.ForeignKey(Risk, related_name="comments", on_delete=models.CASCADE)
    date = models.DateField("Date", default=timezone.localdate)
    text = models.TextField("Commentaire")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        Risk.objects.using(self._state.db).filter(pk=self.risk_id).update(updated_on=timezone.localdate())

    def __str__(self):
        return f"Commentaire sur {self.risk.reference}"


class FlashReport(models.Model):
    class PlanningGanttColorMode(models.TextChoices):
        PROGRESS = "progress", "Avancement"
        CUSTOM = "custom", "Couleurs personnalisées"

    class PlanningGanttDateMode(models.TextChoices):
        CURRENT = "current", "Cible et estimé"
        TARGET = "target", "Uniquement la cible"
        ESTIMATED = "estimated", "Uniquement l’estimé"

    class JiraConsolidation(models.TextChoices):
        NONE = "none", "Aucune"
        PARENT = "parent", "Par issue parente"
        LABEL = "label", "Par label"
        BOTH = "both", "Par issue parente et par label"
    class Weather(models.TextChoices):
        SUN = "soleil", "☀️ Soleil"
        CLOUD = "nuage", "☁️ Nuage"
        RAIN = "pluie", "🌧️ Pluie"
        STORM = "orage", "⛈️ Orage"

    class Trend(models.TextChoices):
        IMPROVING = "improving", "⌃ Amélioration"
        STABLE = "stable", "— Stable"
        DEGRADING = "degrading", "⌄ Dégradation"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="flash_reports", verbose_name="Projet")
    created_at = models.DateTimeField("Créé le", auto_now_add=True)
    jira_snapshots = models.ManyToManyField("JiraExportSnapshot", blank=True, related_name="flash_reports", verbose_name="Snapshots Jira")
    planning_plans = models.ManyToManyField("ProjectPlan", blank=True, related_name="flash_reports", verbose_name="Plannings affichés")
    planning_gantt_color_mode = models.CharField("Couleurs du Gantt de planning", max_length=10, choices=PlanningGanttColorMode.choices, default=PlanningGanttColorMode.PROGRESS)
    planning_gantt_date_mode = models.CharField("Dates du Gantt de planning", max_length=10, choices=PlanningGanttDateMode.choices, default=PlanningGanttDateMode.CURRENT)
    jira_consolidation = models.CharField("Consolidation Jira affichée", max_length=10, choices=JiraConsolidation.choices, default=JiraConsolidation.NONE)
    title = models.CharField("Titre", max_length=200)
    report_date = models.DateField("Date", default=timezone.localdate)
    weather = models.CharField("Météo globale", max_length=12, choices=Weather.choices, default=Weather.SUN)
    trend = models.CharField("Tendance", max_length=12, choices=Trend.choices, default=Trend.STABLE)

    key_messages = models.TextField("Messages clés", blank=True)
    points_attention = models.TextField("Points d’attention", blank=True)

    planning = models.TextField("Planning", blank=True)
    scope = models.TextField("Scope", blank=True)
    budget = models.TextField("Budget", blank=True)
    quality = models.TextField("Qualité", blank=True)
    risks_summary = models.TextField("Risques", blank=True)
    team = models.TextField("Équipe", blank=True)
    client_relation = models.TextField("Relation Client", blank=True)
    decisions = models.TextField("Décisions", blank=True)

    RICH_TEXT_FIELDS = (
        "key_messages", "points_attention", "planning", "scope",
        "budget", "quality", "risks_summary", "team", "client_relation", "decisions",
    )

    class Meta:
        ordering = ["-report_date", "-id"]
        verbose_name = "flash report"
        verbose_name_plural = "flash reports"

    def save(self, *args, **kwargs):
        for field in self.RICH_TEXT_FIELDS:
            setattr(self, field, sanitize_rich_text(getattr(self, field)))
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class Presentation(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="presentations", verbose_name="Projet")
    title = models.CharField("Titre", max_length=200)
    created_at = models.DateTimeField("Créée le", auto_now_add=True)
    updated_at = models.DateTimeField("Modifiée le", auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        verbose_name = "présentation"
        verbose_name_plural = "présentations"

    def __str__(self):
        return self.title


class PresentationSlide(models.Model):
    class Layout(models.TextChoices):
        SINGLE = "single", "Un contenu"
        TWO_COLUMNS = "two_columns", "Deux colonnes"

    class JiraConsolidation(models.TextChoices):
        PARENT = "parent", "Par issue parente"
        LABEL = "label", "Par label"

    class RidaKindFilter(models.TextChoices):
        ALL = "", "Tous les types"
        ACTION = Entry.Kind.ACTION, "Action"
        INFORMATION = Entry.Kind.INFORMATION, "Information"
        DECISION = Entry.Kind.DECISION, "Décision"

    class RidaPriorityFilter(models.TextChoices):
        ALL = "", "Toutes les priorités"
        CRITICAL = Entry.Priority.CRITICAL, "Critique"
        HIGH = Entry.Priority.HIGH, "Haute"
        LOW = Entry.Priority.LOW, "Faible"

    class ContentType(models.TextChoices):
        NONE = "", "Aucun contenu projet"
        TEXT = "text", "Texte riche"
        PLANNING = "planning", "Planning"
        JIRA = "jira", "Consolidation snapshot Jira"
        RISK_MATRIX = "risk_matrix", "Matrice des risques"
        RISKS = "risks", "Liste des risques"
        RIDA = "rida", "RIDA"
        DELIVERABLES = "deliverables", "Livrables"
        TRACKING_TABLE = "tracking_table", "Tableau de suivi"

    presentation = models.ForeignKey(Presentation, on_delete=models.CASCADE, related_name="slides")
    order = models.PositiveIntegerField("Ordre", default=1)
    title = models.CharField("Titre du slide", max_length=200, blank=True)
    layout = models.CharField("Disposition", max_length=20, choices=Layout.choices, default=Layout.SINGLE)
    content_type = models.CharField("Contenu projet", max_length=20, choices=ContentType.choices, blank=True)
    planning = models.ForeignKey("ProjectPlan", on_delete=models.SET_NULL, null=True, blank=True, related_name="presentation_slides")
    tracking_table = models.ForeignKey(TrackingTable, on_delete=models.SET_NULL, null=True, blank=True, related_name="presentation_slides")
    jira_snapshot = models.ForeignKey(JiraExportSnapshot, on_delete=models.SET_NULL, null=True, blank=True, related_name="presentation_slides")
    jira_consolidation = models.CharField("Consolidation Jira", max_length=10, choices=JiraConsolidation.choices, default=JiraConsolidation.PARENT)
    rida_kind_filter = models.CharField("Type d’élément RIDA", max_length=20, choices=RidaKindFilter.choices, blank=True, default="")
    rida_priority_filter = models.CharField("Priorité des actions RIDA", max_length=10, choices=RidaPriorityFilter.choices, blank=True, default="")
    planning_gantt_color_mode = models.CharField("Couleurs du Gantt", max_length=10, choices=FlashReport.PlanningGanttColorMode.choices, default=FlashReport.PlanningGanttColorMode.PROGRESS)
    planning_gantt_date_mode = models.CharField("Dates du Gantt", max_length=10, choices=FlashReport.PlanningGanttDateMode.choices, default=FlashReport.PlanningGanttDateMode.CURRENT)
    text_content = models.TextField("Texte riche", blank=True)
    second_content_type = models.CharField("Contenu projet, colonne 2", max_length=20, choices=ContentType.choices, blank=True)
    second_planning = models.ForeignKey("ProjectPlan", on_delete=models.SET_NULL, null=True, blank=True, related_name="presentation_slides_second")
    second_tracking_table = models.ForeignKey(TrackingTable, on_delete=models.SET_NULL, null=True, blank=True, related_name="presentation_slides_second")
    second_jira_snapshot = models.ForeignKey(JiraExportSnapshot, on_delete=models.SET_NULL, null=True, blank=True, related_name="presentation_slides_second")
    second_jira_consolidation = models.CharField("Consolidation Jira, colonne 2", max_length=10, choices=JiraConsolidation.choices, default=JiraConsolidation.PARENT)
    second_rida_kind_filter = models.CharField("Type d’élément RIDA, colonne 2", max_length=20, choices=RidaKindFilter.choices, blank=True, default="")
    second_rida_priority_filter = models.CharField("Priorité des actions RIDA, colonne 2", max_length=10, choices=RidaPriorityFilter.choices, blank=True, default="")
    second_text_content = models.TextField("Texte riche, colonne 2", blank=True)

    class Meta:
        ordering = ["order", "id"]

    def save(self, *args, **kwargs):
        self.text_content = sanitize_rich_text(self.text_content)
        self.second_text_content = sanitize_rich_text(self.second_text_content)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title or f"Slide {self.order}"


class ProjectPhase(models.Model):
    class Status(models.TextChoices):
        STARTING = "starting", "A débuter"
        DOING = "doing", "En cours"
        DONE = "done", "Terminée"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="phases", verbose_name="Projet")
    lot = models.ForeignKey("ProjectLot", on_delete=models.CASCADE, related_name="phases", verbose_name="Lot")
    planning = models.ForeignKey("ProjectPlan", on_delete=models.CASCADE, related_name="phases", verbose_name="Planning")
    name = models.CharField("Nom", max_length=180)
    start_date = models.DateField("Date de début")
    end_date = models.DateField("Date de fin")
    estimated_start_date = models.DateField("Début estimé", null=True, blank=True)
    estimated_end_date = models.DateField("Fin estimée", null=True, blank=True)
    color = models.CharField("Couleur personnalisée", max_length=7, default="#6366f1")
    status = models.CharField("Statut", max_length=10, choices=Status.choices, default=Status.STARTING)

    class Meta:
        ordering = ["start_date", "id"]
        verbose_name = "phase"
        verbose_name_plural = "phases"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.estimated_start_date = self.estimated_start_date or self.start_date
            self.estimated_end_date = self.estimated_end_date or self.end_date
        super().save(*args, **kwargs)


class ProjectMilestone(models.Model):
    class Status(models.TextChoices):
        UPCOMING = "upcoming", "A venir"
        VALIDATED = "validated", "Validé"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="milestones", verbose_name="Projet")
    lot = models.ForeignKey("ProjectLot", on_delete=models.CASCADE, related_name="milestones", verbose_name="Lot")
    planning = models.ForeignKey("ProjectPlan", on_delete=models.CASCADE, related_name="milestones", verbose_name="Planning")
    name = models.CharField("Nom", max_length=180)
    due_date = models.DateField("Échéance")
    estimated_due_date = models.DateField("Échéance estimée", null=True, blank=True)
    color = models.CharField("Couleur personnalisée", max_length=7, default="#f59e0b")
    status = models.CharField("Statut", max_length=10, choices=Status.choices, default=Status.UPCOMING)

    class Meta:
        ordering = ["due_date", "id"]
        verbose_name = "jalon"
        verbose_name_plural = "jalons"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self._state.adding and self.estimated_due_date is None:
            self.estimated_due_date = self.due_date
        super().save(*args, **kwargs)

class ProjectLot(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="lots", verbose_name="Projet")
    name = models.CharField("Nom du lot", max_length=180)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "lot de projet"
        verbose_name_plural = "lots de projet"

    def __str__(self):
        return self.name


class ProjectPlan(models.Model):
    lot = models.ForeignKey(ProjectLot, on_delete=models.CASCADE, related_name="plannings", verbose_name="Lot")
    name = models.CharField("Nom du planning", max_length=180)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "planning"
        verbose_name_plural = "plannings"

    def __str__(self):
        return f"{self.lot.name} — {self.name}"


class Deliverable(models.Model):
    class Status(models.TextChoices):
        STARTING = "starting", "A démarrer"
        DOING = "doing", "En cours"
        VALIDATION = "validation", "En validation"
        DELIVERED = "delivered", "Livré"

    lot = models.ForeignKey(ProjectLot, on_delete=models.CASCADE, related_name="deliverables", verbose_name="Lot")
    name = models.CharField("Nom", max_length=240)
    validation_target_date = models.DateField("Validation cible", null=True, blank=True)
    validation_estimated_date = models.DateField("Validation estimée", null=True, blank=True)
    validation_actual_date = models.DateField("Validation réelle", null=True, blank=True)
    delivery_target_date = models.DateField("Livraison cible", null=True, blank=True)
    delivery_estimated_date = models.DateField("Livraison estimée", null=True, blank=True)
    delivery_actual_date = models.DateField("Livraison réelle", null=True, blank=True)
    status = models.CharField("Statut", max_length=12, choices=Status.choices, default=Status.STARTING)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "livrable"
        verbose_name_plural = "livrables"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.validation_estimated_date = self.validation_target_date
            self.delivery_estimated_date = self.delivery_target_date
        super().save(*args, **kwargs)


class Meeting(models.Model):
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="meetings", verbose_name="Projet")
    name = models.CharField("Nom du meeting", max_length=200)
    meeting_date = models.DateField("Date", default=timezone.localdate)
    meeting_time = models.TimeField("Heure", blank=True, null=True)
    notes = models.TextField("Notes", blank=True)
    todo_tasks = models.ManyToManyField(TodoTask, related_name="meetings", blank=True, verbose_name="ToDo associées")
    rida_items = models.ManyToManyField(Entry, related_name="meetings", blank=True, verbose_name="Éléments RIDA associés")

    class Meta:
        ordering = ["-meeting_date", "-id"]
        verbose_name = "meeting"
        verbose_name_plural = "meetings"

    def save(self, *args, **kwargs):
        self.notes = sanitize_rich_text(self.notes)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class RiskHistory(models.Model):
    class Field(models.TextChoices):
        IMPACT = "impact", "Impact"
        PROBABILITY = "probability", "Probabilité"
        TREND = "trend", "Tendance"

    risk = models.ForeignKey(Risk, related_name="history", on_delete=models.CASCADE)
    field_name = models.CharField("Champ", max_length=20, choices=Field.choices)
    old_value = models.CharField("Ancienne valeur", max_length=40)
    new_value = models.CharField("Nouvelle valeur", max_length=40)
    changed_at = models.DateTimeField("Modifié le", auto_now_add=True)
    is_hidden = models.BooleanField("Masqué", default=False)

    class Meta:
        ordering = ["-changed_at", "-id"]
        verbose_name = "modification du risque"
        verbose_name_plural = "historique du risque"

    def __str__(self):
        return f"{self.get_field_name_display()} · {self.changed_at:%Y-%m-%d %H:%M}"
