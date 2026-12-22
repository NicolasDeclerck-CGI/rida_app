from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("actions", "0029_flashreport_created_at")]

    operations = [
        migrations.AddField(
            model_name="entry",
            name="priority",
            field=models.CharField(
                choices=[("Critique", "Critique"), ("Haute", "Haute"), ("Faible", "Faible")],
                default="Faible",
                max_length=10,
                verbose_name="Priorité",
            ),
        ),
    ]
