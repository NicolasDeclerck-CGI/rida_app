from django.db import migrations, models
import django.db.models.deletion


def attach_existing_planning_to_lots(apps, schema_editor):
    Project = apps.get_model("actions", "Project")
    ProjectLot = apps.get_model("actions", "ProjectLot")
    ProjectPhase = apps.get_model("actions", "ProjectPhase")
    ProjectMilestone = apps.get_model("actions", "ProjectMilestone")
    for project in Project.objects.iterator():
        phases = ProjectPhase.objects.filter(project_id=project.pk)
        milestones = ProjectMilestone.objects.filter(project_id=project.pk)
        if phases.exists() or milestones.exists():
            lot, _ = ProjectLot.objects.get_or_create(project_id=project.pk, name="Planning")
            phases.update(lot_id=lot.pk)
            milestones.update(lot_id=lot.pk)


class Migration(migrations.Migration):
    dependencies = [("actions", "0032_deliverable_status")]

    operations = [
        migrations.RenameModel(old_name="DeliverableLot", new_name="ProjectLot"),
        migrations.AlterField(model_name="projectlot", name="project", field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="lots", to="actions.project", verbose_name="Projet")),
        migrations.AlterModelOptions(name="projectlot", options={"ordering": ["name", "id"], "verbose_name": "lot de projet", "verbose_name_plural": "lots de projet"}),
        migrations.AddField(model_name="projectphase", name="lot", field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="phases", to="actions.projectlot", verbose_name="Lot")),
        migrations.AddField(model_name="projectmilestone", name="lot", field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="milestones", to="actions.projectlot", verbose_name="Lot")),
        migrations.RunPython(attach_existing_planning_to_lots, migrations.RunPython.noop),
        migrations.AlterField(model_name="projectphase", name="lot", field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="phases", to="actions.projectlot", verbose_name="Lot")),
        migrations.AlterField(model_name="projectmilestone", name="lot", field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="milestones", to="actions.projectlot", verbose_name="Lot")),
    ]
