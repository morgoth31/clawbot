"""Le partage station/robot couvre tous les nœuds de sim.launch.py, sans doublon (bloc 4).

Le critère du plan : « un test liste les nœuds des trois valeurs ; station + robot = tout ».
Le test lit la liste réelle des exécutables dans `sim.launch.py` — pas une liste recopiée —
pour qu'un nœud ajouté au lancement sans être classé fasse échouer la suite.
"""
import re
from pathlib import Path

import pytest

from clawbot_sim.cotes import (COTES, HORS_PARTITION, PARTITION, ROBOT, STATION, TOUT,
                               cote_de, lance, noeuds)

LANCEUR = Path(__file__).resolve().parents[1] / "launch" / "sim.launch.py"


def executables_du_lanceur() -> set[str]:
    """Exécutables réellement cités par sim.launch.py (Node et commandes comprises)."""
    texte = LANCEUR.read_text(encoding="utf-8")
    trouves = set(re.findall(r'executable="([a-z0-9_]+)"', texte))
    # Le nœud Gazebo peut être lancé par une commande (`ros2 launch ros_gz_sim`) : on
    # ajoute ceux que le fichier nomme explicitement dans ses commentaires de structure.
    # Gazebo est lancé par `ign gazebo` (serveur et interface) : les deux noms de la
    # partition décrivent ce même processus, ils ne figurent donc pas tels quels.
    if re.search(r'"ign",\s*"gazebo"', texte):
        trouves.update(("gzserver", "gzclient"))
    if "poser_robot.sh" in texte:
        trouves.add("poser_robot")
    # Le pont est lancé par une commande (`ros2 run ros_gz_bridge parameter_bridge`), et
    # Gazebo par `ign gazebo` : aucun des deux ne passe par `executable=`.
    if "parameter_bridge" in texte:
        trouves.add("ros_gz_bridge")
    return trouves


def test_tout_couvre_station_et_robot():
    assert set(noeuds(TOUT)) == set(noeuds(STATION)) | set(noeuds(ROBOT)) | set(HORS_PARTITION)


def test_station_et_robot_sont_disjoints():
    commun = set(noeuds(STATION)) & set(noeuds(ROBOT))
    assert not commun, f"nœuds présents des deux côtés : {sorted(commun)}"


def test_aucun_noeud_du_lanceur_n_est_oublie():
    du_lanceur = executables_du_lanceur()
    classes = set(PARTITION) | set(HORS_PARTITION)
    oublies = du_lanceur - classes
    assert not oublies, f"nœuds du lanceur non classés : {sorted(oublies)}"


def test_aucune_entree_de_partition_n_est_fantome():
    """Une entrée qui ne correspond à aucun nœud du lanceur est une dette silencieuse."""
    fantomes = set(PARTITION) - executables_du_lanceur()
    assert not fantomes, f"entrées sans nœud correspondant : {sorted(fantomes)}"


def test_les_cotes_inconnus_sont_refuses():
    with pytest.raises(ValueError):
        noeuds("milieu")
    with pytest.raises(KeyError):
        cote_de("nexiste_pas")


def test_station_ne_lance_rien_du_robot_et_reciproquement():
    for nom in noeuds(STATION):
        assert cote_de(nom) == STATION
    for nom in noeuds(ROBOT):
        assert cote_de(nom) == ROBOT


def test_le_garde_et_la_surete_sont_cote_robot():
    """Le partage HIL n'a de sens que si S1 et le garde du bras sont sur le robot."""
    for nom in ("arbitrator", "authority", "arm_guard", "arm_trajectory_server", "ekf_node"):
        assert cote_de(nom) == ROBOT, f"{nom} doit être côté robot"


def test_la_simulation_et_ses_capteurs_sont_cote_station():
    for nom in ("gzserver", "ros_gz_bridge", "capteurs_factices", "servos_simules",
                "mcu_simule", "spawner"):
        assert cote_de(nom) == STATION, f"{nom} doit être côté station"


def test_lance_respecte_le_cote_demande():
    assert lance("arbitrator", TOUT) and lance("arbitrator", ROBOT)
    assert not lance("arbitrator", STATION)
    assert lance("gzserver", TOUT) and lance("gzserver", STATION)
    assert not lance("gzserver", ROBOT)
    assert COTES == (TOUT, STATION, ROBOT)
