import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0020_meeting")]

    operations = [
        migrations.AlterField(
            model_name="meeting",
            name="project",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="meetings", to="actions.project", verbose_name="Projet"),
        ),
    ]
