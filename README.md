# Pilotage de projets

Application Django en français pour suivre plusieurs projets : RIDA, risques, flash reports, tâches ToDo, meetings et liens utiles. L’interface utilise Tailwind CSS via CDN et HTMX pour certaines interactions sans rechargement complet. Les données sont stockées dans SQLite (`db.sqlite3`).

Le favicon et le logo CGI de la navigation commune sont définis dans `actions/static/actions/` pour être servis par Django staticfiles.

## Export JIRA

L’export Jira nécessite les variables d’environnement serveur `JIRA_BASE_URL` (URL de base de l’instance, sans `/` final) et `JIRA_API_TOKEN` (jeton personnel autorisé). Le jeton ne doit pas être ajouté au dépôt. Appliquer les migrations avec `python manage.py migrate`, puis renseigner ces variables dans l’environnement qui exécute Django.

## Fonctionnalités

### Export JIRA

- Chaque projet peut enregistrer plusieurs filtres Jira par nom et ID, puis exporter leurs worklogs et consolider les heures par issue parente. Le volet latéral présente les durées en tableau, regroupées par semaine, auteur et date; les tickets détaillés n’y sont pas affichés. Les colonnes du tableau principal sont triables.
- Les durées sont converties en jours. Le réel utilise le coefficient heures/jour enregistré pour chaque membre, avec 8 h/j par défaut. Original Estimate et Remaining Estimate utilisent 8 h/j; l’atterrissage vaut réel + restant. Le delta vaut atterrissage − Original Estimate et est coloré selon qu’il est positif ou négatif.
- Les indicateurs de l’export incluent également le total du Remaining Estimate, converti en jours.
- Les coefficients sont partagés entre les projets. Les participants sans coefficient sont signalés après un export et peuvent être ajoutés depuis une modale. La liste et la gestion des coefficients sont accessibles dans **Admin → Membres**.
- Un résultat peut être enregistré sous forme de snapshot nommé, rattaché au projet. Les snapshots conservent les détails et les conversions de l’export; on peut les réafficher sans appeler Jira. Leur renommage et leur suppression se font depuis l’écran dédié « Gérer les snapshots ».
- La connexion utilise `JIRA_BASE_URL` et `JIRA_API_TOKEN` définies dans l’environnement du serveur. Ne pas enregistrer le jeton dans le dépôt.

### Portefeuille et projets
- Sur grand écran, le menu latéral peut être replié ou déplié depuis l’en-tête; ce choix est conservé dans le navigateur.

- La page d’accueil regroupe les actions RIDA en retard et celles qui arrivent à échéance cette semaine, avec une option pour étendre la période à 30 jours. Les actions terminées sont exclues et les résultats sont regroupés par projet.
- Elle affiche aussi les ToDo ouvertes regroupées par projet et les meetings à venir, triés du plus proche au plus lointain. La page d’accueil d’un projet présente également ses propres meetings à venir sous les raccourcis des modules.
- Le menu latéral reste disponible sur toutes les pages et donne accès aux projets, aux ToDo transverses, aux meetings transverses, à la liste globale des flash reports et aux liens utiles transverses.
- Chaque projet a une page d’accueil avec ses informations générales : nom, code projet, client, chef de projet et directeur de projet.
- Le centre d’export accessible depuis l’accueil du projet propose les exports Excel complets des phases/jalons, livrables, risques, RIDA et ToDo du projet, ainsi qu’une consolidation par issue et par label pour chaque snapshot Jira enregistré.
- Les espaces accessibles depuis un projet sont le RIDA, les risques, les flash reports et les meetings. Les raccourcis sont compacts; les liens utiles du projet sont affichés dans leur propre bloc.

### RIDA

- Le tableau RIDA peut être trié par échéance croissante ou décroissante, ou par priorité (Critique, Haute, Faible), sans perdre les filtres et la recherche. Les priorités sont affichées en badges colorés : rouge, ambre et gris.
- Les entrées sont des Actions, Décisions ou Informations. Les Actions portent une priorité Critique, Haute ou Faible (Faible par défaut); les autres types n’en portent pas. Les listes proposent recherche, filtres par type, commentaires et détails.
- Une action reçoit automatiquement sa date de création. Elle peut être clôturée avec un commentaire; sa date de clôture est enregistrée.
- Une action peut être associée à un ou plusieurs risques. Les actions associées apparaissent dans le détail du risque.
- Export Excel du RIDA. Les fonctions d’import et d’export JSON ne font pas partie de l’interface.

