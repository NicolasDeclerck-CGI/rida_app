from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0009_riskhistory")]

    operations = [
        migrations.AlterField(
            model_name="risk",
            name="updated_on",
            field=models.DateField(blank=True, editable=False, null=True, verbose_name="Date de mise à jour"),
        ),
    ]
