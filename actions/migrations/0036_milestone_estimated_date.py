from django.db import migrations, models


def copy_target_dates_to_estimates(apps, schema_editor):
    ProjectPhase = apps.get_model("actions", "ProjectPhase")
    ProjectMilestone = apps.get_model("actions", "ProjectMilestone")
    for phase in ProjectPhase.objects.all().iterator():
        fields_to_update = []
        if phase.estimated_start_date is None:
            phase.estimated_start_date = phase.start_date
            fields_to_update.append("estimated_start_date")
        if phase.estimated_end_date is None:
            phase.estimated_end_date = phase.end_date
            fields_to_update.append("estimated_end_date")
        if fields_to_update:
            phase.save(update_fields=fields_to_update)
    for milestone in ProjectMilestone.objects.filter(estimated_due_date__isnull=True).iterator():
        milestone.estimated_due_date = milestone.due_date
        milestone.save(update_fields=["estimated_due_date"])


class Migration(migrations.Migration):
    dependencies = [("actions", "0035_phase_estimated_dates")]

    operations = [
        migrations.AddField(
            model_name="projectmilestone",
            name="estimated_due_date",
            field=models.DateField(blank=True, null=True, verbose_name="Échéance estimée"),
        ),
        migrations.RunPython(copy_target_dates_to_estimates, migrations.RunPython.noop),
    ]
