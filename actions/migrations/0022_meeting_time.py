from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0021_meeting_project_optional")]

    operations = [
        migrations.AddField(
            model_name="meeting",
            name="meeting_time",
            field=models.TimeField(blank=True, null=True, verbose_name="Heure"),
        ),
    ]
