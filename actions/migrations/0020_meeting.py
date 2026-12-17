import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0019_remove_flashreport_steering")]

    operations = [
        migrations.CreateModel(
            name="Meeting",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=200, verbose_name="Nom du meeting")),
                ("meeting_date", models.DateField(default=django.utils.timezone.localdate, verbose_name="Date")),
                ("notes", models.TextField(blank=True, verbose_name="Notes")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="meetings", to="actions.project", verbose_name="Projet")),
                ("rida_items", models.ManyToManyField(blank=True, related_name="meetings", to="actions.entry", verbose_name="Éléments RIDA associés")),
                ("todo_tasks", models.ManyToManyField(blank=True, related_name="meetings", to="actions.todotask", verbose_name="ToDo associées")),
            ],
            options={
                "verbose_name": "meeting",
                "verbose_name_plural": "meetings",
                "ordering": ["-meeting_date", "-id"],
            },
        ),
    ]
