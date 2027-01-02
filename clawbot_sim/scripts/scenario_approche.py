#!/usr/bin/env python3
"""Étape 4 : 10 approches en cinq temps depuis 10 départs différents dans `mission_saisie.sdf`.

Utilise YOLOE-26 + `localisateur_3d` (10 mesures dans `odom`), `navigate_to`, `rotate`,
`move_relative` (tous par `/clawbot/execute_skill` et filtrés par S1) via `executer_approche`.

Verdict mesuré uniquement sur la pose GAZEBO (`ign model`), jamais sur TF :
  - balle dans `base_link` à x = 0,33 ± 0,03 m et |y| ≤ 0,03 m
  - `saisie.planifier()` accepte la pose Gazebo
  - aucun contact (la balle n'a pas bougé de plus de 1 cm)
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time

import rclpy
from clawbot_interfaces.action import ExecuteSkill
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile
from rclpy.time import Time
from std_msgs.msg import String
from tf2_ros import Buffer, TransformException, TransformListener
from vision_msgs.msg import Detection3DArray

from clawbot_executive.approche_saisie import (
    BASE_Z_M,
    CIBLE_X_M,
    TOLERANCE_X_M,
    TOLERANCE_Y_M,
    executer_approche,
    monde_vers_base,
)
from clawbot_executive import saisie

_NUM = r"(-?[\d.]+(?:e-?\d+)?)"
BALLE_MAP_INIT = (1.56, 0.0)
SUPPORT_Z = 0.12
DIAMETRE_BALLE = 0.04

#: 10 poses de départ variées dans la pièce 6x6 m (x, y, yaw) dans `map`.
DEPARTS = (
    (0.0, 0.0, 0.0),
    (-0.6, 0.5, 0.8),
    (-0.5, -0.6, -0.7),
    (0.2, 0.8, -1.2),
    (0.1, -0.9, 1.1),
    (-0.9, 0.0, 2.5),
    (-0.4, 0.9, -0.5),
    (-0.4, -0.8, 0.6),
    (0.3, -0.7, 1.4),
    (-0.7, -0.3, -2.0),
)


def pose_gz(nom: str):
    for _ in range(3):
        try:
            out = subprocess.run(["ign", "model", "-m", nom, "-p"], capture_output=True,
                                 text=True, timeout=15, check=False).stdout
        except (subprocess.SubprocessError, OSError):
            out = ""
        v = re.findall(rf"\[{_NUM} {_NUM} {_NUM}\]", out)
        if len(v) >= 2:
            return (float(v[0][0]), float(v[0][1]), float(v[0][2])), float(v[1][2])
        time.sleep(0.2)
    return None


def _yaw(q) -> float:
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class BancApproche(Node):
    def __init__(self) -> None:
        super().__init__("scenario_approche")
        self.cli = ActionClient(self, ExecuteSkill, "/clawbot/execute_skill")
        self.tf_buf = Buffer()
        self.tf_lis = TransformListener(self.tf_buf, self)
        self.dernier_odom_t = 0.0
        self.objets: list[tuple[float, tuple[float, float, float]]] = []
        self.accuses: list[dict] = []
        self.create_subscription(Odometry, "/odom", self._on_odom, 20)
        self.create_subscription(Detection3DArray, "/perception/objets_3d", self._on_obj, 20)
        self.pub_vocab = self.create_publisher(String, "/perception/vocabulaire", 10)
        self.create_subscription(
            String, "/perception/vocabulaire/etat",
            lambda m: self.accuses.append(json.loads(m.data)),
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
        )

    def _on_odom(self, _msg: Odometry) -> None:
        self.dernier_odom_t = time.monotonic()

    def _on_obj(self, msg: Detection3DArray) -> None:
        for d in msg.detections:
            if not d.results:
                continue
            if d.results[0].hypothesis.class_id == "balle_rouge":
                p = d.bbox.center.position
                self.objets.append((time.monotonic(), (float(p.x), float(p.y), float(p.z))))

    def spin(self, duree_s: float) -> None:
        fin = time.monotonic() + duree_s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)

    def odom_valide(self) -> bool:
        return (time.monotonic() - self.dernier_odom_t) < 1.0

    def pose_base_odom(self):
        try:
            tf = self.tf_buf.lookup_transform("odom", "base_link", Time())
        except TransformException:
            return None
        t = tf.transform.translation
        return (float(t.x), float(t.y), _yaw(tf.transform.rotation))

    def exec_skill(self, skill: str, params: dict, timeout_s: float = 90.0):
        g = ExecuteSkill.Goal()
        g.skill = skill
        g.params_json = json.dumps(params)
        g.timeout_s = float(timeout_s)
        envoi = self.cli.send_goal_async(g)
        fin = time.monotonic() + 15.0
        while not envoi.done() and time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
        if not envoi.done() or not envoi.result().accepted:
            return False, "REJECTED", "goal refusé"
        res_f = envoi.result().get_result_async()
        fin2 = time.monotonic() + timeout_s + 15.0
        while not res_f.done() and time.monotonic() < fin2:
            rclpy.spin_once(self, timeout_sec=0.05)
        if not res_f.done():
            return False, "TIMEOUT", "sans réponse"
        r = res_f.result().result
        return (r.outcome == 0), r.error_code, r.message

    def naviguer(self, x: float, y: float, yaw: float):
        return self.exec_skill("navigate_to", {"x": x, "y": y, "yaw": yaw, "frame": "map"}, 120.0)

    def tourner(self, angle_rad: float):
        return self.exec_skill("rotate", {"angle_rad": float(angle_rad), "max_speed_rps": 0.6}, 20.0)

    def avancer(self, dx_m: float, vitesse_mps: float):
        return self.exec_skill("move_relative",
                               {"dx_m": float(dx_m), "dy_m": 0.0, "max_speed_mps": float(vitesse_mps)},
                               30.0)

    def activer_vocabulaire(self) -> bool:
        self.accuses.clear()
        self.pub_vocab.publish(String(data=json.dumps(
            {"id": "rouge_approche", "objets": {"balle_rouge": "red ball"}})))
        fin = time.monotonic() + 30.0
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.1)
            if any(a.get("id") == "rouge_approche" and a.get("applique") for a in self.accuses):
                return True
        return False

    def mesurer_balle(self, n: int):
        # Attendre stabilisation immobile 1 s puis collecter n détections fraîches dans `odom`
        self.spin(1.0)
        self.objets.clear()
        fin = time.monotonic() + 25.0
        while len(self.objets) < n and time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
        if not self.objets:
            return [], time.monotonic()
        return [p for _, p in self.objets[:n]], self.objets[-1][0]


def main() -> int:
    sortie = sys.argv[1] if len(sys.argv) > 1 else "/tmp/approche_10.json"
    rclpy.init()
    b = BancApproche()
    try:
        if not b.cli.wait_for_server(timeout_sec=60.0):
            print("serveur /clawbot/execute_skill absent", file=sys.stderr)
            return 1
        if not b.activer_vocabulaire():
            print("vocabulaire YOLOE non appliqué", file=sys.stderr)
            return 1
        # Laisser le tampon TF et l'abonnement /odom recevoir au moins un message avant l'essai 1
        fin_init = time.monotonic() + 10.0
        while time.monotonic() < fin_init and (not b.odom_valide() or b.pose_base_odom() is None):
            b.spin(0.1)
        balle_ref = pose_gz("balle_rouge")
        if balle_ref is None:
            print("balle_rouge introuvable dans Gazebo", file=sys.stderr)
            return 1
        ref_xy = balle_ref[0][:2]

        essais = []
        for idx, dep in enumerate(DEPARTS, 1):
            if idx > 1:
                ok_dep, code_dep, msg_dep = b.naviguer(*dep)
                if not ok_dep:
                    essais.append({"essai": idx, "depart": list(dep), "ok": False,
                                   "code": f"DEPART_{code_dep}", "message": msg_dep})
                    print(f"essai {idx:2d}: ECHEC depart ({code_dep})", flush=True)
                    continue
                b.spin(1.0)

            res = executer_approche(
                naviguer=b.naviguer,
                mesurer_balle=b.mesurer_balle,
                tourner=b.tourner,
                avancer=b.avancer,
                pose_base_odom=b.pose_base_odom,
                odom_valide=b.odom_valide,
                annule=lambda: False,
                maintenant=time.monotonic,
                balle_initiale_map=BALLE_MAP_INIT,
                largeur_balle_m=DIAMETRE_BALLE,
                support_z_sol_m=SUPPORT_Z,
            )
            b.spin(0.5)
            pr = pose_gz("clawbot")
            pb = pose_gz("balle_rouge")
            contact = True
            balle_base_gz = None
            plan_ok = False
            dans_zone = False
            if pr is not None and pb is not None:
                depl_balle = math.hypot(pb[0][0] - ref_xy[0], pb[0][1] - ref_xy[1])
                contact = depl_balle > 0.01
                balle_base_gz = monde_vers_base(pb[0], (pr[0][0], pr[0][1], pr[1]))
                dans_zone = (abs(balle_base_gz[0] - CIBLE_X_M) <= TOLERANCE_X_M
                             and abs(balle_base_gz[1]) <= TOLERANCE_Y_M)
                plan, _ = saisie.planifier(balle_base_gz, DIAMETRE_BALLE, SUPPORT_Z - BASE_Z_M)
                plan_ok = plan is not None
            conforme = bool(res.ok and dans_zone and plan_ok and not contact)
            ligne = {
                "essai": idx,
                "depart": list(dep),
                "ok": conforme,
                "approche_ok": res.ok,
                "code": res.code,
                "message": res.message,
                "balle_base_gz": [round(v, 4) for v in balle_base_gz] if balle_base_gz else None,
                "dans_zone_gz": dans_zone,
                "plan_ok_gz": plan_ok,
                "contact": contact,
                "etapes": list(res.etapes),
            }
            essais.append(ligne)
            print(f"essai {idx:2d} depart={dep}: {'OK' if conforme else 'ECHEC'} "
                  f"gz={ligne['balle_base_gz']} contact={contact} code={res.code}", flush=True)
            # Reculer de 0,40 m après l'approche pour dégager le support avant le départ suivant
            b.avancer(-0.40, 0.15)
            b.spin(0.5)

        reussites = sum(1 for e in essais if e["ok"])
        bilan = {"reussites": reussites, "essais_total": len(essais),
                 "conforme": reussites == len(DEPARTS), "essais": essais}
        with open(sortie, "w", encoding="utf-8") as f:
            json.dump(bilan, f, indent=1, ensure_ascii=False)
        print(f"=== BILAN APPROCHE : {reussites}/{len(DEPARTS)} ===", flush=True)
        return 0 if bilan["conforme"] else 1
    finally:
        b.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
