# AGENTS.md — Instructions d'ingénierie Clawbot X3 Plus (Dépôt candidat DEV)

Ce fichier guide **Hermes** (et tout agent de développement) travaillant dans ce dépôt candidat (`integration/V2.1`).

## 1. Règles absolues (Non négociables)
1. **Ne modifie JAMAIS `/home/jetson/clawbot` (PROD)** ni `/etc/systemd/system`. Travaille uniquement sur des branches `feature/CB-xxx` ou `fix/CB-xxx` issues de `integration/V2.1`.
2. **Ne lance JAMAIS d'actionneur, de mouvement, ni `/dev/ttyUSB*`**. La porte **G1** reste fermée tant que l'opérateur ne l'a pas explicitement ouverte.
3. **N'utilise JAMAIS `ROS_DOMAIN_ID=28`** (production). Utilise `ROS_DOMAIN_ID=98` (unitaires) ou `99` (intégration).
4. **Ne supprime ni ne relaxe JAMAIS un test ou un seuil de sûreté** (`thresholds.py`, `test_cb020*`, `test_cb021*`, `test_cb030*`, `test_cb031*`, `test_cb033*`, `test_cb040*`) pour faire passer la CI.
5. **Une position commandée (`/arm/joint_states`) n'est JAMAIS une mesure physique.**

## 2. Cartographie rapide des packages critiques
- `clawbot_safety/clawbot_safety/` :
  - `safety_core.py` : machine d'état S1 (`BOOT_INHIBITED`, `SafetyAuthority`, auth jeton, deadman, inhibition holonome).
  - `arm_guard.py` + `arm_guard_node.py` : filtre unique `/arm/servo_cmd_req` → `/arm/servo_cmd_safe` (interverrouillage base + fraîcheur `/safety/state`).
  - `arm_proprioception.py` : 6 servos mesurés (`MEASURED/COMMANDED/INVALID/STALE/UNKNOWN`).
  - `base_proprioception.py` : IMU (`cov0`, âge acq vs rx), scan vide, batterie (sans SOC).
  - `arbitrator.py` : nœud ROS 2 autorité unique base (câblé sur `safety_core` + proprioception).
  - `evolution_classifier.py` : classificateur déterministe A/B/C/D + `build_dependency_graph()` AST.
  - `robot_state_manager.py` : RSM lecture seule (`to_mcp_snapshot()`) + `AutoDiagnosticEngine`.
- `clawbot_base_driver/` : pilote MCU unique (`/cmd_vel_safe`, `/arm/servo_cmd_safe`, `cmd_scaling.py`).
- `clawbot_arm_controller/` : contrôleur trajectoire bras (`config/arm_controller.yaml` → `/arm/servo_cmd_req`).
- `clawbot_maint/clawbot_maint_ctl.py` : orchestrateur DEV/TEST (`classify`, `test`).
- `bridge_mcp/` & `clawbot_mcp/` : passerelles MCP (à unifier en S06).
- `clawbot_health/`, `clawbot_capabilities/`, `clawbot_director/`, `clawbot_executive/` : santé, capacités, missions.

## 3. Commandes autorisées (après qualification du jalon `E_READY`)
```bash
# 1. Classifier ton diff selon la politique A/B/C/D (avec graphe AST)
python3 clawbot_maint/clawbot_maint_ctl.py classify --base 94eea8f

# 2. Vérifier le lint statique (0 nouvelle alerte autorisée)
python3 -m flake8 --max-line-length=120 --extend-ignore=E203,W503 <fichiers_modifies>

# 3. Exécuter les tests dans le runner CI Docker isolé (une fois E_READY qualifié)
sudo /usr/local/sbin/clawbot-ci-run --self-check-isolation
sudo /usr/local/sbin/clawbot-ci-run --run-verified
```
*Tant que `/usr/local/sbin/clawbot-ci-run` n'est pas installé (`E_READY` non validé), n'exécute PAS de code candidat dans un shell exposant `/dev/ttyUSB*`.*

## 4. Flux TDD obligatoire (par ticket `CB-xxx`)
1. Créer branche `feature/CB-xxx-...` depuis `integration/V2.1`.
2. Identifier les exigences dans `/home/jetson/clawbot-e/docs/architecture/CLAWBOT_SPECIFICATION_V2.1.md`.
3. Écrire le test qui échoue (RED) → implémenter le minimum propre (GREEN) → vérifier `flake8` = 0 → exécuter `clawbot-ci-run --run-verified`.
4. Classer le changement (`clawbot_maint_ctl.py classify`). **Si Catégorie D : escalade obligatoire** (revue indépendante / Antigravity / opérateur).

## 5. Escalade obligatoire vers expert / opérateur
Escalade **immédiatement** sans improviser si :
- La classification renvoie **Catégorie D** (protections S0/S1, seuils, permissions, SROS2, `clawbot_safety/`, `clawbot_base_driver/`, `services/`, `urdf/`, CI).
- Une opération nécessite `sudo` (hors `clawbot-ci-run`), une installation hôte, un accès `/dev/ttyUSB*` ou un essai physique (`T4`/`T5`).
- Un test critique échoue sans cause évidente ou un conflit de spécification apparaît.

Référence détaillée : `/home/jetson/clawbot-e/docs/development/HANDOVER_HERMES.md`.
