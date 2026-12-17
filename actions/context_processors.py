from django.db.models import Count

from .models import Project, UsefulLink


def project_navigation(request):
    return {
        "navigation_projects": Project.objects.annotate(entry_count=Count("entries")),
        "navigation_useful_links": UsefulLink.objects.filter(project__isnull=True),
    }
