# Installation

Ce guide décrit l’installation pour le développement local sous Windows avec PowerShell.

## Prérequis

- Python compatible avec Django 5.2.
- Git si le projet est récupéré depuis un dépôt.
- Un accès réseau depuis le navigateur pour charger Tailwind CSS et HTMX depuis leurs CDN.

Le dépôt ne contient pas de compilation frontend ni de `package.json`.

## Préparer l’environnement

Ouvrir PowerShell dans le dossier du projet et créer un environnement virtuel :

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Si PowerShell bloque l’activation du script, autoriser les scripts pour la session courante puis réessayer :

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## Initialiser et lancer l’application

```powershell
python manage.py migrate
python manage.py runserver
```

Ouvrir <http://127.0.0.1:8000>. Django crée la base SQLite locale `db.sqlite3` au besoin.

Après récupération de changements qui ajoutent des migrations, relancer `python manage.py migrate`.

## Charger les données de démonstration (facultatif)

```powershell
python manage.py load_initial_data
python manage.py load_sls_data
python manage.py load_sofinther_data
```

Ces commandes chargent les données JSON présentes sous `actions/`. Les commandes SLS et Sofinther ignorent le chargement si le projet cible contient déjà des entrées. `load_initial_data` ajoute les éléments eQuest manquants.

## Configurer l’export Jira (facultatif)

L’export Jira nécessite une URL d’instance et un jeton API autorisé. Définir les variables dans l’environnement qui exécute Django, sans les enregistrer dans le dépôt :

```powershell
$env:JIRA_BASE_URL = "https://jira.example.com"
$env:JIRA_API_TOKEN = "votre-jeton"
python manage.py runserver
```

`JIRA_BASE_URL` ne doit pas se terminer par `/`. Ces variables ne sont conservées que dans la session PowerShell courante; les définir dans l’environnement du service utilisé si le serveur doit les garder.

## Dépendances principales

Le projet utilise Django 5.2, SQLite, openpyxl pour Excel, ReportLab pour PDF, Plotly et pandas pour les graphiques, et requests pour Jira. Les versions installées sont définies dans `requirements.txt`.

## Déploiement

La configuration Django incluse vise le développement local. Avant un déploiement, configurer au minimum une clé secrète privée, `DEBUG=False`, `ALLOWED_HOSTS`, HTTPS et les réglages de sécurité adaptés à l’environnement.
