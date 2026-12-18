from django.db import migrations, models
import django.db.models.deletion


def copy_existing_snapshot_links(apps, schema_editor):
    FlashReport = apps.get_model("actions", "FlashReport")
    database = schema_editor.connection.alias
    for report in FlashReport.objects.using(database).exclude(jira_snapshot_id=None).iterator():
        report.jira_snapshots.add(report.jira_snapshot_id)


def restore_first_snapshot_link(apps, schema_editor):
    FlashReport = apps.get_model("actions", "FlashReport")
    database = schema_editor.connection.alias
    for report in FlashReport.objects.using(database).iterator():
        first_snapshot_id = report.jira_snapshots.using(database).values_list("id", flat=True).first()
        if first_snapshot_id:
            FlashReport.objects.using(database).filter(pk=report.pk).update(jira_snapshot_id=first_snapshot_id)


class Migration(migrations.Migration):
    dependencies = [("actions", "0026_flashreportjirasnapshot")]

    operations = [
        migrations.AddField(
            model_name="flashreport",
            name="jira_snapshots",
            field=models.ManyToManyField(blank=True, related_name="flash_reports_migration", to="actions.jiraexportsnapshot", verbose_name="Snapshots Jira"),
        ),
        migrations.RunPython(copy_existing_snapshot_links, restore_first_snapshot_link),
        migrations.RemoveField(model_name="flashreport", name="jira_snapshot"),
        migrations.AlterField(
            model_name="flashreport",
            name="jira_snapshots",
            field=models.ManyToManyField(blank=True, related_name="flash_reports", to="actions.jiraexportsnapshot", verbose_name="Snapshots Jira"),
        ),
    ]
