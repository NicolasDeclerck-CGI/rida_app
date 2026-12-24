from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0048_tracking_table_theme_and_column_order")]
    operations = [
        migrations.AddField(
            model_name="trackingtable",
            name="show_created_at",
            field=models.BooleanField(default=True, verbose_name="Créé le"),
        ),
        migrations.AddField(
            model_name="trackingtable",
            name="show_updated_at",
            field=models.BooleanField(default=True, verbose_name="Mis à jour le"),
        ),
    ]
