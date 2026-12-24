from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0046_tracking_tables")]
    operations = [
        migrations.AddField(
            model_name="trackingtable",
            name="show_responsible",
            field=models.BooleanField(default=False, verbose_name="Responsable"),
        ),
        migrations.AddField(
            model_name="trackingitem",
            name="responsible",
            field=models.CharField(blank=True, max_length=180, verbose_name="Responsable"),
        ),
    ]
