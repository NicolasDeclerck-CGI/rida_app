import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0007_rename_equest_project")]

    operations = [
        migrations.CreateModel(
            name="FlashReport",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=200, verbose_name="Titre")),
                ("report_date", models.DateField(default=django.utils.timezone.localdate, verbose_name="Date")),
                ("weather", models.CharField(choices=[("soleil", "☀️ Soleil"), ("nuage", "☁️ Nuage"), ("pluie", "🌧️ Pluie"), ("orage", "⛈️ Orage")], default="soleil", max_length=12, verbose_name="Météo globale")),
                ("trend", models.CharField(choices=[("improving", "⌃ Amélioration"), ("stable", "— Stable"), ("degrading", "⌄ Dégradation")], default="stable", max_length=12, verbose_name="Tendance")),
                ("key_messages", models.TextField(blank=True, verbose_name="Messages clés")),
                ("points_attention", models.TextField(blank=True, verbose_name="Points d’attention")),
                ("steering", models.TextField(blank=True, verbose_name="Pilotage")),
                ("planning", models.TextField(blank=True, verbose_name="Planning")),
                ("scope", models.TextField(blank=True, verbose_name="Scope")),
                ("budget", models.TextField(blank=True, verbose_name="Budget")),
                ("quality", models.TextField(blank=True, verbose_name="Qualité")),
                ("risks_summary", models.TextField(blank=True, verbose_name="Risques")),
                ("team", models.TextField(blank=True, verbose_name="Équipe")),
                ("client_relation", models.TextField(blank=True, verbose_name="Relation Client")),
                ("decisions", models.TextField(blank=True, verbose_name="Décisions")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="flash_reports", to="actions.project", verbose_name="Projet")),
            ],
            options={
                "verbose_name": "flash report",
                "verbose_name_plural": "flash reports",
                "ordering": ["-report_date", "-id"],
            },
        ),
    ]
