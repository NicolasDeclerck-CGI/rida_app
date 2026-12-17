import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Entry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference", models.CharField(blank=True, max_length=12, unique=True, verbose_name="Référence")),
                ("theme", models.CharField(blank=True, max_length=120, verbose_name="Thématique")),
                ("kind", models.CharField(choices=[("Action", "Action"), ("Décision", "Décision"), ("Information", "Information")], default="Action", max_length=20, verbose_name="Type")),
                ("measure", models.TextField(verbose_name="Mesure à prendre / contenu")),
                ("owner", models.CharField(blank=True, max_length=120, verbose_name="Responsable")),
                ("created_at", models.DateField(blank=True, null=True, verbose_name="Créé le")),
                ("due_date", models.DateField(blank=True, null=True, verbose_name="Échéance")),
                ("status", models.CharField(blank=True, choices=[("À faire", "À faire"), ("En cours", "En cours"), ("Terminé", "Terminé")], default="À faire", max_length=20, verbose_name="Statut")),
                ("closed_at", models.DateField(blank=True, null=True, verbose_name="Fermé le")),
            ],
            options={"verbose_name": "entrée", "verbose_name_plural": "entrées", "ordering": ["-created_at", "reference"]},
        ),
        migrations.CreateModel(
            name="Comment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date", models.DateField(blank=True, null=True, verbose_name="Date")),
                ("text", models.TextField(verbose_name="Commentaire")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("entry", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="comments", to="actions.entry")),
            ],
            options={"ordering": ["created_at", "id"]},
        ),
    ]
