from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("actions", "0040_presentation"),
    ]

    operations = [
        migrations.AddField(
            model_name="presentationslide",
            name="planning_gantt_color_mode",
            field=models.CharField(choices=[("progress", "Avancement"), ("custom", "Couleurs personnalisées")], default="progress", max_length=10, verbose_name="Couleurs du Gantt"),
        ),
        migrations.AddField(
            model_name="presentationslide",
            name="planning_gantt_date_mode",
            field=models.CharField(choices=[("current", "Cible et estimé"), ("target", "Uniquement la cible"), ("estimated", "Uniquement l’estimé")], default="current", max_length=10, verbose_name="Dates du Gantt"),
        ),
    ]
