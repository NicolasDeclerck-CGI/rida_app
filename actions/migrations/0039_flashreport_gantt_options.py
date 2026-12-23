from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0038_planning_item_colors")]

    operations = [
        migrations.AddField(
            model_name="flashreport",
            name="planning_gantt_color_mode",
            field=models.CharField(
                choices=[("progress", "Avancement"), ("custom", "Couleurs personnalisées")],
                default="progress",
                max_length=10,
                verbose_name="Couleurs du Gantt de planning",
            ),
        ),
        migrations.AddField(
            model_name="flashreport",
            name="planning_gantt_date_mode",
            field=models.CharField(
                choices=[("current", "Cible et estimé"), ("target", "Uniquement la cible"), ("estimated", "Uniquement l’estimé")],
                default="current",
                max_length=10,
                verbose_name="Dates du Gantt de planning",
            ),
        ),
    ]
