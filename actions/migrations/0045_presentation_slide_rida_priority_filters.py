from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0044_presentation_slide_rida_filters")]

    operations = [
        migrations.AddField(
            model_name="presentationslide",
            name="rida_priority_filter",
            field=models.CharField(
                blank=True,
                choices=[("", "Toutes les priorités"), ("Critique", "Critique"), ("Haute", "Haute"), ("Faible", "Faible")],
                default="",
                max_length=10,
                verbose_name="Priorité des actions RIDA",
            ),
        ),
        migrations.AddField(
            model_name="presentationslide",
            name="second_rida_priority_filter",
            field=models.CharField(
                blank=True,
                choices=[("", "Toutes les priorités"), ("Critique", "Critique"), ("Haute", "Haute"), ("Faible", "Faible")],
                default="",
                max_length=10,
                verbose_name="Priorité des actions RIDA, colonne 2",
            ),
        ),
    ]
