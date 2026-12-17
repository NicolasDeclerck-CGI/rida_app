import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0014_useful_link")]

    operations = [
        migrations.AlterField(
            model_name="usefullink",
            name="project",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name="useful_links", to="actions.project", verbose_name="Projet"),
        ),
    ]
