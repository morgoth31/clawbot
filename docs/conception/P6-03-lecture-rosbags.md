# P6-03 — lecture des enregistrements par MCP (conception, aucun code)

**But.** Que je puisse poser une question sur une session passée — « ce geste est-il arrivé ? »,
« la base a-t-elle bougé pendant la réservation ? » — et obtenir la réponse depuis les
enregistrements, sans jamais toucher au robot ni modifier un fichier de preuve.

## 1. Lecture seule, par construction

Le serveur MCP ouvre les bags en lecture (`rosbag2` en mode lecture, fichiers ouverts en `rb`).
Aucun outil appelé par l'agent ne peut :

- publier sur un sujet, rejouer un bag, ni lancer une simulation ;
- supprimer, renommer ou déplacer quoi que ce soit ;
- écrire hors d'un unique dossier temporaire, créé par le serveur et nommé par lui.

Les quatre outils d'extraction n'écrivent qu'un fichier de sortie, dans ce dossier temporaire,
avec un nom imposé par le serveur (identifiant de requête, pas de chemin fourni par l'appelant).
Le dossier de bags, lui, est ouvert en lecture et n'est jamais écrit.

## 2. Un seul dossier de bags, fixé par la configuration

Le chemin est lu au démarrage dans la configuration du serveur (`bags_racine`), résolu une fois
(`realpath`), et **tout chemin reçu d'un appel est refusé** : un outil n'accepte qu'un *nom de
bag* présent dans l'index de ce dossier, jamais un chemin. Un nom contenant `/`, `..`, un
caractère de contrôle ou une barre oblique inverse est rejeté avant toute ouverture de fichier.
La réponse à un refus est explicite — « chemin hors du dossier de bags » — et non une erreur
générique : un refus silencieux se contourne, un refus nommé se vérifie.

## 3. Quatre outils, et rien de plus

| Outil | Entrée | Sortie | Bornes |
|---|---|---|---|
| `lister_bags` | — | nom, date, durée, taille, nombre de messages par bag du dossier | 200 entrées |
| `resumer_bag` | nom du bag | sujets présents, type, cadence mesurée, premier et dernier message, **trous** > 1,5 × la période médiane | 200 sujets |
| `extraire_fenetre` | nom, sujet, début, durée | échantillons de la fenêtre, en JSON, écrits dans le dossier temporaire | durée ≤ 60 s, sortie ≤ 5 Mo, 20 000 messages |
| `comparer_consigne_mesure` | nom, sujet consigne, sujet mesure, grandeur | pour chaque axe : consigne, mesure, écart, écart max, instant du maximum | même bornes |

Chaque réponse porte la fenêtre réellement couverte, le nombre d'échantillons lus et la taille
produite — pour qu'une réponse tronquée se voie au lieu de se deviner.

## 4. Enregistrement

`enregistrer` prend une liste de sujets **explicite**, une durée et un espace disque maximum.
Refus si un sujet n'est pas dans la liste blanche de la configuration, si la durée dépasse le
plafond, ou si le budget disque est déjà atteint. **Aucune image par défaut** : les sujets
d'images ne sont enregistrés que s'ils sont nommés un par un. Le fichier produit va dans le
dossier des bags, jamais ailleurs.

## 5. Premier cas de validation : le geste figé d'aujourd'hui

Le cas de recette est le geste du 2027-01-01, dont la mesure est déjà versée :
consigne `[110, 73, 101, 90, 90]` degrés servo, mesure `[110, 73, 101, 90, 90]`, écart maximal
0,5°, retour au transport `[90, 180, 0, 0, 90]`.

L'outil doit **trouver cela seul** : je lui donne le nom du bag et les deux sujets
(`/arm/servo_cmd_safe` en consigne, `/arm/servo_angles` en mesure), et il rend les écarts par
axe, l'écart maximal et son instant, sans qu'on lui fournisse ni les valeurs attendues ni la
tolérance. S'il rend autre chose que 0,5° d'écart maximal sur ce bag, l'outil est faux — c'est
la raison d'être de ce cas : il est déjà prouvé par une mesure indépendante.

Le même outil, appliqué aux rejeux antérieurs où le bras s'arrêtait à mi-course, doit montrer un
écart de 30 à 40° sans qu'on le lui dise. C'est le second contrôle : un outil qui ne voit pas un
défaut connu ne sert à rien.

## 6. Ce que la conception ne fait pas

Pas de rejeu, pas de conversion en images, pas d'écriture dans `docs/preuves/` : les preuves
restent copiées à la main, avec un commit, pour qu'on sache qui a versé quoi.
