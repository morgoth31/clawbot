# Déploiement — P15 carte de référence persistante — 2026-12-08

| Champ | Valeur |
|---|---|
| Prompt | P15 |
| Tag déployé | `rel-P15` → `prod-20261208-p15-carte` (`<sha>`) |
| Tag de production précédent | `prod-20261123-c05a-rel` (`94eea8f`) |
| Construction propre (`check.sh --build`) | code 0 le 2026-12-08 (47 paquets, 3 min 27 s) |
| Paquets construits | `clawbot_common` |
| Unités redémarrées, dans l'ordre | `clawbot-slam` |
| Fichiers hors dépôt touchés | aucun (liens `/etc` inchangés, `daemon-reload` seulement) |
| Unités supprimées (liens à retirer) | aucune |
| État du robot requis | immobile ; l'opérateur ne touche pas au robot pendant le redémarrage |
| Indisponibilité estimée | 15 s (SLAM uniquement) |
| Sauvegarde | `~/clawbot_backups/<TS>/` |

## Contrôles attendus

| Contrôle | Commande | Attendu | Obtenu |
|---|---|---|---|
| Unité SLAM active | `systemctl is-active clawbot-slam` | active | active (après retour arrière) |
| Graphe rechargé | `journalctl -u clawbot-slam -n 30` | `Load From File …posegraph` | OK, deux fois |
| Carte identique | `analyse_carte_live.py 15` | 169 x 87, 5705/5223/482/19 | **ÉCHEC : 169 x 187, 8382/655** |
| TF complète | `tf_snapshot` | map -> odom -> base_link -> laser_link | chaîne présente, mais `map -> base` à 35,7° au lieu de 55,9° |
| Cadences C12 | `smoke_check.sh` | ≥ 90 % des références | conforme |
| Service de sauvegarde | `ros2 service list` | `/slam_toolbox/serialize_map` | présent avant retour arrière |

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

La carte reste dans `maps/` et `~/clawbot_maps/` : un retour arrière ne la supprime pas.

## Accord

- Demandé le 2026-12-08 à 20:35 : « Puis-je fusionner, taguer rel-P15, déployer et
  redémarrer clawbot-slam ? »
- Accordé par l'opérateur le 2026-12-08 : « oui tu peux ».

## Déroulé

| Heure | Action | Résultat |
|---|---|---|
| 2026-12-08 20:34 | check.sh unit avec télépération arrêtée | 917 passés, 2 échecs préexistants acceptés |
| 2026-12-08 20:38 | télépération redémarrée | active |
| 2026-12-08 20:39 | fusion dans main et tag `rel-P15` | 650f341 |
| 2026-12-08 20:40 | sauvegarde | `~/clawbot_backups/20261208-204002` (149 Mo) |
| 2026-12-08 20:40 | checkout production, tag `prod-20261208-p15-carte`, build `clawbot_common` | HEAD 650f341, module installé |
| 2026-12-08 20:40 | `daemon-reload` et redémarrage `clawbot-slam` | active, `Load From File` |
| 2026-12-08 20:41 | carte mesurée après rechargement | **169 x 187** au lieu de 169 x 87 |
| 2026-12-08 20:42 | essais de pose en domaine 99, sans scans | 169 x 87 avec 0,0,0 et avec la correction |
| 2026-12-08 20:43 | correction de `pose_initiale` et redéploiement | 169 x 105, puis 179 x 105 : matcher divergent |
| 2026-12-08 20:48 | test du mode `localization` en domaine 99 | 169 x 87 exact |
| 2026-12-08 20:49 | redéploiement en mode `localization` | **169 x 187 sur le robot**, `map -> base` 35,7° |
| 2026-12-08 20:49 | retour arrière vers `prod-20261123-c05a-rel` | 94eea8f, SLAM actif, smoke conforme |
| 2026-12-08 20:50 | tag `prod-20261208-p15-carte` supprimé | ne correspond plus à ce qui tourne |

## Conclusion

Revenu en arrière. Le `.posegraph` recharge bien le graphe, mais la grille rendue sur le
robot n'est pas celle de la carte sauvegardée : 169 x 187 au lieu de 169 x 87, avec
`map -> base_link` à 35,7° au lieu de 55,9°. Le même fichier, la même configuration et la
même pose rendent 169 x 87 en domaine 99 sans scans : c'est l'arrivée des scans réels qui
fait diverger le repère, en `mapping` comme en `localization`. La carte `.pgm/.yaml` reste
sauvegardée et versionnée, mais le rechargement automatique n'est pas déployable en l'état.
La production est revenue sur `prod-20261123-c05a-rel` ; SLAM est reparti sur une grille
fraîche et `smoke_check.sh` est conforme.
