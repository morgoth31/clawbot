# Déploiement — P15b volet A carte sans rechargement — 2026-12-08

| Champ | Valeur |
|---|---|
| Prompt | P15b |
| Tag déployé | `rel-P15b` → `prod-20261208-p15b-carte` (`<sha>`) |
| Tag de production précédent | `prod-20261123-c05a-rel` (`94eea8f`) |
| Construction propre (`check.sh --build`) | code 0 le 2026-12-08 (47 paquets, 3 min 22 s) |
| Paquets construits | `clawbot_common` |
| Unités redémarrées, dans l'ordre | `clawbot-slam` |
| Fichiers hors dépôt touchés | `/var/lib/clawbot/maps/maison_20261208/` (données, pas `/etc`) |
| Unités supprimées (liens à retirer) | aucune |
| État du robot requis | immobile ; aucun mouvement de base, bras ou pince |
| Indisponibilité estimée | 15 s (SLAM uniquement) |
| Sauvegarde | `~/clawbot_backups/<TS>/` |

## Contrôles attendus

| Contrôle | Commande | Attendu | Obtenu |
|---|---|---|---|
| Unité SLAM active | `systemctl is-active clawbot-slam` | active | |
| Aucun rechargement | `ros2 param get /slam_toolbox map_file_name` | Parameter not set | |
| Aucune pose initiale | `ros2 param get /slam_toolbox map_start_pose` | Parameter not set | |
| Grille neuve | `analyse_carte_live.py 15` | dimensions de la nouvelle session, pas 169 x 87 | |
| Référence intacte | `md5sum maps/maison_20261208.pgm` | `5b19255c83e4821108ae783341967b11` | |
| Cadences C12 | `smoke_check.sh` | ≥ 90 % des références | |
| Unités en échec | `systemctl --failed` | aucune unité du robot | |

## Retour arrière

```bash
TS=<TS>
B=~/clawbot_backups/$TS
cd /home/jetson/clawbot
git -c advice.detachedHead=false checkout --detach $(cat $B/commit_precedent.txt)
rm -rf install && tar -C /home/jetson/clawbot -xzf $B/install.tgz
sudo systemctl daemon-reload
sudo systemctl restart clawbot-slam
bash ~/.hermes/skills/clawbot/clawbot-deploy/scripts/smoke_check.sh
```

La carte de référence et `/var/lib/clawbot/maps/maison_20261208/` ne sont jamais
supprimées par le retour arrière.

## Accord

- Demandé le 2026-12-08 à 00:05 : « Puis-je arrêter la télépération pour le check
  officiel, puis fusionner, taguer rel-P15b, déployer et redémarrer clawbot-slam ? »
- Réponse :

## Déroulé

| Heure | Action | Résultat |
|---|---|---|
| 2026-12-08 23:57 | essai réel de l'outil avec un nom jetable | A7 + meta + poses, aucun redémarrage |
| 2026-12-08 00:03 | `check.sh --build` | 47 paquets, code 0 |
| | check unit avec télépération arrêtée | |
| | fusion et tag `rel-P15b` | |
| | sauvegarde | |
| | checkout production, build `clawbot_common` | |
| | `daemon-reload`, redémarrage `clawbot-slam` | |
| | contrôles | |

## Conclusion

À compléter après les contrôles.
