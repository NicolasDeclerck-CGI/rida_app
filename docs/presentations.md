# Présentations

## À quoi sert cette fonctionnalité ?

Les présentations permettent de composer un support de pilotage ou de revue à partir de textes et de données déjà suivies dans le projet. Un même support peut être prévisualisé en diaporama, imprimé en PDF ou exporté en PowerPoint.


- La rubrique **Présentations**, accessible depuis chaque projet, permet de créer plusieurs présentations, de les modifier, de les dupliquer et de les supprimer.
- Une présentation se compose de slides au format paysage 16:9. Chaque slide a un titre et une disposition au choix : un contenu unique ou deux colonnes configurables séparément. Dans chaque colonne, choisir explicitement Texte riche ou un contenu projet; les options de Gantt apparaissent dans le bloc de contenu Planning.
- Le texte riche utilise SunEditor en WYSIWYG : mise en forme, titres, listes, liens et tableaux. Les tableaux saisis sont conservés dans le HTML nettoyé et stylés dans l’aperçu.
- Les contenus projet disponibles sont un planning (sélectionné parmi les plannings du projet), la consolidation par issue parente ou par label d’un snapshot Jira du projet, la matrice des risques, la liste des risques, le RIDA et les livrables.
- Les présentations s’exportent en PPTX au format 16:9, avec les données telles qu’elles existent au moment de l’export. Les snapshots Jira sont lus depuis leurs données figées.
- Le tableau des présentations propose un raccourci d’export PPTX, une icône Modifier et un menu par ligne pour dupliquer ou supprimer une présentation.
- L’accès aux présentations se fait depuis la rubrique du projet. Chaque projet ouvre sa liste de présentations en tableau et permet d’en créer une directement pour ce projet.
- Le bouton **Exporter en PPTX** génère un fichier PowerPoint au format 16:9. Il ouvre temporairement l’aperçu dans un onglet pour exporter les Gantt en PNG avec Plotly, puis intègre ces images au fichier; les textes et tableaux des autres contenus sont insérés dans les slides.
- Le PPTX commence par la disposition CGI **Titre A.2** avec le titre de la présentation, et se termine par **Dernière diapo 1**. Le bloc Matrice des risques utilise le PNG exporté depuis la page Risques, sans le titre ni le nom du projet.
- La page de titre PPTX affiche le titre de la présentation puis, sous celui-ci, `Nom du client - Titre du projet`. Toutes les cellules des tableaux sont en police 12 pt avec des marges de 0,25 cm à gauche/droite et 0,13 cm en haut/bas. Le bloc RIDA propose un filtre Action, Information ou Décision, configurable séparément pour chaque colonne.
- Dans les commentaires de risque ou RIDA exportes en PPTX, convertir les marqueurs Excel `_x000D_` et `_x000A_` en retours a la ligne.
- Le filtre RIDA du slide permet aussi de sélectionner la priorité des Actions (Critique, Haute ou Faible), indépendamment dans chaque colonne; il se combine au filtre de type et ne conserve alors que les Actions correspondantes.
- Dans les blocs RIDA du PPTX, afficher Nom, Responsable, Type, Statut, Echeance et Dernier commentaire en colonnes natives, en excluant les elements Termines. Dans les blocs Risques, afficher Nom, Impact, Probabilite, Tendance et Dernier commentaire; colorer les cellules Impact, Probabilite et Tendance.
- Dans un bloc Livrables, le tableau affiche Livrable, Statut, Livraison cible, Livraison estimée, Validation cible et Validation estimée, sans colonne Lot. Les lignes sont triées par Livraison cible croissante, les dates vides en dernier. Les noms sont en gras et les statuts ont un fond gris, orange, jaune ou vert. Les bordures horizontales et le contour extérieur sont violets CGI `#5236AB`, sans séparateurs verticaux internes. Les tableaux Jira omettent le titre du snapshot et la colonne Original; leurs nombres sont alignés à droite avec deux décimales.
- Le thème `CGI.thmx` fourni est embarqué dans chaque PPTX. Les slides utilisent ses dispositions **Titre + contenu** et **2 colonnes**. Le texte riche, les vrais tableaux PowerPoint et les PNG de Gantt remplacent le même espace réservé de contenu; le PPTX conserve le lien de l’objet inséré avec cet espace réservé. Le nom du planning n’est pas répété sur un slide Gantt.
- Chaque bloc de texte riche du PPTX tient dans une seule zone de texte, en conservant le gras, l’italique, le soulignement, les titres, les listes à puces et les listes numérotées comme paragraphes de liste PowerPoint, y compris les niveaux imbriqués. Les lignes de tableaux sont représentées dans cette même zone avec des séparateurs de cellules.
- La prévisualisation HTML utilise Reveal.js en mode diaporama : un slide à la fois, navigation par commandes, clavier et tactile, et retour à l’édition.
- Le bouton **Imprimer / PDF** affiche une page dédiée par slide, masque la navigation de l’application et ouvre le dialogue d’impression du navigateur. Pour obtenir un PDF fidèle, choisir paysage, marges aucune et activer les graphiques d’arrière-plan.
- Dans les colonnes de texte riche, le texte est affiché à une taille adaptée au slide; les textes très longs restent contenus dans leur colonne et peuvent y défiler. Le titre du slide apparaît seul dans son en-tête.
- Le titre et les champs des slides sont enregistrés automatiquement après une courte pause. Réordonner les slides en les faisant glisser avec leur poignée; le nouvel ordre est enregistré sans rechargement.
- Pour un slide de planning, l’aperçu HTML affiche uniquement le Gantt Plotly et reprend les options du flash report : couleurs selon l’avancement ou personnalisées, et dates cibles et estimées, cibles seules ou estimées seules.
- Dans l’éditeur, chaque bloc de slide peut être replié ou déplié; son état est conservé dans le navigateur après l’enregistrement.
- Les commandes de modification/repli et de suppression des slides utilisent des icônes Heroicons inline avec des libellés accessibles.
