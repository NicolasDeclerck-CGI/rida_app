from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0004_risk_trend_and_sofinther_import")]

    operations = [
        migrations.AddField(
            model_name="entry",
            name="risks",
            field=models.ManyToManyField(blank=True, related_name="actions", to="actions.risk", verbose_name="Risques associés"),
        ),
    ]
