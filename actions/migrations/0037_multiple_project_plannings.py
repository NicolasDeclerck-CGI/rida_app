from django.db import migrations, models
import django.db.models.deletion


def create_default_plannings(apps, schema_editor):
    ProjectLot = apps.get_model("actions", "ProjectLot")
    ProjectPlan = apps.get_model("actions", "ProjectPlan")
    ProjectPhase = apps.get_model("actions", "ProjectPhase")
    ProjectMilestone = apps.get_model("actions", "ProjectMilestone")
    FlashReport = apps.get_model("actions", "FlashReport")
    default_plans = {}
    for lot in ProjectLot.objects.all().iterator():
        plan = ProjectPlan.objects.create(lot_id=lot.pk, name="Planning")
        default_plans[lot.pk] = plan.pk
        ProjectPhase.objects.filter(lot_id=lot.pk).update(planning_id=plan.pk)
        ProjectMilestone.objects.filter(lot_id=lot.pk).update(planning_id=plan.pk)

    old_selections = FlashReport.planning_lots.through.objects.all().iterator()
    for selection in old_selections:
        plan_id = default_plans.get(selection.projectlot_id)
        if plan_id:
            FlashReport.planning_plans.through.objects.get_or_create(
                flashreport_id=selection.flashreport_id,
                projectplan_id=plan_id,
            )


def restore_lot_selections(apps, schema_editor):
    FlashReport = apps.get_model("actions", "FlashReport")
    ProjectPlan = apps.get_model("actions", "ProjectPlan")
    for selection in FlashReport.planning_plans.through.objects.all().iterator():
        lot_id = ProjectPlan.objects.filter(pk=selection.projectplan_id).values_list("lot_id", flat=True).first()
        if lot_id:
            FlashReport.planning_lots.through.objects.get_or_create(
                flashreport_id=selection.flashreport_id,
                projectlot_id=lot_id,
            )


class Migration(migrations.Migration):
    dependencies = [("actions", "0036_milestone_estimated_date")]

    operations = [
        migrations.CreateModel(
            name="ProjectPlan",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=180, verbose_name="Nom du planning")),
                ("lot", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="plannings", to="actions.projectlot", verbose_name="Lot")),
            ],
            options={
                "verbose_name": "planning",
                "verbose_name_plural": "plannings",
                "ordering": ["name", "id"],
            },
        ),
        migrations.AddField(
            model_name="projectphase",
            name="planning",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="phases", to="actions.projectplan", verbose_name="Planning"),
        ),
        migrations.AddField(
            model_name="projectmilestone",
            name="planning",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.CASCADE, related_name="milestones", to="actions.projectplan", verbose_name="Planning"),
        ),
        migrations.AddField(
            model_name="flashreport",
            name="planning_plans",
            field=models.ManyToManyField(blank=True, related_name="flash_reports", to="actions.projectplan", verbose_name="Plannings affichés"),
        ),
        migrations.RunPython(create_default_plannings, restore_lot_selections),
        migrations.AlterField(
            model_name="projectphase",
            name="planning",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="phases", to="actions.projectplan", verbose_name="Planning"),
        ),
        migrations.AlterField(
            model_name="projectmilestone",
            name="planning",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="milestones", to="actions.projectplan", verbose_name="Planning"),
        ),
        migrations.RemoveField(model_name="flashreport", name="planning_lots"),
    ]