### Planning
- Les phases et jalons acceptent une couleur personnalisée avec un sélecteur de couleur et code hexadécimal. Le Gantt propose le code par avancement ou les couleurs personnalisées, et l’affichage combiné cible/estimé, cible uniquement ou estimé uniquement.
- Chaque flash report peut choisir le code couleur de ses Gantt et l’affichage des dates combinées, cibles seules ou estimées seules; ces choix sont repris dans les exports HTML et PDF.
- Le Gantt Plotly peut être exporté en PNG depuis la page Planning.
- Les deux Gantt indiquent les dates de début et de fin aux phases. Plotly place aussi leur nom dans la barre et masque la colonne de noms à gauche.
- Les dates d’échéance des jalons apparaissent directement dans les deux vues Gantt.
- Le Gantt Plotly reprend les phases et jalons du planning sélectionné et se met à jour après une modification.
- Le Gantt peut passer en plein écran; l’export PNG reprend les dimensions du diagramme affiché. Les colonnes de dates et de statut du tableau restent compactes.
- Le calcul des bornes temporelles du Gantt reste dans la plage de dates supportée, y compris près des limites calendaires.

- Chaque lot partagé d’un projet possède son propre planning composé de phases (nom, dates de début et de fin, statut A débuter / En cours / Terminée) et de jalons (nom, échéance, statut A venir / Validé). Les lots créés dans Livrables sont sélectionnables dans Planning, et ceux créés dans Planning sont disponibles dans Livrables.

### Livrables

- Chaque projet dispose d’une section Livrables accessible depuis son accueil. Elle permet de créer des lots et d’y regrouper des livrables.
- À la création, un livrable demande son nom et ses dates cibles de validation et de livraison; les dates estimées sont initialisées avec les cibles. Les estimations restent modifiables ensuite.
- La page répartit les éléments en cours, en validation et livrés. Le bouton « Livrer » ouvre une modale pour saisir la date réelle de livraison et passer le statut à « Livré ».
- Les livrables sont présentés dans un onglet par lot; dans chaque onglet, un tableau de statut n’apparaît que s’il contient des livrables.
- Les lots peuvent être créés, renommés ou supprimés depuis l’écran « Gérer les lots », accessible à droite des onglets Planning et Livrables; supprimer un lot supprime aussi ses livrables, phases et jalons. Les livrables se gèrent depuis la page Livrables.
- La gestion des lots est partagée entre Planning et Livrables; le bouton « Gérer les lots » ouvre la même page et le retour reprend le module depuis lequel elle a été ouverte.
- La page Planning permet d’ajouter et modifier les éléments dans des tableaux éditables, avec sauvegarde automatique après modification d’un champ; la suppression se fait avec l’icône de corbeille. Le Gantt Plotly s’affiche à droite de la liste, positionne les phases sur leurs dates et les jalons sur leur échéance, suit la largeur du panneau et signale le jour courant lorsqu’il est dans la période représentée. Sur grand écran, la séparation entre les deux panneaux est redimensionnable et le réglage est conservé par projet dans le navigateur.

### Risques

- Chaque risque est rattaché à un projet et possède une référence unique dans ce projet, un titre, un impact, une probabilité, une tendance, une date d’ouverture, une date de mise à jour automatique et des commentaires.
- La matrice positionne les risques selon l’impact et la probabilité. La liste tabulaire des risques apparaît sous la matrice.
- La matrice et la liste s’exportent séparément en PNG; la liste s’exporte également en Excel.
- L’historique suit les modifications d’impact, de probabilité et de tendance. Une modification de risque ou l’ajout d’un commentaire actualise sa date de mise à jour. Les éléments d’historique peuvent être masqués.

### Flash reports

