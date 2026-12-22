from django.db import migrations, models


def mark_previous_validated_as_delivered(apps, schema_editor):
    Deliverable = apps.get_model("actions", "Deliverable")
    Deliverable.objects.filter(status="validated").update(status="delivered")


class Migration(migrations.Migration):
    dependencies = [("actions", "0031_deliverables")]

    operations = [
        migrations.RunPython(mark_previous_validated_as_delivered, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="deliverable",
            name="status",
            field=models.CharField(
                choices=[("starting", "A démarrer"), ("doing", "En cours"), ("validation", "En validation"), ("delivered", "Livré")],
                default="starting",
                max_length=12,
                verbose_name="Statut",
            ),
        ),
    ]
