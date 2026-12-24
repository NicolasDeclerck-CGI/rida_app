from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("actions", "0039_flashreport_gantt_options"),
    ]

    operations = [
        migrations.CreateModel(
            name="Presentation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200, verbose_name="Titre")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Créée le")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Modifiée le")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="presentations", to="actions.project", verbose_name="Projet")),
            ],
            options={"verbose_name": "présentation", "verbose_name_plural": "présentations", "ordering": ["-updated_at", "-id"]},
        ),
        migrations.CreateModel(
            name="PresentationSlide",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("order", models.PositiveIntegerField(default=1, verbose_name="Ordre")),
                ("title", models.CharField(blank=True, max_length=200, verbose_name="Titre du slide")),
                ("content_type", models.CharField(blank=True, choices=[("", "Aucun contenu projet"), ("planning", "Planning"), ("jira", "Consolidation snapshot Jira"), ("risk_matrix", "Matrice des risques"), ("risks", "Liste des risques"), ("rida", "RIDA"), ("deliverables", "Livrables")], max_length=20, verbose_name="Contenu projet")),
                ("text_content", models.TextField(blank=True, verbose_name="Texte riche")),
                ("jira_consolidation", models.CharField(choices=[("parent", "Par issue parente"), ("label", "Par label")], default="parent", max_length=10, verbose_name="Consolidation Jira")),
                ("jira_snapshot", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="presentation_slides", to="actions.jiraexportsnapshot")),
                ("planning", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="presentation_slides", to="actions.projectplan")),
                ("presentation", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="slides", to="actions.presentation")),
            ],
            options={"ordering": ["order", "id"]},
        ),
    ]
