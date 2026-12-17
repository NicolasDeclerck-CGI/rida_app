from django.db import migrations


OLD_NAME = "Suivi RIDA SHE eQuest V2 Lot 1"
NEW_NAME = "SHE eQuest V2 Lot 1"


def move_equest_project_data(apps, schema_editor):
    alias = schema_editor.connection.alias
    Project = apps.get_model("actions", "Project")
    Entry = apps.get_model("actions", "Entry")
    Risk = apps.get_model("actions", "Risk")

    source = Project.objects.using(alias).filter(name=OLD_NAME).first()
    target = Project.objects.using(alias).filter(name=NEW_NAME).first()
    if source is None:
        return
    if target is None:
        source.name = NEW_NAME
        source.save(using=alias, update_fields=["name"])
        return
    if source.pk == target.pk:
        return

    for old_risk in list(Risk.objects.using(alias).filter(project=source)):
        new_risk = Risk.objects.using(alias).filter(project=target, reference=old_risk.reference).first()
        if new_risk is None:
            old_risk.project = target
            old_risk.save(using=alias, update_fields=["project"])
            continue

        for comment in old_risk.comments.all():
            comment.risk = new_risk
            comment.save(using=alias, update_fields=["risk"])
        for action in old_risk.actions.all():
            action.risks.add(new_risk)
        old_risk.delete(using=alias)

    for old_entry in list(Entry.objects.using(alias).filter(project=source)):
        new_entry = Entry.objects.using(alias).filter(project=target, reference=old_entry.reference).first()
        if new_entry is None:
            old_entry.project = target
            old_entry.save(using=alias, update_fields=["project"])
            continue

        for comment in old_entry.comments.all():
            comment.entry = new_entry
            comment.save(using=alias, update_fields=["entry"])
        for risk in old_entry.risks.all():
            new_entry.risks.add(risk)
        old_entry.delete(using=alias)

    source.delete(using=alias)


class Migration(migrations.Migration):
    dependencies = [("actions", "0006_equest_risks_and_mitigation_actions")]

    operations = [migrations.RunPython(move_equest_project_data, migrations.RunPython.noop)]
