# Flash reports

## À quoi sert cette fonctionnalité ?

Le flash report fournit une synthèse périodique de l’état du projet à partager avec ses parties prenantes. Il rassemble les indicateurs, les faits marquants, les risques, le planning et les données Jira figées au moment de leur export.


- La duplication depuis la liste globale conserve tous les champs du rapport ainsi que ses associations de plannings et snapshots Jira.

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
