"""Compare la pose des liens entre Gazebo et l'arbre TF, pour une même configuration.

    python3 verifier_pose_liens.py arm_link5 point_prehension

Lit la pose de chaque lien dans Gazebo (`ign model -m clawbot --link`) et la compare à celle
que donne TF (`base_footprint -> lien`, publiée par robot_state_publisher depuis la même
description). Un écart non nul signale soit une description divergente, soit un /joint_states
qui ne reflète pas le modèle simulé.

Sortie : une ligne par lien, écart de position en millimètres, code retour 1 si un écart
dépasse la tolérance (2 mm).
"""
from __future__ import annotations

import re
import subprocess
import sys

import rclpy
from rclpy.node import Node
from tf2_ros import Buffer, TransformListener

MODELE = "clawbot"
TOLERANCE_M = 0.002


def poses_gazebo() -> dict[str, tuple[float, float, float]]:
    """{lien: (x, y, z)} relatifs au modèle, lus dans la sortie de `ign model`."""
    sortie = subprocess.run(["ign", "model", "-m", MODELE, "--link"],
                            capture_output=True, text=True).stdout
    poses: dict[str, tuple[float, float, float]] = {}
    lien = None
    attendre_pose = False
    for ligne in sortie.splitlines():
        nom = re.match(r"\s*-\s*Name:\s*(\S+)", ligne)
        if nom:
            lien = nom.group(1)
            attendre_pose = False
            continue
        if lien and "Pose [ XYZ" in ligne:
            attendre_pose = True
            continue
        if attendre_pose and lien:
            valeurs = re.findall(r"-?\d+\.\d+", ligne)
            if len(valeurs) >= 3:
                poses[lien] = tuple(float(v) for v in valeurs[:3])
            attendre_pose = False
    return poses


def poses_tf(liens: list[str]) -> dict[str, tuple[float, float, float]]:
    rclpy.init()
    noeud = Node("verif_pose_liens")
    tampon = Buffer()
    TransformListener(tampon, noeud)
    resultat: dict[str, tuple[float, float, float]] = {}
    import time
    limite = time.time() + 15.0
    while time.time() < limite and len(resultat) < len(liens):
        rclpy.spin_once(noeud, timeout_sec=0.2)
        for lien in liens:
            if lien in resultat:
                continue
            try:
                t = tampon.lookup_transform("base_footprint", lien, rclpy.time.Time())
            except Exception:  # noqa: BLE001 — transform indisponible : on réessaie
                continue
            resultat[lien] = (t.transform.translation.x, t.transform.translation.y,
                              t.transform.translation.z)
    noeud.destroy_node()
    rclpy.try_shutdown()
    return resultat


def main(argv: list[str]) -> int:
    liens = argv[1:] or ["arm_link5", "point_prehension"]
    # Gazebo exprime les poses dans le repère du modèle ; base_footprint y est à l'origine
    # (le modèle est posé à z=0,01, décalage constant identique pour tous les liens).
    gz = poses_gazebo()
    tf = poses_tf(liens)
    code = 0
    for lien in liens:
        if lien not in tf:
            print(f"{lien:20s} absent de TF : la description publiée ne le déclare pas")
            code = 1
            continue
        if lien not in gz:
            # Repère sans inertie ni géométrie (point de préhension, cadre optique) : la
            # conversion le fusionne dans son parent. Il existe dans TF, pas dans le modèle
            # simulé — ce n'est pas un écart, c'est un repère de calcul.
            print(f"{lien:20s} tf={tuple(round(v, 4) for v in tf[lien])} "
                  "— repère seul, fusionné dans le SDF (aucune masse)")
            continue
        ecart = [abs(a - b) for a, b in zip(gz[lien], tf[lien])]
        pire = max(ecart)
        verdict = "OK" if pire <= TOLERANCE_M else "ÉCART"
        print(f"{lien:20s} gazebo={tuple(round(v, 4) for v in gz[lien])} "
              f"tf={tuple(round(v, 4) for v in tf[lien])} "
              f"écart={pire * 1000:.2f} mm {verdict}")
        if pire > TOLERANCE_M:
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
