# Export JIRA

## À quoi sert cette fonctionnalité ?

L’export Jira transforme les worklogs et estimations Jira en une vue consolidée du travail réalisé et restant. Les snapshots conservent une photographie datée des données afin de la consulter ou de la réutiliser dans un flash report sans relancer l’extraction.


- Chaque projet peut enregistrer plusieurs filtres Jira par nom et ID, puis exporter leurs worklogs et consolider les heures par issue parente. Le volet latéral présente les durées en tableau, regroupées par semaine, auteur et date; les tickets détaillés n’y sont pas affichés. Les colonnes du tableau principal sont triables.
- Les durées sont converties en jours. Le réel utilise le coefficient heures/jour enregistré pour chaque membre, avec 8 h/j par défaut. Original Estimate et Remaining Estimate utilisent 8 h/j; l’atterrissage vaut réel + restant. Le delta vaut atterrissage − Original Estimate et est coloré selon qu’il est positif ou négatif.
- Les indicateurs de l’export incluent également le total du Remaining Estimate, converti en jours.
- Les coefficients sont partagés entre les projets. Les participants sans coefficient sont signalés après un export et peuvent être ajoutés depuis une modale. La liste et la gestion des coefficients sont accessibles dans **Admin → Membres**.
- Un résultat peut être enregistré sous forme de snapshot nommé, rattaché au projet. Les snapshots conservent les détails et les conversions de l’export; on peut les réafficher sans appeler Jira. Leur renommage et leur suppression se font depuis l’écran dédié « Gérer les snapshots ».
- La connexion utilise `JIRA_BASE_URL` et `JIRA_API_TOKEN` définies dans l’environnement du serveur. Ne pas enregistrer le jeton dans le dépôt.

## Configuration

L’export Jira nécessite `JIRA_BASE_URL` (URL de base de l’instance sans `/` final) et `JIRA_API_TOKEN` (jeton personnel autorisé) dans l’environnement du serveur. Le jeton ne doit pas être ajouté au dépôt. Appliquer les migrations avec `python manage.py migrate` après récupération de changements.
