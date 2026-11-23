# HW-SLAM-003 — séance de mesure : droiture locale contre globale, position constante

| Champ | Valeur |
|---|---|
| Prompt | SLAM-M01 (§3, fiche J5 du journal) |
| Nature | **séance de mesure**, pas une validation d'exigence : aucun critère d'acceptation n'est engagé |
| Version déployée | `prod-20261123-c05a-rel` (aucun correctif appliqué) |
| Date, lieu | *(à remplir)* |
| Opérateur présent | *(à remplir — nom, heure)* |
| Exécution | OP au stick ; Hermes enregistre (abonné) et analyse hors ligne |

## 1. Préconditions

- [ ] Robot au **centre de la pièce**, à l'arrêt, position qui ne changera plus pendant la séance
- [ ] Zone dégagée d'au moins 1 m autour du robot ; personne d'autre dans la pièce
- [ ] Bras au repos, dans la pose validée `[90, 180, 0, 0, 90, 149]` (relevé sur `/arm/servo_angles`)
- [ ] Arrêt d'urgence à portée de la main de l'opérateur
- [ ] `clawbot-slam`, `clawbot-ekf`, `ros2-driver-node` : active ; `/scan` à ≈10 Hz
- [ ] Disque libre ≥ 1 Go

## 2. Ce qu'on mesure et pourquoi

G1 global (écart à une droite de mur figée) double en rotation ; le recalage point par point n'en
retire que 5 à 10 %. Deux causes restent : dégradation locale de la mesure, ou glissement de
l'échantillonnage sur un mur non plan. À **position constante**, la distance et la portion de mur
ne varient pas : seule la vitesse de rotation change. La droiture **locale** (ajustement sur 30 cm
à l'intérieur d'un scan) départage les deux.

## 3. Étapes

| # | Qui | Action | Durée | Contrôle |
|---|---|---|---|---|
| 1 | OP | placer le robot au centre, bras au repos, puis **ne plus le déplacer** | — | position marquée au sol |
| 2 | Hermes | vérifier `/scan` (≈10 Hz), `/odom`, et la pose du bras | 10 s | trois valeurs notées |
| 3 | Hermes | lancer `outils/enregistrer_essai.sh <dossier> 240` (abonné, domaine 28) | — | « /scan vivant » affiché |
| 4 | OP | **un seul geste continu** : tourner sur place ~45 s lentement (≈2 s par tour), puis ~45 s plus vite (≈1 s par tour), puis s'arrêter **sans toucher aux sticks** | 2 min | ne pas translater |
| 5 | OP | rester immobile 30 s | 30 s | — |
| 6 | Hermes | arrêter l'enregistrement, vérifier `ros2 bag info` (5 topics, > 1 000 messages) | — | info joint |

Aucune consigne de mouvement n'est envoyée par Hermes : c'est l'opérateur qui conduit.
L'enregistreur est un **abonné** ; il ne publie rien dans le domaine 28.

## 4. Incidents

*(choc, arrêt d'urgence, translation involontaire, `/scan` muet : heure et décision)*

## 5. Dépouillement

| Grandeur | Outil | Attendu si H6 est vraie | Attendu si H6 est fausse |
|---|---|---|---|
| G1 local 30 cm, arrêt → 0,8 rad/s | `outils/droiture_locale.py` | < 1,3 | > 2 |
| G1 global, arrêt → 0,8 rad/s | `outils/mesure_murs.py` | > 2 | — |
| G1 local, tendance sur 3 vitesses | idem | plate | monotone |

## 6. Verdict

Ce n'est pas une validation d'exigence : le verdict porte sur l'hypothèse.

Verdict : CONFORME
Verdict : NON CONFORME

*(« CONFORME » = H6 confirmée : droiture locale plate, globale qui double. « NON CONFORME » = H6
réfutée ou mesure non concluante, avec les chiffres.)*

Signé : *(opérateur)*, *(date)* — rédigé par Hermes
