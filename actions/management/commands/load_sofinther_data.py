import json
from datetime import date
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction

from actions.models import Comment, Entry, Project


class Command(BaseCommand):
    help = "Importe le RIDA Sofinther dans un projet vide."

    def handle(self, *args, **options):
        source = Path(__file__).resolve().parents[2] / "sofinther_data.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        project, _ = Project.objects.get_or_create(name=data["title"])
        if project.entries.exists():
            self.stdout.write(f"Le projet « {project.name} » contient déjà des entrées ; import ignoré.")
            return
        with transaction.atomic():
            for item in data["items"]:
                entry = Entry(
                    project=project,
                    reference=item["id"],
                    theme=item.get("theme", ""),
                    kind=item.get("type", "Action"),
                    measure=item["measure"],
                    owner=item.get("owner", ""),
                    created_at=date.fromisoformat(item["createdAt"]) if item.get("createdAt") else None,
                    due_date=date.fromisoformat(item["dueDate"]) if item.get("dueDate") else None,
                    status=item.get("status", ""),
                    closed_at=date.fromisoformat(item["closedAt"]) if item.get("closedAt") else None,
                )
                entry.save()
                for comment in item.get("comments", []):
                    Comment.objects.create(
                        entry=entry,
                        date=date.fromisoformat(comment["date"]) if comment.get("date") else None,
                        text=comment["text"],
                    )
        self.stdout.write(self.style.SUCCESS(f"{len(data['items'])} entrées importées dans « {project.name} »."))
