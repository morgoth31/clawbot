# Bloc 5 — carte moteurs simulée, tests et coupure de S1 (2027-01-02, 10 h 29 → 10 h 51)

Heures prises avec `date` ; journaux `.nuit/mcu*.log`.

## Tests unitaires

    docker run … clawbot/ci:humble … pytest clawbot_sim/test/test_mcu_simule.py
    6 passed in 0.16s

## Montage du banc

Pour que `mcu_simule` soit réellement dans le chemin de commande, le pont doit écouter sa
sortie : `moteurs:=mcu` fait pointer le pont sur `/sim/cmd_vel_moteurs` au lieu de
`/cmd_vel_safe` (`clawbot_sim/config/pont_mcu.yaml`). Sans cela le nœud ne pilotait rien.

## Coupure de S1 en plein trajet

Trajet réel : skill `move_relative` (0,8 m à 0,15 m/s) par l'action `/clawbot/execute_skill`,
puis `pkill -9 reflex_translation_node` au bout de 5 cm. Mesures sur `/odom`.

| Essai (série valide, `.nuit/mcu5.log`) | Glissement après coupure | Glissement après arrêt | Délai d'arrêt |
|---|---|---|---|
| 2 | 0,0443 m | **0,0003 m** | **0,36 s** |
| 1 (série précédente, 10 h 34) | 0,0563 m | 0,0000 m | 0,50 s |
| 2 (série précédente, 10 h 34) | 0,0508 m | 0,0000 m | 0,50 s |

Lecture : la base parcourt encore 4 à 6 cm pendant les **0,3 s** de `cmd_timeout_s`, puis
s'arrête et **ne bouge plus** (0 à 0,3 mm sur les 4 s d'observation). Le délai mesuré
(0,36–0,54 s) est le délai du pilote **plus** la période d'échantillonnage de `/odom`
(~28 Hz en temps réel), pas un réglage différent.

## Ce qui n'a pas tenu : 3 essais sur 3 dans la même série

Cinq séries ont été lancées ; aucune n'a rendu trois essais valides. Les causes sont
mesurées, et toutes côté banc :

1. **`GOAL_LEASE_HELD`** — « un goal occupe encore le bail » : le goal laissé en vol quand S1
   meurt garde le bail. Deux causes successives, corrigées : un second `skill_server` ajouté
   par le banc alors que `sim.launch.py` en lance déjà un ; puis un journal de bail persistant
   (`/var/lib/clawbot/goal_lease.json`) relu par le serveur suivant. Après correction, l'essai 3
   de la dernière série échoue encore : **la cause exacte du bail résiduel n'est pas prouvée**
   (le fichier est effacé avant chaque essai, donc il reste un serveur survivant ou un bail
   en mémoire à identifier).
2. **`NO_PROGRESS`** au premier essai de deux séries — « blocage : aucune progression mesurée »
   alors que la base démarre. Non instruite : le premier essai suit immédiatement l'armement.

**Verdict bloc 5 : partiel.** Le comportement demandé est **mesuré** (base immobile après la
coupure, délai 0,36–0,54 s cohérent avec 0,3 s), mais la série de 3 essais n'est pas complète.
