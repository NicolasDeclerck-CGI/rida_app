# Pilotage de projets

Application Django en français pour piloter plusieurs projets et leurs activités : RIDA, risques, planning, livrables, flash reports, présentations, ToDo, meetings et liens utiles. L’interface s’appuie sur les templates Django, Tailwind CSS et HTMX chargés depuis des CDN; les données sont stockées dans SQLite (`db.sqlite3`).

## Documentation

La documentation détaillée est organisée par fonctionnalité dans [`docs/`](docs/README.md). Elle couvre notamment le [planning](docs/planning.md), les [exports Jira](docs/jira.md), les [flash reports](docs/flash-reports.md) et les [présentations](docs/presentations.md).

## Installation locale

Consulter le [guide d’installation](docs/installation.md) pour préparer l’environnement, lancer l’application et configurer les options facultatives.
## Dépendances et configuration

Django 5.2, SQLite, openpyxl, ReportLab, Plotly, pandas et requests. Il n’y a pas de build frontend ni de `package.json`.

L’export Jira nécessite `JIRA_BASE_URL` et `JIRA_API_TOKEN` dans l’environnement du serveur. Ne pas enregistrer le jeton dans le dépôt. La configuration Django par défaut vise le développement local; adapter les paramètres de sécurité avant tout déploiement.
