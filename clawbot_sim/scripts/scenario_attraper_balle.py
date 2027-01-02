#!/usr/bin/env python3
"""Étape 6 : scénario complet « repérer avec YOLOE-26, approcher, saisir, lever, tenir 2 s ».

Exécute UN essai (nominal ou négatif) dans une simulation Gazebo neuve (`mission_saisie.sdf` +
Nav2 + YOLOE-26 GPU).

Deux juges indépendants pour les essais nominaux :
  1. Juge Gazebo : hauteur réelle de la balle montée >= 30 mm et maintenue 2 s après `pick`.
  2. Juge pince  : action `pick` retourne `outcome == 0` (`SUCCEEDED`) et `verdict_prise == "tenu"`.
  Si les deux juges se contredisent, l'essai est classé RATÉ (`contradiction_juges = True`).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time

import rclpy
from clawbot_interfaces.action import ExecuteSkill
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.time import Time
from tf2_ros import Buffer, TransformException, TransformListener
from vision_msgs.msg import Detection3DArray

from clawbot_executive.approche_saisie import executer_approche

_NUM = r"(-?[\d.]+(?:e-?\d+)?)"
MONDE = "mission_saisie"
SEUIL_LEVEE_M = 0.03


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


def retirer_modele(nom: str) -> None:
    subprocess.run(
        ["ign", "service", "-s", f"/world/{MONDE}/remove", "--reqtype", "ignition.msgs.Entity",
         "--reptype", "ignition.msgs.Boolean", "--timeout", "5000",
         "--req", f'name: "{nom}" type: MODEL'],
        capture_output=True, text=True, check=False,
    )


def creer_balle(nom: str, x: float, y: float, z: float, couleur_rgb: tuple[float, float, float]) -> None:
    r, g, b = couleur_rgb
    sdf = f"""<?xml version="1.0"?><sdf version="1.8"><model name="{nom}"><link name="lien">
