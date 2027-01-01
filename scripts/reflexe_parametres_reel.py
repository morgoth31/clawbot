#!/usr/bin/env python3
"""Dérive les paramètres du réflexe depuis la description du robot réel.

Le simulateur tire la géométrie du bloc `<gazebo><sensor>` de l'URDF. Sur le robot, la
description n'en porte pas : le nombre de rayons est une propriété du capteur en service. Ce
script lit `/robot_description` (publié en latché par `robot_state_publisher`) et un message de
`/scan`, puis écrit le YAML de paramètres du réflexe.

Aucune dimension n'est recopiée à la main : tout vient de la description, sauf le nombre de
rayons qui vient du capteur réellement en service.

Usage :
    python3 scripts/reflexe_parametres_reel.py --sortie /tmp/reflexe_reel.yaml
    python3 scripts/reflexe_parametres_reel.py --description /chemin/robot.urdf --sans-ros

Provenance : jetson@192.168.1.47, ~/clawbot, ROS_DOMAIN_ID=28.
"""

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

DESCRIPTION_PAR_DEFAUT = Path.home() / "clawbot/clawbot_sim/clawbot_sim/geometrie_base.py"


def charger_module(chemin):
    spec = importlib.util.spec_from_file_location("geometrie_base", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def yaml_depuis(parameters):
    lignes = ["# Paramètres du réflexe — générés depuis /robot_description.",
              "# Ne pas éditer à la main : relancer scripts/reflexe_parametres_reel.py.",
              "reflex_translation:",
              "  ros__parameters:"]
    for cle, valeur in parameters.items():
        if isinstance(valeur, list):
            lignes.append(f"    {cle}: [{', '.join(repr(float(v)) for v in valeur)}]")
        else:
            lignes.append(f"    {cle}: {valeur!r}")
    return "\n".join(lignes) + "\n"


def resolveur_paquet(racines):
    """Résout `package://pkg/chemin` vers un fichier sur disque."""
    def resoudre(uri):
        if not uri.startswith("package://"):
            return uri
        paquet, _, reste = uri[len("package://"):].partition("/")
        for base in racines:
            candidat = Path(base).expanduser() / paquet / reste
            if candidat.is_file():
                return str(candidat)
        raise ValueError(f"maillage introuvable: {uri} dans {list(racines)}")
    return resoudre


def main(argv=None):
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--sortie", default="/tmp/reflexe_reel.yaml")
    analyseur.add_argument("--module", default=str(DESCRIPTION_PAR_DEFAUT),
                           help="chemin de geometrie_base.py")
    analyseur.add_argument("--description", help="URDF sur disque, au lieu de /robot_description")
    analyseur.add_argument("--rayons", type=int, help="nombre de rayons, au lieu de lire /scan")
    analyseur.add_argument("--racines", nargs="*",
                           default=[str(Path.home() / "clawbot/install/*/share"),
                                    str(Path.home() / "clawbot"), "/opt/ros/humble/share"],
                           help="racines où chercher les paquets (jokers acceptés)")
    analyseur.add_argument("--sans-ros", action="store_true",
                           help="n'utilise pas ROS : exige --description et --rayons")
    args = analyseur.parse_args(argv)

    module = charger_module(args.module)

    description = None
    rayons = args.rayons
    if not args.sans_ros and not args.description:
        import rclpy
        from rclpy.node import Node
        from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
        from sensor_msgs.msg import LaserScan
        from std_msgs.msg import String
        from rclpy.qos import qos_profile_sensor_data

        rclpy.init()
        noeud = Node("reflexe_parametres_reel")
        recus = {"description": None, "rayons": None}
        latché = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                            durability=DurabilityPolicy.TRANSIENT_LOCAL)
        noeud.create_subscription(String, "/robot_description",
                                  lambda m: recus.__setitem__("description", m.data), latché)
        noeud.create_subscription(LaserScan, "/scan",
                                  lambda m: recus.__setitem__("rayons", len(m.ranges)),
                                  qos_profile_sensor_data)
        fin = time.time() + 20.0
        while time.time() < fin and (recus["description"] is None or recus["rayons"] is None):
            rclpy.spin_once(noeud, timeout_sec=0.1)
        description = recus["description"]
        rayons = rayons or recus["rayons"]
        noeud.destroy_node()
        rclpy.shutdown()
        if description is None:
            print("ECHEC : aucun message sur /robot_description")
            return 1
        if rayons is None:
            print("ECHEC : aucun message sur /scan, et --rayons absent")
            return 1
    elif args.description:
        description = Path(args.description).read_text()

    if description is None or not rayons:
        print("ECHEC : description ou nombre de rayons manquant")
        return 1

    parameters = module.parametres_reflexe(
        description, rayons_reels=rayons,
        resoudre_paquet=resolveur_paquet(args.racines))
    Path(args.sortie).write_text(yaml_depuis(parameters))
    print(json.dumps({"sortie": args.sortie, "rayons": rayons, "parametres": parameters},
                     indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
