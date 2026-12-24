# Meetings

## À quoi sert cette fonctionnalité ?

La fonctionnalité Meetings centralise les réunions projet et transverses, leurs notes et les actions associées. Elle relie directement les échanges aux ToDo et Actions RIDA, puis facilite la préparation d’une invitation ou d’un e-mail de suivi.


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
