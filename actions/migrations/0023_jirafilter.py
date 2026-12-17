from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("actions", "0022_meeting_time")]

    operations = [
        migrations.CreateModel(
            name="JiraFilter",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180, verbose_name="Nom du filtre")),
                ("filter_id", models.CharField(max_length=40, verbose_name="ID du filtre Jira")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="jira_filters", to="actions.project", verbose_name="Projet")),
            ],
            options={
                "verbose_name": "filtre Jira",
                "verbose_name_plural": "filtres Jira",
                "ordering": ["name"],
            },
        ),
        migrations.AddConstraint(
            model_name="jirafilter",
            constraint=models.UniqueConstraint(fields=("project", "filter_id"), name="unique_jira_filter_per_project"),
        ),
    ]