- Le menu latéral donne accès à une liste globale des flash reports, filtrable par projet et date de création. Chaque ligne propose la prévisualisation HTML, l’export HTML, la modification et la suppression.
- Le nom du fichier d’export HTML suit le format `CLIENT_Flash report_CODEPROJET_AAAAMMJJ.html`, avec la date du flash report.
- Un flash report contient une date, un titre initialisé avec la date du jour, une météo globale, une tendance, une synthèse globale (messages clés et points d’attention) et les indicateurs Planning, Scope, Budget, Qualité, Risques, Équipe, Relation Client et Décisions.
- Chaque lot peut contenir plusieurs plannings, accessibles dans une deuxième barre d’onglets sous les onglets des lots. Les phases et jalons sont rattachés à un planning précis.
- La barre des plannings permet d’en créer un et de renommer chaque planning depuis l’icône crayon, qui ouvre une modale avec un formulaire; le champ de création reste compact à côté du bouton.
- Dans un flash report, il est possible de sélectionner plusieurs plannings, y compris sur des lots différents. La sélection est reprise dans le HTML sous forme de Gantt Plotly et dans le PDF sous forme de tableaux des phases et jalons.
- Les champs de contenu sont en texte riche. Le champ Pilotage a été supprimé.
- Les exports PDF et HTML contiennent les informations du flash report, les risques et les actions de remédiation identifiées (actions RIDA liées aux risques du projet).
- L’export PDF reprend la présentation HTML avec les mêmes informations d’en-tête, les indicateurs en cartes sur deux colonnes, les accents indigo, les fonds de risque colorés et les deltas Original/Vendu.
- La météo et la tendance sont mises en évidence en haut à droite dans les exports HTML et PDF; les états de tendance ont des flèches vectorielles distinctes, dont un chevron bas pour la dégradation.
- Les icônes météo et tendance sont grandes, centrées, avec leur libellé sous l’icône.
- Depuis l’édition d’un flash report enregistré, la prévisualisation HTML ouvre le rendu dans le navigateur avant le téléchargement et permet de revenir à l’édition.
- Le formulaire de flash report enregistre automatiquement les modifications après une courte pause. Un nouveau rapport est créé lors de sa première sauvegarde automatique; l’enregistrement manuel reste disponible.
- L’export HTML présente les indicateurs avec des icônes, une matrice des risques, des niveaux colorés pour la probabilité, l’impact et la tendance, et des tableaux Jira avec chiffres alignés, delta coloré et totaux.
- Un flash report peut référencer plusieurs snapshots Jira du même projet et afficher, pour chacun, la consolidation par issue parente, par label, ou les deux. Les exports utilisent les données figées des snapshots et ne relancent pas Jira.
- Dans un snapshot Jira affiché, la consolidation par label permet d’enregistrer une valeur manuelle « Vendu » en jours pour chaque label. Les consolidations affichent le delta par rapport à Original Estimate et, si Vendu est saisi, un second delta par rapport à Vendu. Dans l’export HTML du flash report, Vendu apparaît en première colonne, suivi de Original Estimate; sans valeur enregistrée, Vendu n’est pas affiché.

### ToDo

- Les ToDo peuvent être transverses ou rattachées à un projet. Elles ont un statut (« A démarrer », « En Cours », « Terminé ») et une date prévue.
- L’écran ToDo transverse permet de classer la liste par date prévue, de la plus proche à la plus éloignée ou dans l’ordre inverse; le filtre de statut est conservé.
- La page ToDo permet les créations et modifications directement dans le tableau avec HTMX. Une tâche peut être marquée terminée, commentée, modifiée ou supprimée.
- Une tâche peut être périodique : chaque semaine, chaque mois ou tous les *x* jours. À la fin d’une occurrence, la suivante est créée automatiquement.
- La page d’accueil et la page d’un projet affichent les ToDo ouvertes correspondantes. Dans le panel ToDo d’un projet, on peut ajouter une tâche, la modifier avec l’icône crayon ou la marquer terminée sans quitter l’accueil projet. Les ToDo associées à un meeting peuvent aussi être consultées et marquées comme réalisées depuis le meeting.

### Meetings

- Un meeting possède un nom, une date, des notes en texte riche et des associations à des ToDo et à des actions RIDA.
- Lorsqu’on associe des ToDo à un meeting, seules les tâches non terminées sont proposées; les tâches terminées déjà associées restent visibles et peuvent être retirées.
- Depuis la page d’un meeting enregistré, les boutons « Nouvelle ToDo » et « Nouvel item RIDA » ouvrent une modale. La nouvelle tâche ou action est créée et associée immédiatement au meeting; les meetings transverses permettent de choisir le projet de l’élément.
- Il peut être rattaché à un projet ou être transverse. Un meeting transverse peut sélectionner les ToDo de tous les projets (y compris les ToDo transverses) et les actions RIDA non terminées de tous les projets.
- Les items disponibles sont présentés sous forme de liste à cases à cocher avec leur échéance. Le nom du projet est affiché dans les meetings transverses.
- Les items RIDA proposés aux meetings sont uniquement les Actions non terminées; les Décisions, Informations et actions terminées en sont exclues.
- Les ToDo affichent leur statut et une icône pour ouvrir ou ajouter des commentaires. Une ToDo peut être marquée réalisée directement depuis le meeting.
- Les actions RIDA associées ou disponibles proposent également une icône de commentaires; consulter et ajouter un commentaire se fait dans une modale.
- Le bouton « Invitation Outlook » télécharge un fichier `.ics` avec le nom du projet préfixé au titre, l’heure, puis « Ordre du jour : » en gras et les ToDo/actions RIDA associées en liste à puces (sans catégorie ni référence RIDA); les notes suivent après un saut de ligne. En l’absence de durée enregistrée, l’invitation dure une heure.
- Le bouton « Préparer un e-mail » génère un fichier `.eml` compatible Outlook, avec les notes du meeting en texte et en HTML pour conserver leur mise en forme, et son titre en objet. Les notes en attente sont enregistrées avant la génération.

