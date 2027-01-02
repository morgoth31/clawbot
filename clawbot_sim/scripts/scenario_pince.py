#!/usr/bin/env python3
# Copyright 2026 Clawbot
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Saisie d'une balle de 4 cm, base déjà placée : dix essais, et le compte réel (P5-04).

Remplace le scénario de l'ancien bras (deux segments, 30 cm, mâchoire coulissante), dont la
géométrie n'existe plus. Ici les angles viennent de `saisie.planifier()`, le calcul du robot, et
tout passe par `arm_controller` et `grip_controller`, donc par la réservation et `arm_guard`.

Seule preuve acceptée : la balle elle-même, lue dans Gazebo, montée de plus de 3 cm et encore là
deux secondes plus tard. Sortie 0 si 9 essais sur 10 tiennent.
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time

import rclpy
from control_msgs.action import FollowJointTrajectory
from rclpy.action import ActionClient
from rclpy.node import Node
from trajectory_msgs.msg import JointTrajectoryPoint

from clawbot_executive.saisie import planifier

AXES = [f"arm_joint{i}" for i in range(1, 6)]
TRANSPORT = (0.0, math.pi / 2, -math.pi / 2, -math.pi / 2, 0.0)
MONDE, ROBOT = "pince", "clawbot"
DIAMETRE_M, TABLE_Z_M = 0.04, 0.12
#: Hauteur de `base_link` au-dessus du sol dans le modèle (roues comprises).
BASE_Z_M = 0.076
SEUIL_LEVEE_M, CRITERE, GRIP_LARGE = 0.03, 9, -1.0
#: (x, y) de la balle dans le monde, robot à l'origine. Séquence fixe, comparable d'une fois sur
#: l'autre : c'est l'écart d'une base posée par Nav2, pas un balayage de tout le volume.
POSITIONS = ((0.33, 0.0), (0.31, 0.0), (0.35, 0.0), (0.33, 0.03), (0.33, -0.03),
             (0.31, 0.02), (0.35, -0.02), (0.32, -0.04), (0.34, 0.04), (0.33, 0.01))
_NOMBRE = r"(-?[\d.]+(?:e-?\d+)?)"


def lire_pose(sortie: str):
    """((x, y, z), lacet) depuis la sortie de `ign model -p`, ou None."""
    v = re.findall(rf"\[{_NOMBRE} {_NOMBRE} {_NOMBRE}\]", sortie)
    if len(v) < 2:
        return None
    return tuple(float(a) for a in v[0]), float(v[1][2])


def dans_la_base(objet, robot, lacet: float) -> tuple[float, float, float]:
    """Point du monde -> `base_link`."""
    dx, dy = objet[0] - robot[0], objet[1] - robot[1]
    return (math.cos(lacet) * dx + math.sin(lacet) * dy,
            -math.sin(lacet) * dx + math.cos(lacet) * dy, objet[2] - BASE_Z_M)


def tenue(avant_z: float, leve_z: float, plus_tard_z: float) -> bool:
    return min(leve_z, plus_tard_z) - avant_z >= SEUIL_LEVEE_M


def pose(nom: str, essais: int = 3):
    """Lit la pose Gazebo du modèle `nom`, avec jusqu'à 3 tentatives en cas de lecture illisible."""
    for i in range(max(1, essais)):
        try:
            sortie = subprocess.run(["ign", "model", "-m", nom, "-p"], capture_output=True,
                                    text=True, timeout=20, check=False).stdout
        except (subprocess.SubprocessError, OSError):
            sortie = ""
        p = lire_pose(sortie)
        if p is not None:
            return p
        if i + 1 < essais:
            time.sleep(0.2)
    return None


