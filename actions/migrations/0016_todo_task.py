import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0015_useful_link_project_optional")]

    operations = [
        migrations.CreateModel(
            name="TodoTask",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=240, verbose_name="Tâche")),
                ("status", models.CharField(choices=[("starting", "A démarrer"), ("doing", "En Cours"), ("done", "Terminé")], default="starting", max_length=12, verbose_name="Statut")),
                ("planned_date", models.DateField(verbose_name="Date prévue")),
                ("completed_at", models.DateField(blank=True, editable=False, null=True, verbose_name="Terminée le")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Créée le")),
                ("project", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="todo_tasks", to="actions.project", verbose_name="Projet")),
            ],
            options={
                "verbose_name": "tâche ToDo",
                "verbose_name_plural": "tâches ToDo",
                "ordering": ["planned_date", "-id"],
            },
        ),
    ]
