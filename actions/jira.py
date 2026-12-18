"""Client minimal Jira REST API v2 pour l'export des worklogs."""
import os
from urllib.parse import quote

import requests
from django.conf import settings


class JiraExportError(Exception):
    pass


def _request(session, path, **params):
    url = f"{settings.JIRA_BASE_URL.rstrip('/')}/rest/api/2/{path}"
    response = session.get(url, params=params or None, timeout=30)
    if response.status_code in (401, 403, 404):
        messages = {401: "Authentification Jira refusée : vérifiez JIRA_API_TOKEN.",
                    403: "Accès Jira interdit : vérifiez les droits du compte.",
                    404: "Filtre ou ressource Jira introuvable ou inaccessible."}
        raise JiraExportError(messages[response.status_code])
    try:
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        raise JiraExportError("Erreur lors de la communication avec Jira.") from exc
    except ValueError as exc:
        raise JiraExportError("Jira a renvoyé une réponse illisible.") from exc


def fetch_filter_worklogs(filter_id):
    token = os.environ.get("JIRA_API_TOKEN", "").strip()
    if not token:
        raise JiraExportError("Le secret JIRA_API_TOKEN n'est pas configuré sur le serveur.")
    if not settings.JIRA_BASE_URL:
        raise JiraExportError("JIRA_BASE_URL n'est pas configurée dans l'environnement serveur.")
    session = requests.Session()
    session.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/json"})
    try:
        saved_filter = _request(session, f"filter/{quote(str(filter_id), safe='')}")
        jql = saved_filter.get("jql")
        if not jql:
            raise JiraExportError("Le filtre Jira ne contient pas de requête JQL accessible.")
        fields = ["summary", "parent", "labels", "issuetype", "project", "worklog", "timeoriginalestimate", "timeestimate"]
        try:
            jira_fields = _request(session, "field")
            epic_field = next((f["id"] for f in jira_fields if f.get("name", "").lower() == "epic link"), None)
            if epic_field:
                fields.append(epic_field)
        except JiraExportError:
            epic_field = None
        issues, start = [], 0
        while True:
            page = _request(session, "search", jql=jql, startAt=start, maxResults=100, fields=",".join(fields))
            batch = page.get("issues", [])
            issues.extend(batch)
            start += len(batch)
            if not batch or start >= page.get("total", start):
                break
        groups = {}
        parent_summaries = {}
        parent_labels = {}
        for issue in issues:
            fields_data = issue.get("fields", {})
            parent = fields_data.get("parent") or {}
            parent_key = parent.get("key") or (fields_data.get(epic_field) if epic_field else None) or issue.get("key")
            parent_summary = (parent.get("fields") or {}).get("summary") or (fields_data.get("summary") if parent_key == issue.get("key") else "")
            labels = fields_data.get("labels", []) if parent_key == issue.get("key") else (parent.get("fields") or {}).get("labels", [])
            if parent_key != issue.get("key") and (not parent_summary or not labels):
                if parent_key not in parent_summaries:
                    parent_data = _request(session, f"issue/{quote(parent_key, safe='')}", fields="summary,labels")
                    parent_summaries[parent_key] = (parent_data.get("fields") or {}).get("summary", "")
                    parent_labels[parent_key] = (parent_data.get("fields") or {}).get("labels", [])
                parent_summary = parent_summary or parent_summaries[parent_key]
            if parent_key != issue.get("key") and parent_key in parent_labels:
                labels = parent_labels[parent_key]
            group = groups.setdefault(parent_key, {"key": parent_key, "summary": parent_summary, "labels": labels, "seconds": 0, "estimated_seconds": 0, "remaining_seconds": 0, "worklogs": []})
            group["estimated_seconds"] += int(fields_data.get("timeoriginalestimate") or 0)
            group["remaining_seconds"] += int(fields_data.get("timeestimate") or 0)
            worklog_page = _request(session, f"issue/{quote(issue['key'], safe='')}/worklog", startAt=0, maxResults=100)
            worklogs = list(worklog_page.get("worklogs", []))
            start = len(worklogs)
            while start < worklog_page.get("total", start):
                worklog_page = _request(session, f"issue/{quote(issue['key'], safe='')}/worklog", startAt=start, maxResults=100)
                batch = worklog_page.get("worklogs", [])
                worklogs.extend(batch)
                start += len(batch)
                if not batch:
                    break
            for worklog in worklogs:
                seconds = int(worklog.get("timeSpentSeconds") or 0)
                group["seconds"] += seconds
                group["worklogs"].append({"issue_key": issue.get("key"), "issue_summary": fields_data.get("summary", ""),
                                          "author": ((worklog.get("author") or {}).get("displayName")
                                                     or (worklog.get("author") or {}).get("name")
                                                     or (worklog.get("author") or {}).get("key")
                                                     or (worklog.get("author") or {}).get("accountId", "")),
                                          "started": worklog.get("started", "")[:10], "time_spent": worklog.get("timeSpent", ""),
                                          "seconds": seconds, "comment": worklog.get("comment", "")})
        for group in groups.values():
            group["hours"] = group["seconds"] / 3600
            group["original_estimate_hours"] = group["estimated_seconds"] / 3600
            group["remaining_estimate_hours"] = group["remaining_seconds"] / 3600
            group["landing_hours"] = (group["seconds"] + group["remaining_seconds"]) / 3600
            group["worklogs"].sort(key=lambda row: (row["started"], row["issue_key"]))
        return sorted(groups.values(), key=lambda row: row["key"])
    finally:
        session.close()
