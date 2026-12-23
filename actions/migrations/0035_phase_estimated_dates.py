from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0034_flashreportplanninglots")]

    operations = [
        migrations.AddField(
            model_name="projectphase",
            name="estimated_start_date",
            field=models.DateField(blank=True, null=True, verbose_name="Début estimé"),
        ),
        migrations.AddField(
            model_name="projectphase",
            name="estimated_end_date",
            field=models.DateField(blank=True, null=True, verbose_name="Fin estimée"),
        ),
    ]
