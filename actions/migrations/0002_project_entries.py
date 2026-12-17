from django.db import migrations, models
import django.db.models.deletion


DEFAULT_PROJECT_NAME = "Suivi RIDA SHE eQuest V2 Lot 1"


def attach_existing_entries(apps, schema_editor):
    Project = apps.get_model("actions", "Project")
    Entry = apps.get_model("actions", "Entry")
    project, _ = Project.objects.using(schema_editor.connection.alias).get_or_create(name=DEFAULT_PROJECT_NAME)
    Entry.objects.using(schema_editor.connection.alias).filter(project__isnull=True).update(project_id=project.pk)


class Migration(migrations.Migration):
    dependencies = [("actions", "0001_initial")]

    operations = [
        migrations.CreateModel(
            name="Project",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180, unique=True, verbose_name="Nom du projet")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Créé le")),
            ],
            options={"verbose_name": "projet", "verbose_name_plural": "projets", "ordering": ["name"]},
        ),
        migrations.AddField(
            model_name="entry", name="project",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="entries", to="actions.project", verbose_name="Projet"),
        ),
        migrations.RunPython(attach_existing_entries, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="entry", name="project",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="entries", to="actions.project", verbose_name="Projet"),
        ),
        migrations.AlterField(
            model_name="entry", name="reference",
            field=models.CharField(blank=True, max_length=12, verbose_name="Référence"),
        ),
        migrations.AddConstraint(
            model_name="entry",
            constraint=models.UniqueConstraint(fields=("project", "reference"), name="unique_entry_reference_per_project"),
        ),
    ]
