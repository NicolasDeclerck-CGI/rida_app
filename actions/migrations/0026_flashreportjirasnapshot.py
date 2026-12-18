from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("actions", "0025_jiraexportsnapshot")]

    operations = [
        migrations.AddField(
            model_name="flashreport",
            name="jira_consolidation",
            field=models.CharField(choices=[("none", "Aucune"), ("parent", "Par issue parente"), ("label", "Par label"), ("both", "Par issue parente et par label")], default="none", max_length=10, verbose_name="Consolidation Jira affichée"),
        ),
        migrations.AddField(
            model_name="flashreport",
            name="jira_snapshot",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="flash_reports", to="actions.jiraexportsnapshot", verbose_name="Snapshot Jira"),
        ),
    ]
