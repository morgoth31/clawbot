"""Répartition des nœuds entre la station et le robot (bloc 4, HIL).

Une seule source de vérité : `PARTITION`. `sim.launch.py` s'en sert pour décider ce qu'il
lance selon `cote:=tout|station|robot`, et `test_cotes.py` s'en sert pour vérifier que les
trois valeurs décrivent bien l'ensemble des nœuds, sans doublon ni oubli.

Règle de partage (plan de nuit, bloc 4) :

  - **station** : tout ce qui simule — Gazebo, son pont, la pose du modèle, les capteurs et
    servos factices, les contrôleurs, et la carte moteurs simulée ;
  - **robot** : tout ce qui décide ou garde — S1 (arbitre et état), les réflexes, le garde
    du bras et son serveur de trajectoire, l'EKF, l'arbre TF, l'exécutif et les capacités ;
  - **perception** : côté robot, mais désactivable d'un seul argument (`perception:=false`).

`tf_odom` est côté station : ce nœud est le mode dégradé qui recopie l'odométrie brute de la
simulation quand l'EKF n'est pas disponible ; il n'a aucun sens sur le robot, où l'EKF est
présent.
"""
from __future__ import annotations

TOUT = "tout"
STATION = "station"
ROBOT = "robot"
COTES = (TOUT, STATION, ROBOT)

#: Nœud (exécutable) -> côté. Les nœuds d'interface pure (rviz) ne sont ni l'un ni l'autre :
#: ils restent pilotés par leurs propres arguments (`rviz:=true|false`).
PARTITION = {
    # --- station : la simulation et ses capteurs factices -------------------------------
    "gzserver": STATION,
    "gzclient": STATION,
    "poser_robot": STATION,
    "ros_gz_bridge": STATION,
    "scan_cadre": STATION,
    "capteurs_factices": STATION,
    "servos_simules": STATION,
    "mimic_pince": STATION,
    "materiel_factice": STATION,
    "spawner": STATION,
    "tf_odom": STATION,
    "mcu_simule": STATION,
    # --- robot : ce qui décide, garde et observe ----------------------------------------
    "arbitrator": ROBOT,
    "authority": ROBOT,
    "reflex_translation_node": ROBOT,
    "arm_guard": ROBOT,
    "arm_trajectory_server": ROBOT,
    "ekf_node": ROBOT,
    "robot_state_publisher": ROBOT,
    "skill_server": ROBOT,
    "mission_executive": ROBOT,
    "gestionnaire": ROBOT,
    "perception_balle": ROBOT,
}

#: Nœuds qui ne sont ni station ni robot : interface de visualisation, pilotée par
#: `rviz:=true|false`. Justifiés ici pour que l'oubli soit impossible.
HORS_PARTITION = ("rviz2",)


def cote_de(executable: str) -> str:
    """Côté d'un nœud, ou lève : un nœud non classé doit faire échouer, pas être ignoré."""
    try:
        return PARTITION[executable]
    except KeyError:
        raise KeyError(f"nœud non classé pour le partage station/robot : {executable!r}") from None


def lance(executable: str, cote: str) -> bool:
    """Vrai si ce nœud doit être lancé pour la valeur de `cote` demandée."""
    if executable in HORS_PARTITION:
        return cote == TOUT
    if cote == TOUT:
        return True
    return cote_de(executable) == cote


def noeuds(cote: str) -> list[str]:
    """Liste triée des nœuds lancés pour une valeur de `cote`."""
    if cote not in COTES:
        raise ValueError(f"cote inconnu : {cote!r} (attendu {COTES})")
    tous = list(PARTITION) + list(HORS_PARTITION)
    return sorted(n for n in tous if lance(n, cote))
