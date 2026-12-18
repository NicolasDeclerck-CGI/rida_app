from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("actions", "0027_flashreportmultijirasnapshots"),
    ]

    operations = [
        migrations.CreateModel(
            name="ProjectPhase",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180, verbose_name="Nom")),
                ("start_date", models.DateField(verbose_name="Date de début")),
                ("end_date", models.DateField(verbose_name="Date de fin")),
                ("status", models.CharField(choices=[("starting", "A débuter"), ("doing", "En cours"), ("done", "Terminée")], default="starting", max_length=10, verbose_name="Statut")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="phases", to="actions.project", verbose_name="Projet")),
            ],
            options={"ordering": ["start_date", "id"], "verbose_name": "phase", "verbose_name_plural": "phases"},
        ),
        migrations.CreateModel(
            name="ProjectMilestone",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180, verbose_name="Nom")),
                ("due_date", models.DateField(verbose_name="Échéance")),
                ("status", models.CharField(choices=[("upcoming", "A venir"), ("validated", "Validé")], default="upcoming", max_length=10, verbose_name="Statut")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="milestones", to="actions.project", verbose_name="Projet")),
            ],
            options={"ordering": ["due_date", "id"], "verbose_name": "jalon", "verbose_name_plural": "jalons"},
        ),
    ]
