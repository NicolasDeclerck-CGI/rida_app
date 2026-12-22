import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("actions", "0028_project_planning"),
    ]

    operations = [
        migrations.AddField(
            model_name="flashreport",
            name="created_at",
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now, verbose_name="Créé le"),
            preserve_default=False,
        ),
    ]
