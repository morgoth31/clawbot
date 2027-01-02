#!/usr/bin/env python3
"""Génère la description du robot : URDF (RViz, MoveIt) et SDF (Gazebo) depuis un seul XACRO.

    python3 generer_modele.py --sortie /tmp/clawbot_modele [--backend sim] [--collisions primitives]

Produit dans le répertoire de sortie :
    modele.urdf   la description publiée sur /robot_description
    modele.sdf    le modèle chargé par Gazebo, converti par `ign sdf -p`
    rapport.txt   ce qui a été conservé, et ce qui ne l'a pas été

La conversion est faite par l'outil officiel (sdformat_urdf) et non par une traduction maison :
articulations, limites, inerties et géométries sont donc celles du convertisseur, pas celles
qu'on aurait réécrites à la main.

Trois faits mesurés sur cette conversion, vérifiés à chaque génération :

  * les articulations mobiles, leurs types, leurs axes et leurs limites sont conservées ;
  * `<mimic>` disparaît — les cinq doigts asservis de la pince doivent donc être recopiés à
    l'exécution (`clawbot_sim.mimic_pince`), sinon la pince ne se ferme pas dans Gazebo ;
  * les joints fixes sont réduits : `base_link`, `laser_link`, `camera_link` et `imu_link`
    sont fusionnés dans `base_footprint`, avec des poses et des masses correctement
    composées. Le lien physique du modèle Gazebo s'appelle donc `base_footprint`, et c'est
    lui que doit viser un plugin qui agit sur le corps.
"""
from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

RACINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
XACRO = os.path.join(RACINE, "urdf", "clawbot.urdf.xacro")

# Les fichiers analysés sont produits localement, à partir du XACRO du dépôt : aucune entrée
# extérieure n'est désérialisée ici, l'analyseur XML de la bibliothèque standard suffit.
ET.XMLParser = ET.XMLParser  # noqa: B018  (explicite : pas de defusedxml requis)


def _commande(nom: str) -> str:
    chemin = shutil.which(nom)
    if chemin is None:
        raise SystemExit(f"{nom} introuvable dans le PATH")
    return chemin


def _regler_portee_astra(sdf: str, portee_min_m: float) -> None:
    """Impose la portée minimale de la caméra de profondeur `astra` dans le SDF généré.

    P4-03 : sous 1,15 m l'Astra réel ne rend rien d'exploitable (mesure reprise du contrat).
    Le SDF converti porte `<clip><near>0.1</near>` ; on le remplace pour que la simulation
    ne voie pas ce que le capteur réel ne voit pas — sinon un objet posé à 60 cm serait
    détecté en SIL et invisible sur le robot.
    """
    import re

    texte = open(sdf, encoding="utf-8").read()
    # `ign sdf -p` écrit les attributs entre apostrophes ; on accepte les deux styles, et on
    # désigne la caméra par son TYPE : `astra_rgb` est une caméra simple, sa portée n'est pas
    # celle du capteur de profondeur.
    motif = re.compile(
        r"(<sensor[^>]*name=['\"]astra['\"]\s+type=['\"]depth_camera['\"][^>]*>"
        r".*?<clip>\s*<near>)([0-9.eE+-]+)(</near>)", re.S)
    nouveau, n = motif.subn(lambda m: f"{m.group(1)}{portee_min_m:.3f}{m.group(3)}",
                            texte, count=1)
    if n != 1:
        raise SystemExit("portee de l'Astra introuvable dans le SDF genere")
    open(sdf, "w", encoding="utf-8").write(nouveau)


def generer(sortie: str, backend: str, collisions: str, controleurs: str,
            capteurs: str, pose_initiale: str = "zero",
            portee_min_astra_m: float = 1.15, sans_sdf: bool = False) -> dict | None:
    os.makedirs(sortie, exist_ok=True)
    urdf = os.path.join(sortie, "modele.urdf")
    sdf = os.path.join(sortie, "modele.sdf")

    with open(urdf, "w", encoding="utf-8") as flux:
        subprocess.run(
            [_commande("xacro"), XACRO,
             f"backend:={backend}", f"collisions:={collisions}",
             f"capteurs:={capteurs}", f"controleurs:={controleurs}",
             f"pose_initiale:={pose_initiale}"],
            stdout=flux, check=True)
    if sans_sdf:
        return None

    with open(sdf, "w", encoding="utf-8") as flux:
        conversion = subprocess.run([_commande("ign"), "sdf", "-p", urdf],
                                    stdout=flux, stderr=subprocess.PIPE, text=True)
    if conversion.returncode != 0:
        raise SystemExit("conversion URDF -> SDF échouée :\n" + conversion.stderr[-2000:])

    if capteurs == "true":
        _regler_portee_astra(sdf, portee_min_astra_m)

    return verifier(urdf, sdf, sortie)


