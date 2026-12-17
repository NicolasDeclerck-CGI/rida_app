from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("actions", "0024_jiraparticipantcoefficient")]

    operations = [
        migrations.CreateModel(
            name="JiraExportSnapshot",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180, verbose_name="Nom du snapshot")),
                ("filter_id", models.CharField(max_length=40, verbose_name="ID du filtre Jira")),
                ("filter_name", models.CharField(max_length=180, verbose_name="Nom du filtre")),
                ("data", models.JSONField(verbose_name="Données exportées")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Créé le")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="jira_snapshots", to="actions.project", verbose_name="Projet")),
            ],
            options={
                "verbose_name": "snapshot d’export Jira",
                "verbose_name_plural": "snapshots d’export Jira",
                "ordering": ["-created_at", "-id"],
            },
        ),
    ]
