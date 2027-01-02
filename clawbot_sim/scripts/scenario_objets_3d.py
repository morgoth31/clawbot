#!/usr/bin/env python3
"""P5-03 / P5-07 : une balle de 4 cm trouvée par une phrase, située en 3D, 20 fois.

À lancer dans une simulation `piece.sdf` immobile à l'origine, avec `perception.launch.py
repere_fixe:=odom`, **bras en position de transport** : bras debout, il cache le centre de
l'image de l'Astra. La référence est la position demandée à Gazebo, pas une mesure.

Sortie : une ligne JSON par essai puis un bilan ; code 0 si 20 sur 20 à moins de 15 mm.
"""
from __future__ import annotations

import json
import math
import random
import subprocess
import sys
import time

import rclpy
from rclpy.qos import DurabilityPolicy, QoSProfile
from std_msgs.msg import String
from vision_msgs.msg import Detection3DArray

ESSAIS, ECART_MAX_MM, RAYON = 20, 15.0, 0.02
MODELE = f"""<?xml version="1.0"?><sdf version="1.9"><model name="balle_essai">
<static>true</static><link name="l"><visual name="v"><geometry><sphere><radius>{RAYON}</radius>
</sphere></geometry><material><ambient>.9 .05 .05 1</ambient><diffuse>.9 .05 .05 1</diffuse>
</material></visual></link></model></sdf>"""


class Essai:
    def __init__(self, monde: str) -> None:
        self.monde = monde
        self.n = rclpy.create_node("scenario_objets_3d")
        self.objets, self.refus, self.accuses = [], [], []
        self.n.create_subscription(Detection3DArray, "/perception/objets_3d",
                                   self.objets.append, 10)
        self.n.create_subscription(String, "/perception/objets_3d/refus",
                                   lambda m: self.refus.append(json.loads(m.data)["motif"]), 10)
        self.pub = self.n.create_publisher(String, "/perception/vocabulaire", 10)
        self.n.create_subscription(
            String, "/perception/vocabulaire/etat",
            lambda m: self.accuses.append(json.loads(m.data)),
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))

    def attendre(self, condition, duree_s: float) -> bool:
        fin = time.monotonic() + duree_s
        while time.monotonic() < fin and not condition():
            rclpy.spin_once(self.n, timeout_sec=0.1)
        return bool(condition())

    def placer(self, x: float, y: float) -> bool:
        requete = (f'name:"balle_essai", position:{{x:{x},y:{y},z:{RAYON}}}, '
                   'orientation:{w:1}')
        rendu = subprocess.run(
            ["ign", "service", "-s", f"/world/{self.monde}/set_pose",
             "--reqtype", "ignition.msgs.Pose", "--reptype", "ignition.msgs.Boolean",
             "--timeout", "4000", "--req", requete], capture_output=True, text=True)
        return "true" in rendu.stdout

    def chercher(self, identifiant: str, objets: dict) -> bool:
        self.accuses.clear()
        self.pub.publish(String(data=json.dumps({"id": identifiant, "objets": objets})))
        return self.attendre(lambda: any(a["id"] == identifiant and a["applique"]
                                         for a in self.accuses), 30.0)


def main() -> int:
    monde = sys.argv[1] if len(sys.argv) > 1 else "piece"
    rclpy.init()
    e, ecarts = Essai(monde), []
    if not e.attendre(lambda: e.accuses, 60.0):
        print("détecteur muet : aucun vocabulaire annoncé", file=sys.stderr)
        return 2
    subprocess.run(["ros2", "run", "ros_gz_sim", "create", "-world", monde, "-name",
                    "balle_essai", "-string", MODELE, "-x", "1.5", "-z", str(RAYON)], check=True)
    if not e.chercher("rouge", {"balle_rouge": "red ball"}):
        print("vocabulaire non appliqué", file=sys.stderr)
        return 2
    hasard = random.Random(3)
    for essai in range(1, ESSAIS + 1):
        x = hasard.uniform(1.2, 1.8)
        y = hasard.uniform(-0.35, 0.35) * x
        place = e.placer(x, y)
        e.attendre(lambda: False, 10.0)          # laisse expirer les mesures précédentes
        e.objets.clear()
        e.refus.clear()
        ligne = {"essai": essai, "vrai": [round(x, 3), round(y, 3), RAYON], "place": place}
        if place and e.attendre(lambda: e.objets, 40.0):
            p = e.objets[-1].detections[0].bbox.center.position
            ecart = 1000.0 * math.dist((p.x, p.y, p.z), (x, y, RAYON))
            ecarts.append(ecart)
            ligne.update(mesure=[round(v, 3) for v in (p.x, p.y, p.z)],
                         ecart_mm=round(ecart, 1))
        else:
            ligne["refus"] = {m: e.refus.count(m) for m in set(e.refus)}
        print(json.dumps(ligne, ensure_ascii=False), flush=True)

    # Contre-épreuve : on cherche une balle verte alors qu'il n'y a qu'une rouge.
    change = e.chercher("verte", {"balle_verte": "green ball"})
    e.attendre(lambda: False, 5.0)
    e.objets.clear()
    confondue = e.attendre(lambda: e.objets, 15.0)
    bons = sum(v <= ECART_MAX_MM for v in ecarts)
    conforme = bons == ESSAIS and change and not confondue
    print(json.dumps({"bons": bons, "essais": ESSAIS,
                      "mediane_mm": round(sorted(ecarts)[len(ecarts) // 2], 1) if ecarts else None,
                      "max_mm": round(max(ecarts), 1) if ecarts else None,
                      "vocabulaire_change": change, "rouge_prise_pour_verte": confondue,
                      "conforme": conforme}, ensure_ascii=False))
    rclpy.shutdown()
    return 0 if conforme else 1


if __name__ == "__main__":
    raise SystemExit(main())
