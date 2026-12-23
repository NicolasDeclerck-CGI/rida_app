from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0037_multiple_project_plannings")]

    operations = [
        migrations.AddField(
            model_name="projectphase",
            name="color",
            field=models.CharField(default="#6366f1", max_length=7, verbose_name="Couleur personnalisée"),
        ),
        migrations.AddField(
            model_name="projectmilestone",
            name="color",
            field=models.CharField(default="#f59e0b", max_length=7, verbose_name="Couleur personnalisée"),
        ),
    ]
