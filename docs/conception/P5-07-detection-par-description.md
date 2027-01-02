# P5-07 — chercher un objet par une phrase (YOLOE-26)

**But.** Hermes dit « red ball » ou « blue mug » ; le robot rend la position 3D de l'objet, sans
réentraîner de modèle.

    /perception/vocabulaire -> yolo_node (backend yoloe) -> /perception/detections
    détections + profondeur Astra -> localisateur_3d -> /perception/objets_3d

## Changer ce que l'on cherche

Publier sur `/perception/vocabulaire` (String JSON) :

    {"id": "r1", "objets": {"balle_rouge": "red ball"}}

`balle_rouge` est le nom lu par le robot (`class_id`) ; `red ball` est la phrase, **en anglais**,
comprise par le modèle. La réponse arrive sur `/perception/vocabulaire/etat`, mémorisée :
`id`, `applique`, `motif`, `objets` actifs, `depuis`. Une demande invalide est refusée en bloc
et l'ancien vocabulaire reste actif. Ne croire que les détections dont la date dépasse `depuis`.

## Installer

Deux fichiers à télécharger à la main ; le nœud refuse de démarrer sans eux et ne télécharge rien.
Source : `https://github.com/ultralytics/assets/releases/download/v8.4.0/`

| Fichier | SHA-256 |
|---|---|
| `yoloe-26s-seg.pt` (31 Mo) | `48f24206bc8680d60cbbfa296b0140da849669b9515058b72f5a945142df0654` |
| `mobileclip2_b.ts` (254 Mo) | `35d7f213e4d75f38514e4656ad3cb91158bd33e3805d8ac349f23b186f66982f` |

Python : `torch`, `torchvision`, `ultralytics` >= 8.4.0 et le paquet CLIP d'Ultralytics
(`git+https://github.com/ultralytics/CLIP.git`). Essayé avec ultralytics 8.4.272, torch 2.7 (CPU).

**Licence.** Ultralytics distribue YOLO26 sous AGPL-3.0 ou licence commerciale ; ce dépôt est en
Apache-2.0. Le code d'Ultralytics n'est pas copié ici, il est seulement importé. À trancher par
l'opérateur avant toute diffusion du robot ou d'une image qui l'embarque.

## Mesuré le 2027-01-02 (banc sans carte graphique, deux cœurs)

100 images simulées, caméra identique à l'Astra, balle rouge de 4 cm entre 1,15 et 2,5 m, avec
balle verte, cube bleu, cylindre jaune, carton et grande boîte rouge. Seuil 0,4 :

| Modèle, taille d'image | Balle rouge vue | Fausses balles rouges | Temps par image |
|---|---|---|---|
| 26n, 640 | 2 / 70 | 0 | 68 ms |
| 26s, 640 | 19 / 70 | 0 | 160 ms |
| **26s, 960** | **66 / 70** | **0** | 337 ms |
| 26s, 1280 | 64 / 70 | 0 | 556 ms |

Entre 1,15 et 1,8 m : 44 sur 44 en 960. Au seuil 0,5, 40 sur 44 : d'où `score_min` à 0,4.

Position 3D, robot dans Gazebo, bras en transport, deux séries : 20 sur 20 et 20 sur 20, écart
médian 7,0 puis 5,4 mm, maximum
8,3 mm (critère P5-03 : 15 mm). Avec `age_max_s:=5.0`, car ce banc ne fait que 1,5 détection par
seconde simulée. Une balle rouge n'est pas prise pour la verte demandée.

## Limites connues

- **Le bras cache la vue.** Debout (pose de départ de la simulation), il masque le centre de
  l'image de l'Astra : 6 positions sur 6 proches de l'axe perdues. En transport, vue dégagée.
  Chercher un objet exige donc le bras en transport.
- **La cadence compte.** Le localisateur veut 5 mesures en 1,5 s, soit 3,4 par seconde. Plus
  lent, il rend `MESURES_INSUFFISANTES`. À mesurer sur l'Orin NX, avec les autres nœuds.
- **Deux objets de la même classe** alternent dans le filtre : `CIBLE_INSTABLE`, aucune position.
- **Les phrases ne se valent pas.** « cardboard box » : 24 cartons simulés sur 76 au mieux.
  « yellow cylinder » trouve aussi d'autres objets. Essayer une phrase avant de s'y fier.
- Rien n'est mesuré sur le robot, ni sur de vraies photos de la maison, ni contre YOLOv5s.

## Rejouer

    ros2 launch clawbot_sim perception.launch.py repere_fixe:=odom \
        python:=<python avec torch> modele:=<...>/yoloe-26s-seg.pt encodeur:=<...>/mobileclip2_b.ts
    python3 clawbot_sim/scripts/scenario_objets_3d.py
