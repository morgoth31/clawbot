#!/usr/bin/env python3
"""Étape 5 : validation de l'action `pick` via `/clawbot/execute_skill` (base déjà placée).

  - 10 saisies AVEC balle de 4 cm : `pick` doit rendre SUCCEEDED (outcome=0) ET la balle
    dans Gazebo doit être montée d'au moins 3 cm (critère : 10/10).
  - 5 saisies SANS balle (à vide) : `pick` doit refuser (outcome=1, GRASP_NOT_CONFIRMED)
    (critère : 5/5).
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time

import rclpy
from clawbot_interfaces.action import ExecuteSkill
from control_msgs.action import FollowJointTrajectory
from rclpy.action import ActionClient
from rclpy.node import Node
from trajectory_msgs.msg import JointTrajectoryPoint

SPEC = importlib.util.spec_from_file_location("sc_pince", "/ws/clawbot_sim/scripts/scenario_pince.py")
sc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sc)


class BancPick(Node):
    def __init__(self) -> None:
        super().__init__("scenario_pick_action")
        self.cli = ActionClient(self, ExecuteSkill, "/clawbot/execute_skill")
        self.bras = ActionClient(self, FollowJointTrajectory, "arm_controller/follow_joint_trajectory")
        self.pince = ActionClient(self, FollowJointTrajectory, "grip_controller/follow_joint_trajectory")

    def spin(self, s: float) -> None:
        fin = time.monotonic() + s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)

    def _traj(self, client, noms, pos, duree=3.0) -> bool:
        g = FollowJointTrajectory.Goal()
        g.trajectory.joint_names = list(noms)
        pt = JointTrajectoryPoint(positions=[float(v) for v in pos])
        pt.time_from_start.sec = int(duree)
        g.trajectory.points = [pt]
        f = client.send_goal_async(g)
        fin = time.monotonic() + 10.0
        while not f.done() and time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
        if not f.done() or not f.result().accepted:
            return False
        rf = f.result().get_result_async()
        fin2 = time.monotonic() + duree + 30.0
        while not rf.done() and time.monotonic() < fin2:
            rclpy.spin_once(self, timeout_sec=0.05)
        return rf.done() and int(rf.result().result.error_code) == 0

    def degager(self) -> None:
        self._traj(self.pince, ["grip_joint"], [sc.GRIP_LARGE], 2.0)
        self._traj(self.bras, sc.AXES, sc.TRANSPORT, 3.0)

    def appeler_pick(self, point_base) -> dict:
        g = ExecuteSkill.Goal()
        g.skill = "pick"
        g.params_json = json.dumps({
            "point": [float(v) for v in point_base],
            "repere": "base_link",
            "largeur": sc.DIAMETRE_M,
            "sol_z": sc.TABLE_Z_M,
            "age_position_s": 0.1,
            "age_max_s": 2.0,
        })
        g.timeout_s = 55.0
        f = self.cli.send_goal_async(g)
        fin = time.monotonic() + 15.0
        while not f.done() and time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
        if not f.done() or not f.result().accepted:
            return {"outcome": None, "code": "REJECTED", "message": "goal refusé"}
        rf = f.result().get_result_async()
        fin2 = time.monotonic() + 65.0
        while not rf.done() and time.monotonic() < fin2:
            rclpy.spin_once(self, timeout_sec=0.05)
        if not rf.done():
            return {"outcome": None, "code": "TIMEOUT", "message": "sans réponse"}
        r = rf.result().result
        detail = {}
        try:
            detail = json.loads(r.result_json) if r.result_json else {}
        except ValueError:
            pass
        return {"outcome": int(r.outcome), "code": r.error_code, "message": r.message,
                "verdict_prise": detail.get("verdict_prise"),
                "angle_servo6_deg": detail.get("angle_servo6_deg")}

    def attendre_immobile(self, nom: str):
        avant = None
        for _ in range(8):
            self.spin(0.8)
            p = sc.pose(nom)
            if p and avant and ((p[0][0] - avant[0][0]) ** 2 + (p[0][1] - avant[0][1]) ** 2) ** 0.5 < 0.001:
                return p
            avant = p
        return None


def main() -> int:
    sortie = sys.argv[1] if len(sys.argv) > 1 else "/tmp/pick_action.json"
    rclpy.init()
    n = BancPick()
    try:
        for cli, nom in ((n.cli, "execute_skill"), (n.bras, "arm_controller"), (n.pince, "grip_controller")):
            if not cli.wait_for_server(timeout_sec=60.0):
                print(f"action {nom} absente", file=sys.stderr)
                return 1

        avec_balle, a_vide = [], []
        for idx, (x, y) in enumerate(sc.POSITIONS, 1):
            n.degager()
            nom = f"balle_pick_{idx}"
            sc.creer_balle(nom, x, y)
            robot, avant = sc.pose(sc.ROBOT), n.attendre_immobile(nom)
            if robot is None or avant is None:
                avec_balle.append({"essai": idx, "ok": False, "motif": "pose_init_illisible"})
                sc.retirer(nom)
                continue
            cible = sc.dans_la_base(avant[0], *robot)
            res = n.appeler_pick(cible)
            apres = sc.pose(nom)
            montee_mm = round(1000.0 * (apres[0][2] - avant[0][2]), 1) if apres else None
            gz_tenu = (montee_mm is not None and montee_mm >= 30.0)
            ok = (res["outcome"] == 0 and gz_tenu)
            ligne = {"essai": idx, "balle": [x, y], "ok": ok, "gz_tenu": gz_tenu,
                     "montee_mm": montee_mm, **res}
            avec_balle.append(ligne)
            print(f"pick balle {idx:2d}/10: {'OK' if ok else 'ECHEC'} outcome={res['outcome']} "
                  f"angle={res.get('angle_servo6_deg')} montee={montee_mm} mm", flush=True)
            n.degager()
            sc.retirer(nom)

        for idx, (x, y) in enumerate(sc.POSITIONS[:5], 1):
            n.degager()
            robot = sc.pose(sc.ROBOT)
            vise = (x, y, sc.TABLE_Z_M + sc.DIAMETRE_M / 2)
            cible = sc.dans_la_base(vise, *robot)
            res = n.appeler_pick(cible)
            ok = (res["outcome"] == 1 and res["code"] == "GRASP_NOT_CONFIRMED")
            ligne = {"essai": idx, "vise": [x, y], "ok": ok, **res}
            a_vide.append(ligne)
            print(f"pick vide  {idx:2d}/5 : {'REFUSE_OK' if ok else 'ECHEC'} outcome={res['outcome']} "
                  f"code={res['code']} angle={res.get('angle_servo6_deg')}", flush=True)
            n.degager()

        ok_balle = sum(1 for e in avec_balle if e["ok"])
        ok_vide = sum(1 for e in a_vide if e["ok"])
        conforme = (ok_balle == 10 and ok_vide == 5)
        bilan = {"avec_balle_ok": ok_balle, "avec_balle_total": len(avec_balle),
                 "a_vide_refuses_ok": ok_vide, "a_vide_total": len(a_vide),
                 "conforme": conforme, "avec_balle": avec_balle, "a_vide": a_vide}
        with open(sortie, "w", encoding="utf-8") as f:
            json.dump(bilan, f, indent=1, ensure_ascii=False)
        print(f"=== BILAN PICK : balles {ok_balle}/10 | vide refusés {ok_vide}/5 ===", flush=True)
        return 0 if conforme else 1
    finally:
        n.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
