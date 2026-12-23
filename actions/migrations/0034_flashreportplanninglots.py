from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("actions", "0033_shared_project_lots"),
    ]

    operations = [
        migrations.AddField(
            model_name="flashreport",
            name="planning_lots",
            field=models.ManyToManyField(
                blank=True,
                related_name="flash_reports",
                to="actions.projectlot",
                verbose_name="Lots de planning affichés",
            ),
        ),
    ]
