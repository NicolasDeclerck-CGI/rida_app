from django.db import migrations, models
import django.db.models.deletion


def preserve_existing_content(apps, schema_editor):
    Slide = apps.get_model("actions", "PresentationSlide")
    for slide in Slide.objects.exclude(text_content="").exclude(content_type=""):
        slide.layout = "two_columns"
        slide.second_text_content = slide.text_content
        slide.text_content = ""
        slide.save(update_fields=["layout", "second_text_content", "text_content"])


class Migration(migrations.Migration):
    dependencies = [("actions", "0041_presentationslide_gantt_options")]

    operations = [
        migrations.AddField(
            model_name="presentationslide",
            name="layout",
            field=models.CharField(choices=[("single", "Un contenu"), ("two_columns", "Deux colonnes")], default="single", max_length=20, verbose_name="Disposition"),
        ),
        migrations.AddField(
            model_name="presentationslide",
            name="second_content_type",
            field=models.CharField(blank=True, choices=[("", "Aucun contenu projet"), ("planning", "Planning"), ("jira", "Consolidation snapshot Jira"), ("risk_matrix", "Matrice des risques"), ("risks", "Liste des risques"), ("rida", "RIDA"), ("deliverables", "Livrables")], max_length=20, verbose_name="Contenu projet, colonne 2"),
        ),
        migrations.AddField(
            model_name="presentationslide",
            name="second_planning",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="presentation_slides_second", to="actions.projectplan"),
        ),
        migrations.AddField(
            model_name="presentationslide",
            name="second_jira_snapshot",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="presentation_slides_second", to="actions.jiraexportsnapshot"),
        ),
        migrations.AddField(
            model_name="presentationslide",
            name="second_jira_consolidation",
            field=models.CharField(choices=[("parent", "Par issue parente"), ("label", "Par label")], default="parent", max_length=10, verbose_name="Consolidation Jira, colonne 2"),
        ),
        migrations.AddField(
            model_name="presentationslide",
            name="second_text_content",
            field=models.TextField(blank=True, verbose_name="Texte riche, colonne 2"),
        ),
        migrations.RunPython(preserve_existing_content, migrations.RunPython.noop),
    ]
