import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0002_project_entries")]

    operations = [
        migrations.CreateModel(
            name="Risk",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference", models.CharField(blank=True, max_length=12, verbose_name="Référence")),
                ("title", models.CharField(max_length=240, verbose_name="Titre")),
                ("impact", models.CharField(choices=[("Critique", "Critique"), ("Fort", "Fort"), ("Modéré", "Modéré"), ("Faible", "Faible")], max_length=12, verbose_name="Niveau d’impact")),
                ("probability", models.CharField(choices=[("Critique", "Critique"), ("Forte", "Forte"), ("Modérée", "Modérée"), ("Faible", "Faible")], max_length=12, verbose_name="Probabilité")),
                ("opened_at", models.DateField(default=django.utils.timezone.localdate, verbose_name="Date d’ouverture")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="risks", to="actions.project", verbose_name="Projet")),
            ],
            options={"verbose_name": "risque", "verbose_name_plural": "risques", "ordering": ["reference"]},
        ),
        migrations.CreateModel(
            name="RiskComment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date", models.DateField(default=django.utils.timezone.localdate, verbose_name="Date")),
                ("text", models.TextField(verbose_name="Commentaire")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("risk", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="comments", to="actions.risk")),
            ],
            options={"verbose_name": "commentaire de risque", "verbose_name_plural": "commentaires de risque", "ordering": ["-created_at", "-id"]},
        ),
        migrations.AddConstraint(
            model_name="risk",
            constraint=models.UniqueConstraint(fields=("project", "reference"), name="unique_risk_reference_per_project"),
        ),
    ]