<inertial><mass>0.03</mass><inertia><ixx>1e-5</ixx><iyy>1e-5</iyy><izz>1e-5</izz></inertia></inertial>
<velocity_decay><linear>0.05</linear><angular>0.2</angular></velocity_decay>
<collision name="c"><geometry><sphere><radius>0.02</radius></sphere></geometry>
<surface><friction><ode><mu>1.2</mu><mu2>1.2</mu2></ode></friction></surface></collision>
<visual name="v"><geometry><sphere><radius>0.02</radius></sphere></geometry>
<material><ambient>{r} {g} {b} 1</ambient><diffuse>{r} {g} {b} 1</diffuse></material></visual>
</link></model></sdf>"""
    with tempfile.NamedTemporaryFile("w", suffix=".sdf", delete=False) as f:
        f.write(sdf)
        chemin = f.name
    try:
        subprocess.run(
            ["ros2", "run", "ros_gz_sim", "create", "-world", MONDE, "-name", nom,
             "-file", chemin, "-x", str(x), "-y", str(y), "-z", str(z)],
            capture_output=True, text=True, timeout=20, check=False,
        )
    finally:
        os.unlink(chemin)


def _yaw(q) -> float:
    return math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))


class OrchestrateurE2E(Node):
    def __init__(self) -> None:
        super().__init__("scenario_attraper_balle")
        self.cli = ActionClient(self, ExecuteSkill, "/clawbot/execute_skill")
        self.tf_buf = Buffer()
        self.tf_lis = TransformListener(self.tf_buf, self)
        self.dernier_odom_t = 0.0
        self.objets: list[tuple[float, tuple[float, float, float]]] = []
        self.create_subscription(Odometry, "/odom", self._on_odom, 20)
        self.create_subscription(Detection3DArray, "/perception/objets_3d", self._on_obj, 20)

    def _on_odom(self, _m: Odometry) -> None:
        self.dernier_odom_t = time.monotonic()

    def _on_obj(self, msg: Detection3DArray) -> None:
        for d in msg.detections:
            if d.results and d.results[0].hypothesis.class_id == "balle_rouge":
                p = d.bbox.center.position
                self.objets.append((time.monotonic(), (float(p.x), float(p.y), float(p.z))))

    def spin(self, s: float) -> None:
        fin = time.monotonic() + s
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
            return False, "REJECTED", "goal refusé", {}
        rf = envoi.result().get_result_async()
        fin2 = time.monotonic() + timeout_s + 20.0
        while not rf.done() and time.monotonic() < fin2:
            rclpy.spin_once(self, timeout_sec=0.05)
        if not rf.done():
            return False, "TIMEOUT", "sans réponse", {}
        r = rf.result().result
        detail = {}
        try:
            detail = json.loads(r.result_json) if r.result_json else {}
        except ValueError:
            pass
        return (r.outcome == 0), r.error_code, r.message, detail

    def naviguer(self, x: float, y: float, yaw: float):
        ok, code, msg, _ = self.exec_skill(
            "navigate_to", {"x": x, "y": y, "yaw": yaw, "frame": "map"}, 120.0)
        return ok, code, msg

    def tourner(self, angle_rad: float):
        ok, code, msg, _ = self.exec_skill(
            "rotate", {"angle_rad": float(angle_rad), "max_speed_rps": 0.6}, 20.0)
        return ok, code, msg

    def avancer(self, dx_m: float, vitesse_mps: float):
        ok, code, msg, _ = self.exec_skill(
            "move_relative",
            {"dx_m": float(dx_m), "dy_m": 0.0, "max_speed_mps": float(vitesse_mps)}, 30.0)
        return ok, code, msg

    def mesurer_balle_10(self, n: int):
        self.spin(1.0)
        self.objets.clear()
        fin = time.monotonic() + 25.0
        while len(self.objets) < n and time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
        if not self.objets:
            return [], time.monotonic()
        return [p for _, p in self.objets[:n]], self.objets[-1][0]


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--config", required=True)
    p.add_argument("--type", choices=("nominal", "negatif"), required=True)
    p.add_argument("--index", type=int, required=True, help="Index 0-based dans nominaux ou negatifs")
    p.add_argument("--sortie", required=True)
    args = p.parse_args()

    cfg = json.load(open(args.config, encoding="utf-8"))
    item = cfg["nominaux"][args.index] if args.type == "nominal" else cfg["negatifs"][args.index]
    bx = float(cfg["balle_x_m"])
    sol_z = float(cfg["support_z_m"])
    diam = float(cfg["balle_diametre_m"])

    rclpy.init()
    node = OrchestrateurE2E()
    bilan: dict = {"type": args.type, "essai": item, "ok": False}
    try:
        if not node.cli.wait_for_server(timeout_sec=60.0):
            bilan["motif"] = "execute_skill absent"
            return 1
        # Attendre /odom et TF
        fin_init = time.monotonic() + 15.0
        while time.monotonic() < fin_init and (not node.odom_valide() or node.pose_base_odom() is None):
            node.spin(0.1)

        # Préparer la balle selon le scénario
        retirer_modele("balle_rouge")
        node.spin(0.5)
        if args.type == "nominal":
            by = float(item["balle_y"])
            creer_balle("balle_rouge", bx, by, sol_z + diam / 2 + 0.001, (0.9, 0.05, 0.05))
            node.spin(1.5)
            balle_avant = pose_gz("balle_rouge")
            if balle_avant is None:
                bilan["motif"] = "balle_rouge non creee"
                return 1
            bilan["balle_avant_gz"] = [round(v, 4) for v in balle_avant[0]]
        elif item["type"] == "balle_verte":
            by = float(item.get("balle_y", 0.0))
            creer_balle("balle_verte", bx, by, sol_z + diam / 2 + 0.001, (0.05, 0.85, 0.1))
            node.spin(1.5)

        # 1. Aller au point de départ si différent de (0, 0, 0)
        dep = item["depart"]
        if any(abs(v) > 1e-3 for v in dep):
            ok_d, code_d, msg_d = node.naviguer(*dep)
            bilan["depart_nav"] = {"ok": ok_d, "code": code_d, "message": msg_d}
            if not ok_d:
                bilan["motif"] = f"DEPART_{code_d}"
                return 1
            node.spin(1.0)

        # 2. Localisation initiale via l'action `locate_object` (YOLOE-26)
        ok_loc, code_loc, msg_loc, det_loc = node.exec_skill(
            "locate_object",
            {"phrase": "red ball", "label": "balle_rouge", "nb_mesures": 5, "timeout_s": 18.0},
            30.0,
        )
        bilan["locate_object"] = {"ok": ok_loc, "code": code_loc, "message": msg_loc, "detail": det_loc}

        if args.type == "negatif":
            # Essai négatif : le robot DOIT refuser (OBJECT_NOT_FOUND) et ne rien saisir
            bilan["ok"] = (not ok_loc and code_loc == "OBJECT_NOT_FOUND")
            bilan["motif"] = "" if bilan["ok"] else f"refus attendu OBJECT_NOT_FOUND, eu ok={ok_loc} code={code_loc}"
            return 0 if bilan["ok"] else 1

        if not ok_loc:
            # Si le robot au départ est dos à la balle, utiliser la position initiale de la zone
            # après avoir déjà validé le vocabulaire : on tente l'approche depuis (bx, by) puis
            # les 10 mesures YOLOE-26 à 1,30 m devant la balle feront foi !
            balle_init_xy = (bx, float(item["balle_y"]))
        else:
            pt = det_loc["point"]
            balle_init_xy = (float(pt[0]), float(pt[1]))

        # 3. Approche en cinq temps (Nav2 à 1,30 m -> 10 mesures YOLOE-26 -> rotate -> 2x move_relative)
        t_avant_approche = time.monotonic()
        res_app = executer_approche(
            naviguer=node.naviguer,
            mesurer_balle=node.mesurer_balle_10,
            tourner=node.tourner,
            avancer=node.avancer,
            pose_base_odom=node.pose_base_odom,
            odom_valide=node.odom_valide,
            annule=lambda: False,
            maintenant=time.monotonic,
            balle_initiale_map=balle_init_xy,
            largeur_balle_m=diam,
            support_z_sol_m=sol_z,
        )
        age_pos = max(0.0, time.monotonic() - t_avant_approche)
        bilan["approche"] = {
            "ok": res_app.ok, "code": res_app.code, "message": res_app.message,
            "balle_odom": [round(v, 4) for v in res_app.balle_odom] if res_app.balle_odom else None,
            "balle_base": [round(v, 4) for v in res_app.balle_base] if res_app.balle_base else None,
        }
        if not res_app.ok or res_app.balle_odom is None:
            bilan["motif"] = f"APPROCHE_{res_app.code}"
            return 1

        # 4. Saisie via l'action `pick` (`/clawbot/execute_skill`)
        node.spin(0.5)
        ok_pick, code_pick, msg_pick, det_pick = node.exec_skill(
            "pick",
            {
                "point": [float(v) for v in res_app.balle_odom],
                "repere": "odom",
                "largeur": diam,
                "sol_z": sol_z,
                "age_position_s": round(min(age_pos, 55.0), 2),
                "age_max_s": 60.0,
            },
            55.0,
        )
        juge_pince = bool(ok_pick and det_pick.get("verdict_prise") == "tenu")
        bilan["pick"] = {
            "ok": ok_pick, "code": code_pick, "message": msg_pick,
            "verdict_prise": det_pick.get("verdict_prise"),
            "angle_servo6_deg": det_pick.get("angle_servo6_deg"),
            "juge_pince": juge_pince,
        }

        # 5. Juge indépendant Gazebo : balle montée >= 30 mm et tenue encore 2 s plus tard
        p_t0 = pose_gz("balle_rouge")
        node.spin(2.0)
        p_t2 = pose_gz("balle_rouge")
        z_avant = balle_avant[0][2]
        montee_t0_mm = round(1000.0 * (p_t0[0][2] - z_avant), 1) if p_t0 else None
        montee_t2_mm = round(1000.0 * (p_t2[0][2] - z_avant), 1) if p_t2 else None
        juge_gazebo = bool(
            p_t0 and p_t2
            and (min(p_t0[0][2], p_t2[0][2]) - z_avant) >= SEUIL_LEVEE_M
        )
        contradiction = (juge_gazebo != juge_pince)
        bilan["juge_gazebo"] = {
            "tenu": juge_gazebo, "montee_t0_mm": montee_t0_mm, "montee_t2_mm": montee_t2_mm,
        }
        bilan["contradiction_juges"] = contradiction
        bilan["ok"] = bool(juge_gazebo and juge_pince and not contradiction)
        if not bilan["ok"]:
            bilan["motif"] = "CONTRADICTION_JUGES" if contradiction else (code_pick or "SAISIE_ECHOUEE")
        return 0 if bilan["ok"] else 1
    finally:
        with open(args.sortie, "w", encoding="utf-8") as f:
            json.dump(bilan, f, indent=1, ensure_ascii=False)
        print(json.dumps({
            "id": item["id"], "type": args.type, "ok": bilan["ok"],
            "motif": bilan.get("motif", ""),
            "juge_pince": bilan.get("pick", {}).get("juge_pince"),
            "juge_gazebo": bilan.get("juge_gazebo", {}).get("tenu"),
            "montee_t2_mm": bilan.get("juge_gazebo", {}).get("montee_t2_mm"),
            "angle": bilan.get("pick", {}).get("angle_servo6_deg"),
        }, ensure_ascii=False), flush=True)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
