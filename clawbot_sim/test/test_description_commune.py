"""Invariants de la description commune du robot.

Ces tests portent sur la description *générée* (XACRO -> URDF -> SDF) et non sur le fichier
XACRO lui-même : c'est la sortie réelle qui est publiée et simulée. Ils sont sautés si
`xacro` ou `ign` ne sont pas disponibles dans l'environnement d'exécution.
"""
from __future__ import annotations

import math
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GENERATEUR = os.path.join(RACINE, "clawbot_sim", "scripts", "generer_modele.py")

pytestmark = pytest.mark.skipif(
    shutil.which("xacro") is None or shutil.which("ign") is None,
    reason="xacro et ign sont nécessaires pour générer la description")


@pytest.fixture(scope="module")
def modeles(tmp_path_factory):
    sortie = str(tmp_path_factory.mktemp("modele"))
    resultat = subprocess.run(
        [sys.executable, GENERATEUR, "--sortie", sortie, "--backend", "sim",
         "--collisions", "primitives"],
        capture_output=True, text=True)
    assert resultat.returncode == 0, resultat.stdout + resultat.stderr
    return sortie


def _rotation(rpy):
    r, p, y = rpy
    cr, sr = math.cos(r), math.sin(r)
    cp, sp = math.cos(p), math.sin(p)
    cy, sy = math.cos(y), math.sin(y)
    return [
        [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
        [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
        [-sp, cp * sr, cp * cr],
    ]


def _appliquer(m, v):
    return [sum(m[i][j] * v[j] for j in range(3)) for i in range(3)]


def _joints(chemin):
    racine = ET.parse(chemin).getroot()
    return {j.get("name"): j for j in racine.findall("joint")}


def _chaine(joints, cible):
    parents = {j.find("child").get("link"): j for j in joints.values()}
    chemin, courant = [], cible
    while courant in parents:
        chemin.append(parents[courant])
        courant = parents[courant].find("parent").get("link")
    return list(reversed(chemin))


def _axe_dans_base(joints, nom_joint, poses=None):
    """Direction de l'axe d'une articulation, exprimée dans le repère de base_footprint."""
    poses = poses or {}
    rotation = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    for joint in _chaine(joints, joints[nom_joint].find("child").get("link")):
        origine = joint.find("origin")
        if origine is not None:
            rotation = _produit(rotation, _rotation(tuple(float(v) for v in origine.get("rpy", "0 0 0").split())))
        if joint.get("name") in poses:
            rotation = _produit(rotation, _rotation(poses[joint.get("name")]))
        if joint.get("name") == nom_joint:
            axe = joint.find("axis")
            # URDF : l'axe est un attribut ; SDF : un élément enfant. Le test lit l'URDF.
            valeur = axe.get("xyz") if axe.get("xyz") else axe.find("xyz").text
            return _appliquer(rotation, [float(a) for a in valeur.split()])
    raise AssertionError(f"{nom_joint} introuvable")


def _produit(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _pose_dans(joints, cible, depuis, poses=None):
    """Translation de `cible` vue depuis le lien `depuis` (rotations incluses)."""
    poses = poses or {}
    rotation = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    position = [0.0, 0.0, 0.0]
    for joint in _chaine(joints, cible):
        origine = joint.find("origin")
        xyz = [float(v) for v in (origine.get("xyz", "0 0 0") if origine is not None else "0 0 0").split()]
        rpy = [float(v) for v in (origine.get("rpy", "0 0 0") if origine is not None else "0 0 0").split()]
        decalage = _appliquer(rotation, xyz)
        position = [a + b for a, b in zip(position, decalage)]
        rotation = _produit(rotation, _rotation(rpy))
        if joint.get("name") in poses:
            rotation = _produit(rotation, _rotation(poses[joint.get("name")]))
    return position


def test_cinq_articulations_de_bras(modeles):
    joints = _joints(os.path.join(modeles, "modele.urdf"))
    noms = [n for n in joints if n.startswith("arm_joint")]
    assert sorted(noms) == [f"arm_joint{i}" for i in range(1, 6)]
    for nom in noms:
        assert joints[nom].get("type") == "revolute"


def test_axes_physiques_dans_le_repere_de_base(modeles):
    """Un lacet est vertical, une élévation est horizontale, le poignet tourne autour du bras.

    Vérifier les axes « dans leur repère respectif » ne dit rien : c'est leur direction une
    fois ramenée dans la base qui décide du mouvement obtenu. Un signe inversé sur arm_joint1
    ne se voit pas dans l'URDF et fait tourner le bras à l'envers.
    """
    joints = _joints(os.path.join(modeles, "modele.urdf"))

    def direction(nom):
        vecteur = _axe_dans_base(joints, nom)
        norme = math.sqrt(sum(v * v for v in vecteur))
        return [v / norme for v in vecteur]

    vertical = direction("arm_joint1")
    assert abs(vertical[2]) > 0.99, f"arm_joint1 devrait être un lacet vertical : {vertical}"

    for nom in ("arm_joint2", "arm_joint3", "arm_joint4"):
        vecteur = direction(nom)
        assert abs(vecteur[2]) < 0.01, f"{nom} devrait être horizontal (élévation) : {vecteur}"

    # arm_joint5 est le roulis du poignet : sa rotation doit être distincte de celles des
    # trois élévations, sinon le poignet ne peut pas orienter la pince. On ne suppose pas sa
    # direction — à la configuration zéro elle est verticale — on vérifie seulement qu'elle
    # n'est colinéaire à aucune des élévations.
    axe5 = direction("arm_joint5")
    for nom in ("arm_joint2", "arm_joint3", "arm_joint4"):
        produit = abs(sum(a * b for a, b in zip(axe5, direction(nom))))
        assert produit < 0.99, f"arm_joint5 colinéaire à {nom} (|cos| = {produit:.3f})"


def test_point_de_prehension_entre_les_mors(modeles):
    """Le point de préhension est le milieu du segment entre les deux extrémités de mors.

    Il est calculé à partir de la description, pas choisi : si quelqu'un déplace un doigt sans
    mettre à jour ce repère, la saisie visera à côté sans qu'aucun test de mouvement ne le
    dise.
    """
    joints = _joints(os.path.join(modeles, "modele.urdf"))
    # Extrémité de chaque mors : bord du maillage (0,0361 m) dans le repère du doigt.
    bout_r = _pose_dans(joints, "rlink3", "arm_link5")
    bout_l = _pose_dans(joints, "llink3", "arm_link5")
    milieu = [(a + b) / 2 for a, b in zip(bout_r, bout_l)]
    declare = _pose_dans(joints, "point_prehension", "arm_link5")
    ecart = max(abs(a - b) for a, b in zip(milieu, declare))
    assert ecart < 0.04, (
        f"point de préhension {declare} loin du milieu des mors {milieu} (écart {ecart:.3f} m)")


def test_pince_asservie_conservee_puis_commandee(modeles):
    """Cinq doigts asservis : présents dans la description, absents du SDF, recopiés à part."""
    urdf = _joints(os.path.join(modeles, "modele.urdf"))
    asservis = {n: j for n, j in urdf.items() if j.find("mimic") is not None}
    assert sorted(asservis) == ["llink_joint1", "llink_joint2", "llink_joint3",
                               "rlink_joint2", "rlink_joint3"]
    for joint in asservis.values():
        assert joint.find("mimic").get("joint") == "grip_joint"

    # La conversion perd <mimic> : c'est mesuré ici, et c'est la raison d'être du nœud de
    # recopie. Si un jour le convertisseur le conserve, ce test le dira.
    racine_sdf = ET.parse(os.path.join(modeles, "modele.sdf")).getroot()
    assert not [j for j in racine_sdf.findall(".//joint") if j.find("mimic") is not None]


def test_signes_de_recopie_de_la_pince(modeles):
    """Les multiplicateurs lus par le nœud doivent être ceux de la description."""
    sys.path.insert(0, os.path.join(RACINE, "clawbot_sim"))
    from clawbot_sim.mimic_pince import multiplicateurs, positions_doigts

    with open(os.path.join(modeles, "modele.urdf"), encoding="utf-8") as flux:
        table = multiplicateurs(flux.read())
    assert table == {"rlink_joint2": -1.0, "rlink_joint3": 1.0,
                     "llink_joint1": -1.0, "llink_joint2": 1.0, "llink_joint3": -1.0}

    ordre = ["rlink_joint2", "rlink_joint3", "llink_joint1", "llink_joint2", "llink_joint3"]
    assert positions_doigts(-0.5, table, ordre) == [0.5, -0.5, 0.5, -0.5, 0.5]
    # L'ordre du vecteur suit le contrôleur, pas l'ordre alphabétique du dictionnaire.
    assert positions_doigts(1.0, table, list(reversed(ordre))) == [-1.0, 1.0, -1.0, 1.0, -1.0]


def test_capteurs_presents_dans_le_sdf(modeles):
    racine = ET.parse(os.path.join(modeles, "modele.sdf")).getroot()
    capteurs = {s.get("name"): s.get("type") for s in racine.findall(".//sensor")}
    assert capteurs == {"lidar": "gpu_lidar", "imu": "imu", "astra": "depth_camera",
                        "astra_rgb": "camera", "wrist_camera": "camera"}


def test_pose_de_transport_aux_interfaces_detat(tmp_path):
    """`--pose-initiale transport` : chaque initial_value vaut la pose d'arm_controller.yaml.

    Les cinq axes du bras et la pince reprennent `initial_positions` et
    `initial_grip_position` ; chaque doigt asservi vaut la pince × SON multiplicateur
    <mimic> lu dans l'URDF généré — jamais un nombre recopié à la main. L'analyseur XML
    standard suffit : le fichier est généré localement depuis le XACRO du dépôt (même
    règle que generer_modele.py).
    """
    sortie = str(tmp_path / "transport")
    resultat = subprocess.run(
        [sys.executable, GENERATEUR, "--sortie", sortie, "--backend", "sim",
         "--collisions", "primitives", "--pose-initiale", "transport"],
        capture_output=True, text=True)
    assert resultat.returncode == 0, resultat.stdout + resultat.stderr

    import yaml
    cfg = yaml.safe_load(
        open(os.path.join(RACINE, "clawbot_arm_controller", "config",
                          "arm_controller.yaml"), encoding="utf-8")
    )["arm_trajectory_server"]["ros__parameters"]
    attendu = dict(zip(cfg["arm_joints"], (float(v) for v in cfg["initial_positions"])))
    attendu["grip_joint"] = float(cfg["initial_grip_position"])

    racine = ET.parse(os.path.join(sortie, "modele.urdf")).getroot()
    for joint in racine.findall("joint"):
        mimic = joint.find("mimic")
        if mimic is not None:
            attendu[joint.get("name")] = (float(cfg["initial_grip_position"])
                                          * float(mimic.get("multiplier")))

    init = {j.get("name"): float(j.find("state_interface/param").text)
            for j in racine.findall(".//ros2_control/joint")}
    assert len(init) == 11, f"onze articulations attendues, obtenu : {sorted(init)}"
    for nom, valeur in attendu.items():
        assert init[nom] == pytest.approx(valeur), f"{nom} : {init[nom]} != {valeur}"
    # Les cinq axes du bras sont exactement la cible de preparer_transport_sim.py :
    # nés dans cette pose, le bras y est déjà mesuré au repos, aucune trajectoire n'est
    # envoyée. La conversion rad -> degrés de servo est celle d'etat_bras_sim.
    sys.path.insert(0, os.path.join(RACINE, "clawbot_sim"))
    from clawbot_sim.etat_bras_sim import angles_depuis_joints, charger_specs
    specs = charger_specs(os.path.join(RACINE, "clawbot_arm_controller", "config",
                                       "arm_controller.yaml"))
    degres = angles_depuis_joints(list(attendu)[:5] + ["grip_joint"],
                                  [attendu[n] for n in list(attendu)[:5]]
                                  + [attendu["grip_joint"]], specs)
    assert degres == [90, 180, 0, 0, 90, 149]