- En mode liste, les meetings sont répartis entre les meetings passés, ceux du jour et ceux à venir. Les blocs passé et à venir sont repliés par défaut; en transverse, les meetings restent regroupés par projet.

### Liens utiles

- Les liens ont un nom, une URL et une description. Ils peuvent être transverses ou liés à un projet.
- Les liens transverses figurent dans le menu latéral. Les liens d’un projet sont visibles dans le bloc dédié de sa page d’accueil et peuvent être gérés depuis la page « Liens utiles » du projet.

## Installation locale

Prérequis : Python compatible avec Django 5.2 et accès réseau pour charger Tailwind CSS et HTMX depuis leurs CDN dans le navigateur.

Dans Windows PowerShell, depuis le dossier du projet :

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Ouvrir ensuite <http://127.0.0.1:8000>.

### Charger les registres de démonstration

Les commandes suivantes chargent des données initiales depuis les fichiers JSON sous `actions/` :

```powershell
python manage.py load_initial_data
python manage.py load_sls_data
python manage.py load_sofinther_data
```

Elles créent ou complètent les projets SHE eQuest V2 Lot 1, SLS Release V6 et Sofinther. Les commandes SLS et Sofinther ignorent l’import si le projet contient déjà des entrées. `load_initial_data` ajoute les entrées eQuest manquantes et initialise également ses risques et actions de mitigation. Les JSON sont des données de chargement, pas des fichiers de configuration.

Pour une base existante après récupération de changements, appliquer les migrations :

```powershell
python manage.py migrate
```

La migration `0025_jiraexportsnapshot.py` a ajouté le stockage des snapshots Jira. La migration `0026_flashreportjirasnapshot.py` a ajouté leur association aux flash reports; `0027_flashreportmultijirasnapshots.py` permet d’en associer plusieurs et préserve les liens existants. La migration `0028_project_planning.py` ajoute les phases et jalons du planning projet; `0033_shared_project_lots.py` convertit les lots de livrables en lots partagés. La migration `0034_flashreportplanninglots.py` ajoute la sélection des lots de planning aux flash reports; `0037_multiple_project_plannings.py` ajoute les plannings par lot et reporte les associations des flash reports sur le planning initial de chaque lot. Après récupération de changements, appliquer les migrations avec `python manage.py migrate`.

## Dépendances

- Django 5.2.x
- SQLite, fourni avec Python
- openpyxl pour les exports Excel
- ReportLab pour les exports PDF
- Plotly et pandas pour le Gantt du planning
- requests pour les appels à l’API Jira
- Tailwind CSS CDN et HTMX CDN côté navigateur

Il n’y a pas de compilation Tailwind ni de `package.json` dans le projet.

## Suivi des modifications avec Git

Le dépôt doit exclure les secrets et les fichiers locaux (notamment `.env`, les bases SQLite et les environnements virtuels); les règles correspondantes sont dans `.gitignore`. Après avoir installé Git et ouvert PowerShell dans le dossier du projet, initialiser le dépôt si nécessaire puis vérifier les fichiers qui seront suivis :

```powershell
git init
git status --short
git diff
```

Ajouter explicitement les fichiers à suivre et créer un commit descriptif après revue du diff :

```powershell
git add AGENTS.md README.md .gitignore
# Ajouter aussi uniquement les fichiers source modifiés pour la demande en cours
git add actions/views.py actions/models.py templates/actions/jira_export.html
git diff --cached
git commit -m "Décrire la modification"
```

Ne pas ajouter `db.sqlite3`, `.env`, `venv/` ou `.venv/` au dépôt. Avant de commencer une nouvelle demande, vérifier `git status` pour préserver les modifications déjà présentes.

## Déploiement

La configuration par défaut est destinée au développement local : `DEBUG=True`, clé secrète de développement et hôtes limités à localhost. Avant tout déploiement, configurez une clé secrète privée, `DEBUG=False`, `ALLOWED_HOSTS`, HTTPS et les réglages de sécurité Django adaptés à l’environnement.

### Planning
- Les phases et jalons conservent leurs dates cibles et ont aussi des dates estimées initialisées depuis la cible. Un sélecteur unique au-dessus des tableaux affiche la version active pour les phases et les jalons.
- Le Gantt Plotly affiche les dates estimées lorsqu’elles diffèrent des dates cibles, sans calculer ni afficher le nombre de jours d’écart. Les dates estimées sont centrées verticalement sur les phases et jalons. Le nom en gras et la date cible de chaque jalon apparaissent à gauche du marqueur, empilés sur deux lignes et centrés verticalement; sa date estimée a aussi un espacement après le marqueur.
- Les dates estimées décalées sont étiquetées sur le diagramme : début et fin pour une phase, échéance pour un jalon.
