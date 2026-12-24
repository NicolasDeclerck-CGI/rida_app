from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0047_tracking_item_responsible")]
    operations = [
        migrations.AddField(
            model_name="trackingtable",
            name="show_theme",
            field=models.BooleanField(default=False, verbose_name="Thème"),
        ),
        migrations.AddField(
            model_name="trackingtable",
            name="column_order",
            field=models.JSONField(blank=True, default=list, verbose_name="Ordre des colonnes"),
        ),
        migrations.AddField(
            model_name="trackingitem",
            name="theme",
            field=models.CharField(blank=True, max_length=180, verbose_name="Thème"),
        ),
    ]