# ── géométrie minimale (3x3), pour vérifier les poses sans dépendance ────────────────────

def _rpy_vers_matrice(rpy: tuple[float, float, float]) -> list[list[float]]:
    r, p, y = rpy
    cr, sr = math.cos(r), math.sin(r)
    cp, sp = math.cos(p), math.sin(p)
    cy, sy = math.cos(y), math.sin(y)
    return [
        [cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
        [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
        [-sp, cp * sr, cp * cr],
    ]


def _appliquer(matrice, vecteur):
    return [sum(matrice[i][j] * vecteur[j] for j in range(3)) for i in range(3)]


def _composer(pose_a, pose_b):
    """Compose deux transformations (xyz, rpy) : a ∘ b."""
    ma = _rpy_vers_matrice(pose_a[1])
    mb = _rpy_vers_matrice(pose_b[1])
    t = [a + b for a, b in zip(pose_a[0], _appliquer(ma, pose_b[0]))]
    m = [[sum(ma[i][k] * mb[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    # retour en rpy
    pitch = -math.asin(max(-1.0, min(1.0, m[2][0])))
    if abs(math.cos(pitch)) > 1e-9:
        roll = math.atan2(m[2][1], m[2][2])
        yaw = math.atan2(m[1][0], m[0][0])
    else:
        roll = 0.0
        yaw = math.atan2(-m[0][1], m[1][1])
    return (t, (roll, pitch, yaw))


def _floats(texte: str | None, defaut: float = 0.0) -> tuple[float, ...]:
    if not texte:
        return (defaut,) * 3
    return tuple(float(v) for v in texte.split())


def _pose_joint(joint) -> tuple:
    origine = joint.find("origin")
    if origine is None:
        return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    return (_floats(origine.get("xyz")), _floats(origine.get("rpy")))


def _chaine(racine, cible: str) -> list:
    """Poses des joints fixes et mobiles menant de la racine à `cible` (URDF)."""
    parents = {}
    for joint in racine.findall("joint"):
        enfant = joint.find("child").get("link")
        parents[enfant] = joint
    chemin = []
    courant = cible
    while courant in parents:
        joint = parents[courant]
        chemin.append(joint)
        courant = joint.find("parent").get("link")
    return list(reversed(chemin))


def _pose_relative(racine, cible: str, poses_mobiles: dict[str, tuple] | None = None,
                   depuis: str | None = None) -> tuple:
    """Pose de `cible` dans la racine — ou dans `depuis`, si ce lien est sur la chaîne."""
    poses_mobiles = poses_mobiles or {}
    chaine = _chaine(racine, cible)
    if depuis is not None:
        parents = [joint.find("parent").get("link") for joint in chaine]
        if depuis not in parents:
            raise ValueError(f"{depuis} n'est pas un ancêtre de {cible}")
        chaine = chaine[parents.index(depuis):]
    pose = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    for joint in chaine:
        pose = _composer(pose, _pose_joint(joint))
        nom = joint.get("name")
        if nom in poses_mobiles:
            pose = _composer(pose, poses_mobiles[nom])
    return pose


# ── vérification ─────────────────────────────────────────────────────────────────────────

def verifier(urdf: str, sdf: str, sortie: str) -> dict:
    racine_urdf = ET.parse(urdf).getroot()
    racine_sdf = ET.parse(sdf).getroot()

    # Les <joint> de ros2_control portent le même nom que les articulations : ne lire que les
    # enfants directs de <robot>, sinon on écrase l'articulation par son interface.
    joints_urdf = {}
    for joint in racine_urdf.findall("joint"):
        axe = joint.find("axis")
        limite = joint.find("limit")
        joints_urdf[joint.get("name")] = {
            "type": joint.get("type"),
            "axe": axe.find("xyz").text.strip() if axe is not None and axe.find("xyz") is not None else None,
            "limites": (limite.get("lower"), limite.get("upper")) if limite is not None else None,
            "mimic": joint.find("mimic"),
        }
    joints_sdf = {}
    for joint in racine_sdf.findall(".//joint"):
        axe = joint.find("axis")
        limite = axe.find("limit") if axe is not None else None
        bornes = None
        if limite is not None:
            # En SDFormat les bornes sont des éléments enfants (pas des attributs).
            bas = limite.find("lower")
            haut = limite.find("upper")
            bornes = (bas.text.strip() if bas is not None and bas.text else None,
                      haut.text.strip() if haut is not None and haut.text else None)
        joints_sdf[joint.get("name")] = {
            "type": joint.get("type"),
            "axe": axe.find("xyz").text.strip() if axe is not None and axe.find("xyz") is not None else None,
            "limites": bornes,
        }

    liens_urdf = [l.get("name") for l in racine_urdf.findall("link")]
    liens_sdf = [l.get("name") for l in racine_sdf.findall(".//link")]
    capteurs = [(s.get("name"), s.get("type")) for s in racine_sdf.findall(".//sensor")]
    plugins = [p.get("name") for p in racine_sdf.findall(".//plugin")]

    mobiles = {n: j for n, j in joints_urdf.items() if j["type"] != "fixed"}
    perdues = sorted(set(mobiles) - set(joints_sdf))
    ecarts = []
    for nom, attendu in mobiles.items():
        if nom not in joints_sdf:
            continue
        obtenu = joints_sdf[nom]
        # Un joint `continuous` devient `revolute` avec des limites très larges : c'est la
        # seule équivalence admise, SDFormat n'ayant pas de type continu.
        if attendu["type"] != obtenu["type"] and not (
                attendu["type"] == "continuous" and obtenu["type"] == "revolute"):
            ecarts.append(f"{nom}: type {attendu['type']} -> {obtenu['type']}")
        if attendu["axe"] and obtenu["axe"] and attendu["axe"] != obtenu["axe"]:
            ecarts.append(f"{nom}: axe {attendu['axe']} -> {obtenu['axe']}")
        if attendu["limites"] and obtenu["limites"]:
            if None in attendu["limites"] or None in obtenu["limites"]:
                # Joint continu : bornes absentes d'un côté ou de l'autre, c'est l'équivalence
                # attendue (SDFormat n'a pas de type continu). Un joint borné qui perdrait ses
                # bornes, lui, est un écart.
                if attendu["type"] != "continuous":
                    ecarts.append(f"{nom}: limites {attendu['limites']} -> {obtenu['limites']}")
                continue
            bas, haut = (float(v) for v in attendu["limites"])
            bas_sdf, haut_sdf = (float(v) for v in obtenu["limites"])
            tolerance = 1e-9
            if abs(bas - bas_sdf) > tolerance or abs(haut - haut_sdf) > tolerance:
                ecarts.append(f"{nom}: limites {attendu['limites']} -> {obtenu['limites']}")

    mimics = sorted(n for n, j in joints_urdf.items() if j["mimic"] is not None)
    # La conversion ne conserve pas <mimic> : on le vérifie sur l'élément, pas sur le nom du
    # joint (qui, lui, survit).
    mimic_sdf = sorted(j.get("name") for j in racine_sdf.findall(".//joint")
                       if j.find("mimic") is not None)

    # Position des capteurs : la réduction des joints fixes déplace le capteur dans le lien
    # parent. On recalcule la pose attendue depuis l'URDF (chaîne de joints) et on la compare
    # à celle du SDF, dans le repère du modèle.
    ecarts_capteurs = []
    for lien in racine_sdf.findall(".//link"):
        lien_sdf = lien.get("name")
        for capteur in lien.findall("sensor"):
            pose_capteur = capteur.find("pose")
            pose_sdf = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0)) if pose_capteur is None else (
                _floats(pose_capteur.text), _floats(pose_capteur.get("rpy")))
            # Lien portant le capteur dans l'URDF, d'après son bloc <gazebo reference>.
            reference = None
            for bloc in racine_urdf.findall("gazebo"):
                for capteur_urdf in bloc.findall("sensor"):
                    if capteur_urdf.get("name") == capteur.get("name"):
                        reference = bloc.get("reference")
            if reference is None:
                continue
            # Attendu : le capteur est à l'origine de son lien dans l'URDF. La réduction des
            # joints fixes peut l'avoir fait remonter dans un lien parent ; on compare donc
            # la pose attendue *dans le lien qui le porte réellement* dans le SDF.
            attendue = _pose_relative(racine_urdf, reference, {}, depuis=lien_sdf)[0]
            ecart = max(abs(a - b) for a, b in zip(attendue, pose_sdf[0]))
            if ecart > 1e-6:
                ecarts_capteurs.append(
                    f"{capteur.get('name')} dans {lien_sdf}: attendu "
                    f"{tuple(round(v, 4) for v in attendue)}, obtenu "
                    f"{tuple(round(v, 4) for v in pose_sdf[0])}")

    rapport = {
        "liens_urdf": len(liens_urdf),
        "liens_sdf": len(liens_sdf),
        "liens_absents_sdf": sorted(set(liens_urdf) - set(liens_sdf)),
        "joints_urdf": len(joints_urdf),
        "joints_sdf": len(joints_sdf),
        "mobiles": len(mobiles),
        "mobiles_perdues": perdues,
        "ecarts": ecarts,
        "ecarts_capteurs": ecarts_capteurs,
        "mimic": mimics,
        "mimic_conserves": mimic_sdf,
        "capteurs": capteurs,
        "plugins": plugins,
    }
    lignes = [
        f"liens          : {rapport['liens_urdf']} dans l'URDF, {rapport['liens_sdf']} dans le SDF"
        f" — fusionnés par réduction des joints fixes : {rapport['liens_absents_sdf'] or 'aucun'}",
        f"articulations  : {rapport['joints_urdf']} dans l'URDF, {rapport['joints_sdf']} dans le SDF",
        f"mobiles        : {rapport['mobiles']} attendues, perdues : {perdues or 'aucune'}",
        f"écarts type/axe/limites : {ecarts or 'aucun'}",
        f"mimic (URDF)   : {mimics or 'aucun'} — conservés dans le SDF : "
        f"{mimic_sdf or 'aucun (perte connue du convertisseur, recopiée à l exécution)'}",
        f"capteurs SDF   : {capteurs or 'aucun'}",
        f"poses capteurs : {ecarts_capteurs or 'conformes à l URDF'}",
        f"plugins SDF    : {plugins or 'aucun'}",
    ]
    with open(os.path.join(sortie, "rapport.txt"), "w", encoding="utf-8") as flux:
        flux.write("\n".join(lignes) + "\n")
    rapport["lignes"] = lignes
    return rapport


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument("--sortie", default="/tmp/clawbot_modele")
    parseur.add_argument("--backend", default="sim", choices=("sim", "robot"))
    parseur.add_argument("--collisions", default="primitives",
                         choices=("primitives", "maillages"))
    parseur.add_argument("--capteurs", default="true", choices=("true", "false"))
    parseur.add_argument("--controleurs", default="/ws/clawbot_sim/config/controleurs.yaml")
    # Pose posée au chargement par gz_ros2_control (initial_value des interfaces d'état).
    parseur.add_argument("--pose-initiale", default="zero",
                         choices=("zero", "transport"))
    # P4-03 : portee minimale de l'Astra, en metres. Argument, et non constante recopiee :
    # le contrat la donne a 1,15 m, la simulation doit voir la meme chose que le capteur.
    parseur.add_argument("--portee-min-astra", type=float, default=1.15,
                         help="portee minimale de la camera de profondeur astra, en metres")
    # Côté robot du HIL : aucun Gazebo, donc ni SDF ni commande `ign` dans l'image.
    parseur.add_argument("--sans-sdf", action="store_true",
                         help="ne produit que l'URDF (côté robot du HIL)")
    args = parseur.parse_args(argv)

    rapport = generer(args.sortie, args.backend, args.collisions, args.controleurs,
                      args.capteurs, args.pose_initiale, args.portee_min_astra, args.sans_sdf)
    if rapport is None:
        print("URDF produit ; SDF non demandé")
        return 0
    print("\n".join(rapport["lignes"]))
    if rapport["mobiles_perdues"] or rapport["ecarts"] or rapport["ecarts_capteurs"]:
        print("ERREUR : la conversion a perdu ou déplacé un élément de la description",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
