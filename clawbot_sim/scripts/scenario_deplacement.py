#!/usr/bin/env python3
"""Scénario de déplacement en simulation — la mesure décide, pas le message du serveur.

Enchaînement, identique à celui du robot :

  1. PBIT          /safety/complete_pbit   (capteurs sains : /scan et /voltage frais)
  2. armement      /safety/arm_autonomous  (jeton opérateur lu dans un fichier)
  3. goal          /clawbot/execute_skill  skill=move_relative, params={"dx_m": …}
  4. mesure        /odom avant / après, déplacement net et chemin parcouru
  5. verdict       succès si |mesuré − demandé| dans la tolérance, sinon échec

Le résultat est écrit en JSON sur la sortie standard : c'est la preuve, pas le récit.

Usage :
  scenario_deplacement.py --dx 0.30 [--vitesse 0.10] [--jeton /tmp/clawbot_sim_jeton]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time

import rclpy
from clawbot_interfaces.action import ExecuteSkill
from rclpy.action import ActionClient
from rclpy.node import Node
from nav_msgs.msg import Odometry
from std_srvs.srv import Trigger


def composantes(dx: float = 0.0, dy: float = 0.0, dyaw: float = 0.0) -> tuple:
    """Traduit la demande en (dx, dy, dyaw). Les zéros restent des zéros : rien n'est inventé."""
    return (float(dx), float(dy), float(dyaw))


def lacet(quaternion) -> float:
    """Lacet (rad) d'un quaternion ROS (x, y, z, w), ramené dans ]-pi, pi]."""
    _, _, z, w = quaternion
    return math.atan2(2.0 * (w * z), 1.0 - 2.0 * z * z)


