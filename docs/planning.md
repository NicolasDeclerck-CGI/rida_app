# Planning

## À quoi sert cette fonctionnalité ?

Le planning donne une vue partagée des phases et jalons d’un projet. Les dates cibles et estimées permettent de comparer l’engagement initial à la prévision actuelle, et le Gantt rend leur enchaînement lisible.


- Les phases et jalons acceptent une couleur personnalisée avec un sélecteur de couleur et code hexadécimal. Le Gantt propose le code par avancement ou les couleurs personnalisées, et l’affichage combiné cible/estimé, cible uniquement ou estimé uniquement.
- Chaque flash report peut choisir le code couleur de ses Gantt et l’affichage des dates combinées, cibles seules ou estimées seules; ces choix sont repris dans les exports HTML et PDF.
- Le Gantt Plotly peut être exporté en PNG depuis la page Planning.
- Les deux Gantt indiquent les dates de début et de fin aux phases. Plotly place aussi leur nom dans la barre et masque la colonne de noms à gauche.
- Les dates d’échéance des jalons apparaissent directement dans les deux vues Gantt.
- Le Gantt Plotly reprend les phases et jalons du planning sélectionné et se met à jour après une modification.
- Le Gantt peut passer en plein écran; l’export PNG reprend les dimensions du diagramme affiché. Les colonnes de dates et de statut du tableau restent compactes.
- Le calcul des bornes temporelles du Gantt reste dans la plage de dates supportée, y compris près des limites calendaires.

- Chaque lot partagé d’un projet possède son propre planning composé de phases (nom, dates de début et de fin, statut A débuter / En cours / Terminée) et de jalons (nom, échéance, statut A venir / Validé). Les lots créés dans Livrables sont sélectionnables dans Planning, et ceux créés dans Planning sont disponibles dans Livrables.

### Planning
- Les phases et jalons conservent leurs dates cibles et ont aussi des dates estimées initialisées depuis la cible. Un sélecteur unique au-dessus des tableaux affiche la version active pour les phases et les jalons.
- Le Gantt Plotly affiche les dates estimées lorsqu’elles diffèrent des dates cibles, sans calculer ni afficher le nombre de jours d’écart. Les dates estimées sont centrées verticalement sur les phases et jalons. Le nom en gras et la date cible de chaque jalon apparaissent à gauche du marqueur, empilés sur deux lignes et centrés verticalement; sa date estimée a aussi un espacement après le marqueur.
- Les dates estimées décalées sont étiquetées sur le diagramme : début et fin pour une phase, échéance pour un jalon.
