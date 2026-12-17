from datetime import date

from django.db import migrations, models


SOFINTHER_RISKS = [
    {
        "reference": "R1",
        "title": "Disponibilité de l'ensemble des parties prenantes",
        "probability": "Faible",
        "impact": "Fort",
        "opened_at": date(2026, 9, 28),
        "trend": "Amélioration",
        "updated_on": date(2026, 12, 10),
        "comment": "Mise en place d’un sandbox pour diminuer l’impact du délai dans les accès",
    },
    {
        "reference": "R2",
        "title": "Gouvernance projet et prise de décision",
        "probability": "Faible",
        "impact": "Fort",
        "opened_at": date(2026, 9, 28),
        "trend": "Stable",
    },
    {
        "reference": "R3",
        "title": "Maturité des besoins et capacité de décision",
        "probability": "Forte",
        "impact": "Fort",
        "opened_at": date(2026, 9, 28),
        "trend": "Amélioration",
        "updated_on": date(2026, 12, 10),
        "comment": "Ecart de périmètre en cours d’arbitrage et SFD pas encore validée.",
    },
    {
        "reference": "R4",
        "title": "Respect des jalons",
        "probability": "Faible",
        "impact": "Fort",
        "opened_at": date(2026, 9, 28),
        "trend": "Stable",
    },
    {
        "reference": "R5",
        "title": "Difficulté d'intégration avec le SI existant",
        "probability": "Faible",
        "impact": "Fort",
        "opened_at": date(2026, 9, 28),
        "trend": "Stable",
        "updated_on": date(2026, 11, 6),
        "comment": "RAS",
    },
    {
        "reference": "R6",
        "title": "Retard de conception lié à l’absence de Tiphaine",
        "probability": "Faible",
        "impact": "Fort",
        "opened_at": date(2026, 10, 28),
        "trend": "Stable",
        "updated_on": date(2026, 11, 6),
        "comment": "RAS",
    },
]


def import_sofinther_risks(apps, schema_editor):
    alias = schema_editor.connection.alias
    Project = apps.get_model("actions", "Project")
    Risk = apps.get_model("actions", "Risk")
    RiskComment = apps.get_model("actions", "RiskComment")
    project, _ = Project.objects.using(alias).get_or_create(name="Sofinther")

    for data in SOFINTHER_RISKS:
        values = data.copy()
        comment_text = values.pop("comment", None)
        risk, _ = Risk.objects.using(alias).get_or_create(
            project=project,
            reference=values["reference"],
            defaults=values,
        )
        if comment_text:
            RiskComment.objects.using(alias).get_or_create(
                risk=risk,
                text=comment_text,
                defaults={"date": values.get("updated_on") or values["opened_at"]},
            )


class Migration(migrations.Migration):
    dependencies = [("actions", "0003_risk_riskcomment")]

    operations = [
        migrations.AddField(
            model_name="risk",
            name="trend",
            field=models.CharField(choices=[("Amélioration", "Amélioration"), ("Stable", "Stable"), ("Dégradation", "Dégradation")], default="Stable", max_length=20, verbose_name="Tendance"),
        ),
        migrations.AddField(
            model_name="risk",
            name="updated_on",
            field=models.DateField(blank=True, null=True, verbose_name="Date de mise à jour"),
        ),
        migrations.RunPython(import_sofinther_risks, migrations.RunPython.noop),
    ]
