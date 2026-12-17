import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0008_flashreport")]

    operations = [
        migrations.CreateModel(
            name="RiskHistory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("field_name", models.CharField(choices=[("impact", "Impact"), ("probability", "Probabilité"), ("trend", "Tendance")], max_length=20, verbose_name="Champ")),
                ("old_value", models.CharField(max_length=40, verbose_name="Ancienne valeur")),
                ("new_value", models.CharField(max_length=40, verbose_name="Nouvelle valeur")),
                ("changed_at", models.DateTimeField(auto_now_add=True, verbose_name="Modifié le")),
                ("risk", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="history", to="actions.risk")),
            ],
            options={
                "verbose_name": "modification du risque",
                "verbose_name_plural": "historique du risque",
                "ordering": ["-changed_at", "-id"],
            },
        ),
    ]
