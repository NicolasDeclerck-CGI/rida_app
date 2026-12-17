from datetime import date

from django.db import migrations, models


EQUEST_RISKS = [
    ("R1", "Disponibilité des parties prenantes", "Modérée", "Modéré"),
    ("R2", "Gouvernance projet et prise de décision", "Modérée", "Fort"),
    ("R3", "Respect des jalons", "Modérée", "Fort"),
    ("R4", "Adhérence au CRM Sales", "Faible", "Modéré"),
    ("R5", "Adhérence au portail", "Modérée", "Fort"),
    ("R6", "Disponibilité des PC Safran", "Modérée", "Fort"),
    ("R7", "Adhérence avec Mulesoft", "Modérée", "Fort"),
]

MITIGATION_ACTIONS = [
    {
        "reference": "M-A10", "risk_reference": "R6",
        "measure": "Anticiper au plus vite les demandes de PC Safran",
        "owner": "CGI", "created_at": date(2026, 11, 3), "due_date": date(2026, 11, 30),
        "status": "À démarrer",
        "comment": "Lancer les demandes dès que l'équipe de développement est connue",
    },
    {
        "reference": "M-A13", "risk_reference": "R7",
        "measure": "Transmettre un chiffrage grosse maille des travaux Mulesoft pour sécuriser un budget avant le 15/12",
        "owner": "CGI", "created_at": date(2026, 11, 23), "due_date": date(2026, 12, 4),
        "status": "En cours",
    },
]


def import_equest_data(apps, schema_editor):
    alias = schema_editor.connection.alias
    Project = apps.get_model("actions", "Project")
    Risk = apps.get_model("actions", "Risk")
    Entry = apps.get_model("actions", "Entry")
    Comment = apps.get_model("actions", "Comment")
    project, _ = Project.objects.using(alias).get_or_create(name="Suivi RIDA SHE eQuest V2 Lot 1")
    risk_map = {}
    for reference, title, probability, impact in EQUEST_RISKS:
        risk, _ = Risk.objects.using(alias).get_or_create(
            project=project,
            reference=reference,
            defaults={
                "title": title,
                "probability": probability,
                "impact": impact,
                "opened_at": date(2026, 11, 3),
                "updated_on": date(2026, 11, 3),
                "trend": "Stable",
            },
        )
        risk_map[reference] = risk

    for data in MITIGATION_ACTIONS:
        values = data.copy()
        risk_reference = values.pop("risk_reference")
        comment_text = values.pop("comment", None)
        values.update({"project": project, "theme": "Mitigation", "kind": "Action"})
        action, created = Entry.objects.using(alias).get_or_create(
            project=project,
            reference=values["reference"],
            defaults=values,
        )
        action.risks.add(risk_map[risk_reference])
        if created and comment_text:
            Comment.objects.using(alias).create(entry=action, date=action.created_at, text=comment_text)


class Migration(migrations.Migration):
    dependencies = [("actions", "0005_entry_risks")]

    operations = [
        migrations.AlterField(
            model_name="entry",
            name="status",
            field=models.CharField(blank=True, choices=[("À faire", "À faire"), ("À démarrer", "À démarrer"), ("En cours", "En cours"), ("Terminé", "Terminé")], default="À faire", max_length=20, verbose_name="Statut"),
        ),
        migrations.RunPython(import_equest_data, migrations.RunPython.noop),
    ]
