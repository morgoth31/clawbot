# Action « SAISIR » — conception (aucun code)

**But.** Une seule action, `saisir`, qui prend une balle à un endroit donné et s'arrête là.
Tout ce qui peut mal tourner est nommé avant d'être tenté.

## Entrée

`point` (x, y, z) dans un `repere` déclaré (`base_link` ou `odom`), `largeur` de la balle en
mètres. Rien d'autre : ni pose de bras, ni trajectoire, ni vitesse. Le calcul appartient à
`saisie.planifier`, la même fonction que le scénario de banc — pas une seconde géométrie.

Refus immédiat, avant tout mouvement, si le `repere` n'est pas celui de la configuration, si
`largeur` sort des bornes du planificateur, ou si le point est hors de la zone de travail.

## Chaîne

`saisie.planifier(point, largeur)` rend les cinq poses (approche, saisie, levée, pince ouverte,
pince serrée) ou un refus. Le **bras** est déplacé par MoveIt (`arm_controller`), la **pince**
par `grip_controller` — jamais l'un par l'autre, jamais en direct.

## Refus nommés

| Code | Quand | Ce qui est publié |
|---|---|---|
| `POSITION_PERIMEE` | la position de la balle date de plus de 2 s, ou sa dernière mesure n'a pas été confirmée immobile *(exception pour l'approche uniquement : la caméra Astra étant aveugle sous 1,15 m, la position mémorisée dans `odom` avant l'avance reste valable jusqu'à 60 s tant que l'odométrie n'est pas perdue)* | rien |
| `HORS_ATTEINTE` | `planifier` refuse : au-delà du rayon, sous la table, ou largeur incompatible | rien |
| `BASE_EN_MOUVEMENT` | vitesse de base > 5 mm/s au moment de commencer, ou pendant l'approche | rien ; on attend l'arrêt, on ne le provoque pas |
| `BRAS_NON_RESERVE` | la réservation `safety/reserver_bras` est refusée ou perdue en cours de geste | arrêt du bras sur la pose courante |
| `MOVEIT_ABSENT` | `move_group` ne répond pas en 10 s | rien |

Ces codes sont ceux du résultat d'action, pas du journal : un appelant qui ne lit que le
journal n'a pas de réponse.

## Annulation et pose sûre

`cancel` est honoré **à chaque étape** : la cible en cours est abandonnée, les mors restent où
ils sont — on ne lâche pas une balle en l'air — et le bras revient à la **pose de transport**
mesurée au départ, par une trajectoire unique. La pose sûre n'est pas une constante écrite à la
main : c'est celle que le bras occupait avant le geste.

Si l'annulation arrive pendant la levée, le retour au transport se fait **pince fermée**, puis
la pince s'ouvre une fois le bras posé. L'ordre est ce qui évite de laisser tomber la balle.

## Fin de l'action

`SUCCEEDED` **seulement** si la prise est confirmée après la levée : l'angle du servo 6 mesuré
2 s après la levée doit être dans la plage « prise tenue » établie par P5-08, et la balle doit
avoir monté. Un geste arrivé à sa cible avec une balle restée sur la table est `ABORTED`, pas
`SUCCEEDED`.

Une **seule** nouvelle tentative est permise, et seulement après une **nouvelle mesure** de la
balle : repositionner le bras sur une position périmée est le défaut qu'on veut interdire. Si
la balle n'a pas bougé d'un millimètre, la seconde tentative est refusée — c'est le même point,
donc le même échec.

## Ce qui manque autour, et qui n'est pas dans cette action

- la capacité **`arm`** n'existe pas en simulation : `capabilities_sim.yaml` ne la déclare pas,
  donc rien n'arbitre aujourd'hui entre deux appelants du bras ;
- **`localisateur_3d`** n'est lancé par aucun fichier de lancement : la position d'entrée doit
  donc venir d'ailleurs, et sa fraîcheur ne peut pas être garantie par la chaîne ;
- **`navigate_to`** refuse toujours : l'action ne peut pas s'appuyer sur un déplacement de base
  pour se mettre à portée, elle doit refuser `HORS_ATTEINTE`.

Ces trois manques sont nommés ici pour qu'on ne les découvre pas en production : l'action
`saisir` sera juste, mais elle ne sera complète qu'une fois la capacité, le localisateur et la
navigation en place.