def sdf_balle(nom: str) -> str:
    """Balle orange de 4 cm, 30 g. Une sphère : un cube entre des mors maillés écroule la
    vitesse de Gazebo. L'amortissement remplace le frottement de roulement, absent du modèle."""
    return f"""<?xml version="1.0"?><sdf version="1.8"><model name="{nom}"><link name="lien">
<inertial><mass>0.03</mass><inertia><ixx>1e-5</ixx><iyy>1e-5</iyy><izz>1e-5</izz></inertia></inertial>
<velocity_decay><linear>0.05</linear><angular>0.2</angular></velocity_decay>
<collision name="c"><geometry><sphere><radius>{DIAMETRE_M / 2}</radius></sphere></geometry>
<surface><friction><ode><mu>1.2</mu><mu2>1.2</mu2></ode></friction></surface></collision>
<visual name="v"><geometry><sphere><radius>{DIAMETRE_M / 2}</radius></sphere></geometry>
<material><ambient>0.9 0.45 0.05 1</ambient><diffuse>0.9 0.45 0.05 1</diffuse></material></visual>
</link></model></sdf>"""


def _lancer(commande: list[str], garder_sortie: bool = False) -> str:
    try:
        termine = subprocess.run(commande, capture_output=True, text=True, timeout=30,
                                 check=False)
    except (subprocess.SubprocessError, OSError):
        return ""
    if garder_sortie:
        return (termine.stdout or "") + (termine.stderr or "")
    return termine.stdout


def creer_balle(nom: str, x: float, y: float) -> None:
    """Objet NEUF : déplacer l'ancien lui laisse sa vitesse, il roule hors de la table et finit
    par faire planter le moteur physique."""
    with tempfile.NamedTemporaryFile("w", suffix=".sdf", delete=False) as f:
        f.write(sdf_balle(nom))
    sortie = _lancer(["ros2", "run", "ros_gz_sim", "create", "-world", MONDE, "-name", nom,
                      "-file", f.name,
                      "-x", str(x), "-y", str(y), "-z", str(TABLE_Z_M + DIAMETRE_M / 2 + 0.001)],
                     garder_sortie=True)
    os.unlink(f.name)
    # Une création qui échoue en silence se lisait « balle absente ou qui roule » : le motif
    # accusait la balle alors que le service de création n'avait rien fait.
    if "OK creation" not in sortie:
        print(f"creation de {nom} en ({x}, {y}) SANS succes : {sortie.strip()[-300:]}",
              file=sys.stderr, flush=True)


def retirer(nom: str) -> None:
    _lancer(["ign", "service", "-s", f"/world/{MONDE}/remove", "--reqtype",
             "ignition.msgs.Entity", "--reptype", "ignition.msgs.Boolean", "--timeout", "5000",
             "--req", f'name: "{nom}" type: MODEL'])


