from django.db import migrations, models


def mark_rich_text_slots(apps, schema_editor):
    Slide = apps.get_model("actions", "PresentationSlide")
    Slide.objects.filter(content_type="", text_content__gt="").update(content_type="text")
    Slide.objects.filter(second_content_type="", second_text_content__gt="").update(second_content_type="text")


class Migration(migrations.Migration):
    dependencies = [("actions", "0042_presentation_slide_layout_columns")]

    operations = [
        migrations.AlterField(
            model_name="presentationslide",
            name="content_type",
            field=models.CharField(blank=True, choices=[("", "Aucun contenu projet"), ("text", "Texte riche"), ("planning", "Planning"), ("jira", "Consolidation snapshot Jira"), ("risk_matrix", "Matrice des risques"), ("risks", "Liste des risques"), ("rida", "RIDA"), ("deliverables", "Livrables")], max_length=20, verbose_name="Contenu projet"),
        ),
        migrations.AlterField(
            model_name="presentationslide",
            name="second_content_type",
            field=models.CharField(blank=True, choices=[("", "Aucun contenu projet"), ("text", "Texte riche"), ("planning", "Planning"), ("jira", "Consolidation snapshot Jira"), ("risk_matrix", "Matrice des risques"), ("risks", "Liste des risques"), ("rida", "RIDA"), ("deliverables", "Livrables")], max_length=20, verbose_name="Contenu projet, colonne 2"),
        ),
        migrations.RunPython(mark_rich_text_slots, migrations.RunPython.noop),
    ]
