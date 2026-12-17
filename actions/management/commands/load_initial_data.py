import json
from datetime import date
from pathlib import Path

from django.core.management.base import BaseCommand

from actions.models import Comment, Entry, Project, Risk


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
        "status": Entry.Status.STARTING,
        "comment": "Lancer les demandes dès que l'équipe de développement est connue",
    },
    {
        "reference": "M-A13", "risk_reference": "R7",
        "measure": "Transmettre un chiffrage grosse maille des travaux Mulesoft pour sécuriser un budget avant le 15/12",
        "owner": "CGI", "created_at": date(2026, 11, 23), "due_date": date(2026, 12, 4),
        "status": Entry.Status.DOING,
    },
]


def import_equest_risks_and_actions(project):
    risk_map = {}
    for reference, title, probability, impact in EQUEST_RISKS:
        risk, _ = Risk.objects.get_or_create(
            project=project,
            reference=reference,
            defaults={
                "title": title,
                "probability": probability,
                "impact": impact,
                "opened_at": date(2026, 11, 3),
                "updated_on": date(2026, 11, 3),
                "trend": Risk.Trend.STABLE,
            },
        )
        risk_map[reference] = risk

    for action_data in MITIGATION_ACTIONS:
        values = action_data.copy()
        risk_reference = values.pop("risk_reference")
        comment_text = values.pop("comment", None)
        values["project"] = project
        values["theme"] = "Mitigation"
        values["kind"] = Entry.Kind.ACTION
        action, created = Entry.objects.get_or_create(
            project=project,
            reference=values["reference"],
            defaults=values,
        )
        action.risks.add(risk_map[risk_reference])
        if created and comment_text:
            Comment.objects.create(entry=action, date=action.created_at, text=comment_text)


def repair_text(value):
    """Repair the UTF-8-as-Windows-1252 mojibake in the supplied export."""
    try:
        repaired = value.encode("cp1252").decode("utf-8")
        markers = ("Ã", "Â", "â€™", "â€œ", "â€", "â€“", "â€”")
        return repaired if any(marker in value for marker in markers) else value
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


class Command(BaseCommand):
    help = "Importe les entrées RIDA manquantes du registre eQuest."

    def handle(self, *args, **options):
        source = Path(__file__).resolve().parents[2] / "initial_data.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        project, _ = Project.objects.get_or_create(name=data.get("title", "Suivi RIDA"))
        count = 0
        for item in data["items"]:
            entry, created = Entry.objects.get_or_create(
                project=project,
                reference=item["id"],
                defaults={
                    "theme": repair_text(item.get("theme", "")),
                    "kind": repair_text(item.get("type", "Action")),
                    "measure": repair_text(item["measure"]),
                    "owner": repair_text(item.get("owner", "")),
                    "created_at": date.fromisoformat(item["createdAt"]) if item.get("createdAt") else None,
                    "due_date": date.fromisoformat(item["dueDate"]) if item.get("dueDate") else None,
                    "status": repair_text(item.get("status", "")),
                    "closed_at": date.fromisoformat(item["closedAt"]) if item.get("closedAt") else None,
                },
            )
            if not created:
                continue
            for comment in item.get("comments", []):
                Comment.objects.create(entry=entry,
                    date=date.fromisoformat(comment["date"]) if comment.get("date") else None,
                    text=repair_text(comment["text"]))
            count += 1
        self.stdout.write(self.style.SUCCESS(f"{count} entrées RIDA ajoutées."))
        import_equest_risks_and_actions(project)
        self.stdout.write(self.style.SUCCESS("Risques eQuest et actions de mitigation synchronisés."))
