from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("actions", "0030_entry_priority")]

    operations = [
        migrations.CreateModel(
            name="DeliverableLot",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180, verbose_name="Nom du lot")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="deliverable_lots", to="actions.project", verbose_name="Projet")),
            ],
            options={"ordering": ["name", "id"], "verbose_name": "lot de livrables", "verbose_name_plural": "lots de livrables"},
        ),
        migrations.CreateModel(
            name="Deliverable",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=240, verbose_name="Nom")),
                ("validation_target_date", models.DateField(blank=True, null=True, verbose_name="Validation cible")),
                ("validation_estimated_date", models.DateField(blank=True, null=True, verbose_name="Validation estimée")),
                ("validation_actual_date", models.DateField(blank=True, null=True, verbose_name="Validation réelle")),
                ("delivery_target_date", models.DateField(blank=True, null=True, verbose_name="Livraison cible")),
                ("delivery_estimated_date", models.DateField(blank=True, null=True, verbose_name="Livraison estimée")),
                ("delivery_actual_date", models.DateField(blank=True, null=True, verbose_name="Livraison réelle")),
                ("status", models.CharField(choices=[("starting", "A démarrer"), ("doing", "En cours"), ("validation", "En validation"), ("validated", "Validé")], default="starting", max_length=12, verbose_name="Statut")),
                ("lot", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="deliverables", to="actions.deliverablelot", verbose_name="Lot")),
            ],
            options={"ordering": ["name", "id"], "verbose_name": "livrable", "verbose_name_plural": "livrables"},
        ),
    ]
