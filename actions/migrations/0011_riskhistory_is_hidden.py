from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0010_risk_updated_on_readonly")]

    operations = [
        migrations.AddField(
            model_name="riskhistory",
            name="is_hidden",
            field=models.BooleanField(default=False, verbose_name="Masqué"),
        ),
    ]
