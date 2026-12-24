from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("actions", "0043_presentation_slide_text_choice")]

    operations = [
        migrations.AddField(
            model_name="presentationslide",
            name="rida_kind_filter",
            field=models.CharField(
                blank=True,
                choices=[("", "Tous les types"), ("Action", "Action"), ("Information", "Information"), ("Décision", "Décision")],
                default="",
                max_length=20,
                verbose_name="Type d’élément RIDA",
            ),
        ),
        migrations.AddField(
            model_name="presentationslide",
            name="second_rida_kind_filter",
            field=models.CharField(
                blank=True,
                choices=[("", "Tous les types"), ("Action", "Action"), ("Information", "Information"), ("Décision", "Décision")],
                default="",
                max_length=20,
                verbose_name="Type d’élément RIDA, colonne 2",
            ),
        ),
    ]