class Saisie(Node):
    def __init__(self) -> None:
        super().__init__("scenario_pince")
        self.bras = ActionClient(self, FollowJointTrajectory,
                                 "arm_controller/follow_joint_trajectory")
        self.pince = ActionClient(self, FollowJointTrajectory,
                                  "grip_controller/follow_joint_trajectory")

    def attendre(self, condition, limite_s: float) -> bool:
        fin = time.monotonic() + limite_s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
            if condition():
                return True
        return False

    def envoyer(self, client, noms, positions, duree_s: float) -> dict:
        """Code et texte du RÉSULTAT : « but accepté » ne veut pas dire « geste exécuté »."""
        but = FollowJointTrajectory.Goal()
        but.trajectory.joint_names = list(noms)
        point = JointTrajectoryPoint(positions=[float(q) for q in positions])
        point.time_from_start.sec = int(duree_s)
        but.trajectory.points = [point]
        envoi = client.send_goal_async(but)
        if not self.attendre(envoi.done, 10.0) or not envoi.result().accepted:
            return {"code": None, "texte": "but refusé"}
        resultat = envoi.result().get_result_async()
        if not self.attendre(resultat.done, duree_s + 40.0):
            return {"code": None, "texte": "sans réponse"}
        r = resultat.result().result
        return {"code": int(r.error_code), "texte": r.error_string}

    def vers(self, q, duree_s: float = 3) -> dict:
        return self.envoyer(self.bras, AXES, q, duree_s)

    def serrer(self, q: float, duree_s: float = 3) -> dict:
        return self.envoyer(self.pince, ["grip_joint"], [q], duree_s)

    def attendre_immobile(self, nom: str):
        """Pose de la balle quand elle ne bouge plus (1 mm entre deux lectures), sinon None."""
        avant = None
        for _ in range(8):
            self.attendre(lambda: False, 1.0)
            p = pose(nom)
            if p and avant and math.dist(p[0], avant[0]) < 0.001:
                return p
            avant = p
        return None

    def essai(self, objet: str, x: float, y: float) -> dict:
        """Un essai. Chaque échec porte le nom de l'étape et le motif."""
        # Bras dégagé AVANT de poser la balle, sinon il la pousse en rentrant.
        etapes = {"degagement": self.vers(TRANSPORT)}
        if etapes["degagement"]["code"] != 0:
            return {"tenu": False, "motif": "degagement", "etapes": etapes}
        creer_balle(objet, x, y)
        robot, avant = pose(ROBOT), self.attendre_immobile(objet)
        if robot is None or avant is None:
            return {"tenu": False, "motif": "balle absente ou qui roule"}
        cible = dans_la_base(avant[0], *robot)
        plan, motif = planifier(cible, DIAMETRE_M, TABLE_Z_M - BASE_Z_M)
        if plan is None:
            return {"tenu": False, "motif": motif, "cible": [round(c, 4) for c in cible]}
        suite = (("ouverture", lambda: self.serrer(plan.pince_ouverte)),
                 ("approche", lambda: self.vers(plan.approche)),
                 ("descente", lambda: self.vers(plan.saisie)),
                 ("fermeture", lambda: self.serrer(plan.pince_serree)),
                 ("levee", lambda: self.vers(plan.levee)))
        for nom, action in suite:
            etapes[nom] = action()
            if etapes[nom]["code"] != 0:
                return {"tenu": False, "motif": nom, "etapes": etapes}
        leve = pose(objet)
        self.attendre(lambda: False, 2.0)
        apres, robot_fin = pose(objet), pose(ROBOT)
        tenu = bool(leve and apres) and tenue(avant[0][2], leve[0][2], apres[0][2])
        bilan = {"tenu": tenu, "motif": "" if tenu else "balle perdue", "etapes": etapes,
                 "cible": [round(c, 4) for c in cible],
                 "tangage_deg": round(math.degrees(plan.tangage)),
                 "montee_mm": round(1000 * (apres[0][2] - avant[0][2]), 1) if apres else None,
                 "base_glisse_mm": round(1000 * math.dist(robot[0][:2], robot_fin[0][:2]), 1)
                 if robot_fin else None}
        self.serrer(GRIP_LARGE)
        return bilan


def main() -> int:
    rclpy.init()
    noeud, journal = Saisie(), []
    try:
        for client, nom in ((noeud.bras, "arm_controller"), (noeud.pince, "grip_controller")):
            if not client.wait_for_server(timeout_sec=60.0):
                print(f"action {nom} absente", file=sys.stderr)
                return 1
        for i, (x, y) in enumerate(POSITIONS, 1):
            r = {"essai": i, "balle": [x, y], **noeud.essai(f"balle_{i}", x, y)}
            retirer(f"balle_{i}")
            journal.append(r)
            print(f"essai {i:2d} ({x:.2f}, {y:+.2f}) : "
                  f"{'TENUE' if r['tenu'] else 'échec, ' + r['motif']}"
                  f", montée {r.get('montee_mm')} mm", file=sys.stderr, flush=True)
        reussites = sum(r["tenu"] for r in journal)
        print(json.dumps({"reussites": reussites, "essais": len(journal), "critere": CRITERE,
                          "statut": "CONFORME" if reussites >= CRITERE else "NON_CONFORME",
                          "journal": journal}, ensure_ascii=False, indent=1))
        return 0 if reussites >= CRITERE else 2
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