class Scenario(Node):
    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__("scenario_deplacement_sil")
        self.args = args
        self.trajectoire: list[tuple[float, float, float]] = []
        self.create_subscription(Odometry, "/odom", self._sur_odom, 20)
        self.etat_s1 = ''
        self.reflexe: list[dict] = []
        from std_msgs.msg import String as _String
        self.create_subscription(_String, "/safety/state", self._sur_etat, 10)
        # Le réflexe publie sa décision en observation : on l'enregistre pour comparer ce
        # qu'il décide avec ce que S1 fait réellement.
        self.create_subscription(_String, "/s1/reflex/decision", self._sur_reflexe, 10)
        self.client_pbit = self.create_client(Trigger, "/safety/complete_pbit")
        self.client_arm = self.create_client(Trigger, "/safety/arm_autonomous")
        self.client_skill = ActionClient(self, ExecuteSkill, "/clawbot/execute_skill")

    def _sur_reflexe(self, msg) -> None:
        # On ne garde que les changements de statut : une trace lisible de la décision.
        try:
            d = json.loads(msg.data)
        except ValueError:
            return
        # On garde les changements de statut et, pour la rotation, la valeur du jugement :
        # sans elle, une rotation exécutée ne prouverait pas que le réflexe l'a autorisée.
        cle = (d.get("status"), d.get("demande_wz"))
        if not self.reflexe or (self.reflexe[-1].get("status"),
                                self.reflexe[-1].get("demande_wz")) != cle:
            # Toutes les grandeurs qui ont servi au jugement, pas seulement celles qui
            # l'ont validé : sans left/right/corridor et sans la demande latérale, un refus
            # de déplacement latéral est illisible (« allowed » puis rien ne bouge).
            self.reflexe.append({"t_regle": round(time.monotonic(), 2),
                                 "status": d.get("status"),
                                 "demande_vx": d.get("demande_vx"),
                                 "demande_vy": d.get("demande_vy"),
                                 "demande_wz": d.get("demande_wz"),
                                 "vx": d.get("vx"),
                                 "vy": d.get("vy"),
                                 "wz": d.get("wz"),
                                 "rotation_libre": d.get("rotation_libre"),
                                 "front_m": d.get("front_m"),
                                 "rear_m": d.get("rear_m"),
                                 "left_m": d.get("left_m"),
                                 "right_m": d.get("right_m"),
                                 "corridor_m": d.get("corridor_m"),
                                 "source": d.get("source"),
                                 "age_scan_s": d.get("age_scan_s"),
                                 "alertes": d.get("alertes")})

    def _sur_etat(self, msg) -> None:
        self.etat_s1 = msg.data

    def _sur_odom(self, msg: Odometry) -> None:
        p = msg.pose.pose.position
        q = msg.pose.pose.orientation
        self.trajectoire.append((time.monotonic(), p.x, p.y, lacet((q.x, q.y, q.z, q.w))))

    # ── appels de service ────────────────────────────────────────────────────
    def _appeler(self, client, nom: str) -> tuple[bool, str]:
        if not client.wait_for_service(timeout_sec=10.0):
            return False, f"service {nom} absent"
        futur = client.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(self, futur, timeout_sec=15.0)
        if not futur.done() or futur.result() is None:
            return False, f"{nom} sans réponse en 15 s"
        return bool(futur.result().success), futur.result().message

    # ── mesure ───────────────────────────────────────────────────────────────
    def _position(self) -> tuple[float, float]:
        attente = time.monotonic() + 10.0
        dernier_diagnostic = 0.0
        while not self.trajectoire and time.monotonic() < attente:
            rclpy.spin_once(self, timeout_sec=0.1)
            if time.monotonic() - dernier_diagnostic > 2.0:
                dernier_diagnostic = time.monotonic()
                self.get_logger().warning(
                    "attente /odom : %d échantillons, %d éditeur(s) connu(s), "
                    "horloge %.1f" % (len(self.trajectoire),
                                      self.count_publishers("/odom"),
                                      self.get_clock().now().nanoseconds / 1e9))
        if not self.trajectoire:
            raise RuntimeError("aucune odométrie reçue sur /odom en 10 s")
        _, x, y, _ = self.trajectoire[-1]
        return x, y

    def _lacet_actuel(self) -> float:
        if not self.trajectoire:
            raise RuntimeError("aucun lacet reçu sur /odom")
        return self.trajectoire[-1][3]

    def _chemin(self) -> float:
        total = 0.0
        for (_, x0, y0, _), (_, x1, y1, _) in zip(self.trajectoire, self.trajectoire[1:]):
            total += math.hypot(x1 - x0, y1 - y0)
        return total

    def executer(self) -> dict:
        dx, dy, dyaw = composantes(self.args.dx, self.args.dy, self.args.dyaw)
        resultat: dict = {"demande": {"dx_m": dx, "dy_m": dy, "dyaw_rad": dyaw}}
        depart = self._position()
        lacet_depart = self._lacet_actuel()
        resultat["odom_depart"] = {
            "x": round(depart[0], 4), "y": round(depart[1], 4),
            "lacet_rad": round(lacet_depart, 4)}

        ok, message = self._appeler(self.client_pbit, "/safety/complete_pbit")
        resultat["pbit"] = {"ok": ok, "message": message}
        if not ok:
            return resultat
        ok, message = self._appeler(self.client_arm, "/safety/arm_autonomous")
        resultat["armement"] = {"ok": ok, "message": message}
        if not ok:
            return resultat

        # L'état de S1 arrive au serveur par /safety/state à 20 Hz : sans cette demi-seconde,
        # le skill part avec l'état précédent et se refuse lui-même (SAFETY_NOT_ARMED).
        fin_attente = time.monotonic() + 1.5
        while time.monotonic() < fin_attente and "ARMED_AUTONOMOUS" not in self.etat_s1:
            rclpy.spin_once(self, timeout_sec=0.05)
        resultat["etat_s1_apres_armement"] = self.etat_s1[:400]

        if not self.client_skill.wait_for_server(timeout_sec=15.0):
            resultat["goal"] = {"envoye": False, "message": "serveur d'actions absent"}
            return resultat

        goal = ExecuteSkill.Goal()
        goal.mission_id = ""
        if dyaw != 0.0:
            # La rotation est une skill distincte : son effet se mesure au lacet, pas au
            # déplacement. Mélanger les deux fausserait la mesure.
            goal.skill = "rotate"
            goal.params_json = json.dumps({"angle_rad": dyaw})
        else:
            goal.skill = "move_relative"
            goal.params_json = json.dumps({"dx_m": dx, "dy_m": dy})
        goal.timeout_s = float(self.args.timeout)
        envoi = self.client_skill.send_goal_async(goal)
        rclpy.spin_until_future_complete(self, envoi, timeout_sec=15.0)
        handle = envoi.result()
        if handle is None or not handle.accepted:
            resultat["goal"] = {"accepte": False}
            return resultat

        fin = handle.get_result_async()
        rclpy.spin_until_future_complete(self, fin, timeout_sec=float(self.args.timeout) + 15.0)
        if not fin.done() or fin.result() is None:
            resultat["goal"] = {"accepte": True, "resultat": "délai dépassé"}
            return resultat
        res = fin.result().result
        arrivee = self._position()

        # Déplacement projeté sur l'axe demandé : une marche arrière est un déplacement
        # négatif, pas une grandeur absolue. Comparer |déplacement| à un dx négatif donnait
        # un écart de 193 % pour un mouvement parfaitement correct.
        dx_mesure = arrivee[0] - depart[0]
        dy_mesure = arrivee[1] - depart[1]
        rotation_mesuree = self._lacet_actuel() - lacet_depart
        # Repli dans ]-pi, pi] : un demi-tour peut être rapporté +pi ou -pi selon le sens.
        rotation_mesuree = math.atan2(math.sin(rotation_mesuree), math.cos(rotation_mesuree))
        net = math.hypot(dx_mesure, dy_mesure)
        chemin = self._chemin()
        if dyaw != 0.0:
            # En rotation, c'est le lacet qui compte ; un déplacement résiduel est un défaut.
            ecart = rotation_mesuree - dyaw
        elif dy != 0.0:
            ecart = dy_mesure - dy
        else:
            ecart = dx_mesure - dx
        resultat |= {
            "goal": {
                "accepte": True,
                "outcome": int(res.outcome),
                "code": res.error_code,
                "message": res.message,
                "result_json": res.result_json,
            },
            "odom_arrivee": {"x": round(arrivee[0], 4), "y": round(arrivee[1], 4),
                             "lacet_rad": round(self._lacet_actuel(), 4)},
            "mesure": {
                "net_m": round(net, 4),
                "deplacement_x_m": round(dx_mesure, 4),
                "deplacement_y_m": round(dy_mesure, 4),
                "rotation_rad": round(rotation_mesuree, 4),
                "chemin_m": round(chemin, 4),
                "ecart_m": round(ecart, 4),
                "ecart_relatif_pct": (round(100.0 * ecart / dyaw, 2) if dyaw else
                                      round(100.0 * ecart / dy, 2) if dy else
                                      round(100.0 * ecart / dx, 2) if dx else None),
                "echantillons_odom": len(self.trajectoire),
            },
            # Ce que le réflexe a décidé, comparé à ce que S1 a fait.
            "reflexe": self.reflexe,
            "verdict": "OK" if abs(ecart) <= self.args.tolerance else "ECART",
        }
        return resultat


def main() -> int:
    parseur = argparse.ArgumentParser()
    parseur.add_argument("--dx", type=float, default=0.0, help="déplacement avant, en m")
    parseur.add_argument("--dy", type=float, default=0.0, help="déplacement latéral, en m")
    parseur.add_argument("--dyaw", type=float, default=0.0, help="rotation relative, en rad")
    parseur.add_argument("--vitesse", type=float, default=0.10)
    parseur.add_argument("--timeout", type=float, default=60.0)
    parseur.add_argument("--tolerance", type=float, default=0.02)
    args = parseur.parse_args()

    rclpy.init()
    noeud = Scenario(args)
    try:
        resultat = noeud.executer()
    except Exception as exc:                      # noqa: BLE001 - on veut la cause au rapport
        resultat = {"erreur": f"{type(exc).__name__}: {exc}"}
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    print(json.dumps(resultat, indent=2, ensure_ascii=False))
    return 0 if resultat.get("verdict") == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
