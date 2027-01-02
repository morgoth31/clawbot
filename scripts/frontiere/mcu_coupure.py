"""mcu_coupure.py — tue S1 en plein trajet et mesure l'arret de la base (bloc 5).

Le trajet est un vrai skill (`move_relative`) passe par l'action `/clawbot/execute_skill`,
donc la consigne atteint les roues par la chaine S1 -> mcu_simule -> pont (lancement
`moteurs:=mcu`). On tue le processus `reflex_translation_node` au milieu du trajet, puis on
lit `/odom` : derniere position ou la base a bouge, position finale, delai d'arret.

Critere : base immobile apres l'arret (moins de 5 mm parcourus apres le dernier mouvement),
et delai proche de `cmd_timeout_s` (0,3 s) plus la periode d'echantillonnage de `/odom`.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time

import rclpy
from clawbot_interfaces.action import ExecuteSkill
from nav_msgs.msg import Odometry
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

#: Etat des capacites : RELIABLE + TRANSIENT_LOCAL (l'editeur ne republie qu'au changement).
QOS_ETAT = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                      durability=DurabilityPolicy.TRANSIENT_LOCAL)

ACTION = "/clawbot/execute_skill"
#: Deplacement minimal avant de tuer S1 : 5 cm, pour etre sur que le trajet a commence.
DEPART_M = 0.05
#: Fenetre d'observation apres la mort de S1.
APRES_S = 4.0
#: Seuil de mouvement retenu pour dater le dernier deplacement (0,5 mm par echantillon).
SEUIL_M = 0.0005


class Sonde(Node):
    def __init__(self) -> None:
        super().__init__("mcu_coupure")
        self.positions: list[tuple[float, float, float]] = []
        self.etat_capacites: str | None = None
        self.create_subscription(Odometry, "/odom", self._odom, 20)
        self.create_subscription(String, "/clawbot/capabilities/state",
                                 self._capacites, QOS_ETAT)
        self.client = ActionClient(self, ExecuteSkill, ACTION)

    def _odom(self, msg: Odometry) -> None:
        p = msg.pose.pose.position
        self.positions.append((time.monotonic(), p.x, p.y))

    def _capacites(self, msg: String) -> None:
        self.etat_capacites = msg.data

    def capacites_pretes(self) -> bool:
        """`base` et `lidar` ACTIVE : sans elles, move_relative est refuse (mesure du 10 h 31)."""
        if not self.etat_capacites:
            return False
        try:
            charge = json.loads(self.etat_capacites)
        except ValueError:
            return False
        etats = {c.get("name"): c.get("state") for c in charge.get("capabilities", [])}
        return etats.get("base") == "ACTIVE" and etats.get("lidar") == "ACTIVE"

    def attendre(self, duree: float) -> None:
        fin = time.monotonic() + duree
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.02)

    def jusqu_a(self, condition, limite_s: float) -> bool:
        fin = time.monotonic() + limite_s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.02)
            if condition():
                return True
        return False

    def essai(self, dossier: str) -> int:
        if not self.client.wait_for_server(timeout_sec=30.0):
            print("action /clawbot/execute_skill absente", flush=True)
            return 1
        self.jusqu_a(lambda: len(self.positions) > 0, 10.0)
        if not self.positions:
            print("/odom muet", flush=True)
            return 1
        if not self.jusqu_a(self.capacites_pretes, 45.0):
            print(f"capacites non actives : {self.etat_capacites}", flush=True)
            return 1
        depart = self.positions[-1][1]
        goal = ExecuteSkill.Goal()
        goal.skill = "move_relative"
        goal.params_json = json.dumps({"dx_m": 0.8, "max_speed_mps": 0.15})
        goal.timeout_s = 30.0
        envoi = self.client.send_goal_async(goal)
        if not self.jusqu_a(envoi.done, 15.0) or not envoi.result().accepted:
            print("objectif refuse par le serveur", flush=True)
            return 1
        parti = self.jusqu_a(lambda: abs(self.positions[-1][1] - depart) >= DEPART_M, 25.0)
        if not parti:
            print("la base n'a pas demarre : aucun trajet a interrompre", flush=True)
            suivi = envoi.result().get_result_async()
            if self.jusqu_a(suivi.done, 3.0):
                r = suivi.result().result
                print(f"  skill move_relative : outcome={getattr(r, 'outcome', None)} "
                      f"code={getattr(r, 'error_code', '')} "
                      f"message={getattr(r, 'message', '')}", flush=True)
            return 1
        avant = self.positions[-1][1]
        t_kill = time.monotonic()
        tue = subprocess.run(["pkill", "-9", "-f", "reflex_translation_node"],
                             capture_output=True, text=True, check=False)
        self.attendre(APRES_S)
        apres = [p for p in self.positions if p[0] >= t_kill]
        if len(apres) < 3:
            print("/odom muet apres la coupure", flush=True)
            return 1
        dernier_mouvement = t_kill
        for (t0, x0, _), (t1, x1, _) in zip(self.positions, self.positions[1:]):
            if t1 >= t_kill and abs(x1 - x0) > SEUIL_M:
                dernier_mouvement = t1
        final = self.positions[-1]
        resultat = {
            "s1_tue": tue.returncode == 0,
            "position_au_kill_m": round(avant, 4),
            "position_finale_m": round(final[1], 4),
            "glissement_apres_coupure_m": round(abs(final[1] - avant), 4),
            "glissement_apres_arret_m": round(abs(final[1] - self._x(dernier_mouvement)), 4),
            "delai_arret_s": round(dernier_mouvement - t_kill, 2),
            "echantillons_odom_apres_kill": len(apres),
            "duree_observation_s": round(final[0] - t_kill, 2),
        }
        fichier = f"{dossier}/mcu-coupure.json"
        with open(fichier, "w", encoding="utf-8") as flux:
            json.dump(resultat, flux, indent=1)
        print(json.dumps(resultat), flush=True)
        return 0

    def _x(self, t: float) -> float:
        return min(self.positions, key=lambda p: abs(p[0] - t))[1]


def main() -> int:
    dossier = sys.argv[1] if len(sys.argv) > 1 else "/ws/tests/frontiere/mcu"
    rclpy.init()
    sonde = Sonde()
    try:
        return sonde.essai(dossier)
    finally:
        sonde.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
