from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0011_riskhistory_is_hidden")]

    operations = [
        migrations.AddField(
            model_name="project",
            name="project_code",
            field=models.CharField(blank=True, max_length=50, verbose_name="Code projet"),
        ),
        migrations.AddField(
            model_name="project",
            name="project_manager",
            field=models.CharField(blank=True, max_length=150, verbose_name="Chef de projet"),
        ),
        migrations.AddField(
            model_name="project",
            name="project_director",
            field=models.CharField(blank=True, max_length=150, verbose_name="Directeur de projet"),
        ),
    ]
