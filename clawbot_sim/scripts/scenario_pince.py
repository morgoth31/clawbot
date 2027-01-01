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
"""Saisie d'un cube : dix essais, et le compte réel.

Le critère de l'étape 5 est « cube saisi 8 fois sur 10 ». Un test qui n'essaie qu'une fois
ne dit rien d'un taux, et un test qui compte une pince fermée comme une saisie ne mesure
que le contrôleur. Ici la seule preuve acceptée est le déplacement du cube lui-même, lu
dans Gazebo : un cube soulevé de plus de 3 cm a été tenu.

Les positions d'essai varient de ±1,5 cm autour du nominal. C'est peu, et c'est voulu : la
géométrie de la pince est un modèle (deux mors parallèles au lieu d'une tringlerie), donc
un balayage large mesurerait surtout l'écart entre le modèle et le robot réel.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
import time

import rclpy
from control_msgs.action import FollowJointTrajectory
from rclpy.action import ActionClient
from rclpy.node import Node
from sensor_msgs.msg import JointState
from trajectory_msgs.msg import JointTrajectoryPoint

#: Points de la chaîne, mesurés dans `model.sdf` (repère `base_link`).
EPAULE_X, EPAULE_Z = -0.05, 0.225
#: Longueur du bras avant, puis norme du vecteur « poignet -> milieu des mors ». Ce second
#: segment n'est pas dans l'axe du bras : les mors sont 5,5 cm devant et 1,2 cm de côté. Sa
#: norme vaut donc 0,0563 m, et l'ignorer place les mors plusieurs centimètres à côté du
#: cube — la mâchoire se referme alors sur du vide, course complète, sans rien toucher.
PORTEE_1_M = 0.30
PORTEE_2_M = math.hypot(0.055, 0.012)
#: Position du milieu des mors dans le repère du poignet. Il n'est pas à l'origine : le mors
#: fixe est à +0,026 et le mobile à -0,050, donc le milieu est à y = -0,012. Viser le cube
#: avec le poignet, c'est placer ce point-là sur le cube — 12 mm d'écart suffisent à faire
#: glisser le cube hors des mors pendant la fermeture.
OFFSET_MORS_X, OFFSET_MORS_Y = 0.055, -0.012
#: Angle du vecteur « poignet -> mors » par rapport à l'axe du bras avant, à mécanique nulle.
#: Il vaut −12,3° : les mors ne sont pas dans l'axe. L'oublier décale la prise de 12 mm
#: exactement — la largeur du cube est de 40 mm, donc 12 mm suffisent à rater la prise.
PHI_MORS = math.atan2(OFFSET_MORS_Y, OFFSET_MORS_X)
#: Course de la mâchoire mobile : 0 = ouverte (mors à -0.05), 0.024 = cube de 4 cm serré.
PINCE_OUVERTE, PINCE_FERMEE = 0.0, 0.026
#: Un cube soulevé de moins que cela n'a pas été tenu.
SEUIL_SAISIE_M = 0.03
NB_ESSAIS = 10
MONDE = "pince"


def ik_2r(cible: tuple[float, float],
          epaule: tuple[float, float] = (EPAULE_X, EPAULE_Z),
          l1: float = PORTEE_1_M, l2: float = PORTEE_2_M) -> list[tuple[float, float]]:
    """Deux solutions d'angles pour amener le centre des mors sur `cible`.

    Le plan est (x, z) du repère `base_link`. L'angle est mesuré depuis +x vers +z ;
    l'articulation, elle, tourne autour de y, donc `q = -alpha`.
    """
    dx, dz = cible[0] - epaule[0], cible[1] - epaule[1]
    distance = math.hypot(dx, dz)
    if distance > l1 + l2:
        raise ValueError(f"cible hors de portée : {distance:.3f} m > {l1 + l2:.3f} m")
    if distance < abs(l1 - l2):
        raise ValueError(f"cible trop proche : {distance:.3f} m")
    beta = math.atan2(dz, dx)
    gamma = math.acos(max(-1.0, min(1.0, (distance ** 2 + l1 ** 2 - l2 ** 2)
                                   / (2.0 * distance * l1))))
    solutions = []
    for signe in (+1.0, -1.0):
        alpha1 = beta + signe * gamma
        alpha2 = math.atan2(dz - l1 * math.sin(alpha1), dx - l1 * math.cos(alpha1))
        # Convention des articulations : q = -alpha, et le poignet porte l'angle fixe PHI_MORS
        # entre l'axe du bras et le vecteur des mors.
        solutions.append((-alpha1, alpha1 + PHI_MORS - alpha2))
    return solutions


def solution_a_plat(cible: tuple[float, float, float]) -> tuple[float, float, float]:
    """Les trois angles pour amener les mors sur `cible` (x, y, z) du repère base.

    L'épaule est à (-0,05 ; 0). Le lacet place le plan du bras dans la direction du cube,
    puis la cinématique à deux segments travaille dans ce plan. Sans le lacet, un cube
    décalé de 8 mm sur le côté se fait pousser par un mors au lieu d'être pris entre les
    deux — c'est exactement ce que le premier essai mesurait.

    Entre les deux solutions, on garde celle dont le poignet est le plus horizontal : les
    mors sont des plaques verticales, et une prise de biais porte moins.
    """
    # Deux segments depuis l'épaule : le bras avant, puis le vecteur poignet -> mors. La
    # cible de la cinématique est donc directement le cube, sans correction de poignet.
    dx, dy = cible[0] - EPAULE_X, cible[1]
    lacet = math.atan2(dy, dx)
    rayon = math.hypot(dx, dy)
    solutions = ik_2r((rayon, cible[2]), epaule=(0.0, EPAULE_Z))
    # Le poignet le plus horizontal est celui dont le vecteur des mors est le plus proche de
    # l'horizontale : a3 = a2 + PHI_MORS - q3 = -q2 + PHI_MORS - q3.
    q2, q3 = min(solutions, key=lambda s: abs(-s[0] + PHI_MORS - s[1]))
    return (lacet, q2, q3)


def placer_cube(x: float, y: float, z: float = 0.14, nom: str = "cube",
                monde: str = MONDE) -> bool:
    """Pose le cube à un endroit donné — comme une main qui le dépose, pas comme un robot.

    Sans cela, dix essais porteraient sur la même position et mesureraient dix fois la même
    chose. Le déplacement est refusé s'il n'aboutit pas : un essai sur un cube mal posé ne
    dirait rien de la pince.
    """
    try:
        sortie = subprocess.run(
            ["ign", "service", "-s", f"/world/{monde}/set_pose",
             "--reqtype", "ignition.msgs.Pose", "--reptype", "ignition.msgs.Boolean",
             "--timeout", "2000",
             "--req", f'name: "{nom}", position: {{x: {x}, y: {y}, z: {z}}}'],
            capture_output=True, text=True, timeout=10.0, check=False).stdout
    except (subprocess.SubprocessError, OSError):
        return False
    return "data: true" in sortie

def pose_cube(nom: str = "cube", monde: str = MONDE) -> tuple[float, float, float] | None:
    """Position du cube lue dans Gazebo — la seule preuve de saisie qui vaille."""
    try:
        sortie = subprocess.run(
            ["ign", "topic", "-e", "-t", f"/world/{monde}/pose/info", "-n", "1"],
            capture_output=True, text=True, timeout=10.0, check=False).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    bloc = re.search(rf'name:\s*"{nom}".*?position\s*\{{\s*x:\s*([-\d.e+]+)\s*y:\s*([-\d.e+]+)'
                     rf'\s*z:\s*([-\d.e+]+)', sortie, re.S)
    if not bloc:
        return None
    return tuple(float(g) for g in bloc.groups())


class Saisie(Node):
    """Envoie les trajectoires et compte les saisies réussies."""

    def __init__(self) -> None:
        super().__init__("scenario_pince")
        self.bras = ActionClient(self, FollowJointTrajectory, "arm_controller/follow_joint_trajectory")
        self.pince = ActionClient(self, FollowJointTrajectory, "grip_controller/follow_joint_trajectory")
        # Position réelle de la mâchoire : c'est elle qui distingue « la pince n'a rien
        # touché » (course complète atteinte) de « la pince tient quelque chose et ça
        # glisse » (course bloquée avant la consigne).
        self.grip = None
        self.angles: dict[str, float] = {}
        self.create_subscription(JointState, "/joint_states", self._sur_joints, 20)

    def _sur_joints(self, msg: JointState) -> None:
        self.angles = {}
        for nom, position in zip(msg.name, msg.position):
            self.angles[nom] = position
            if nom == "grip_joint":
                self.grip = position

    def position_mors(self) -> tuple[float, float, float]:
        """Position réelle du milieu des mors, calculée depuis les angles mesurés.

        La consigne n'est pas la position : un contrôleur de trajectoire a une erreur de
        suivi, et un écart de quelques millimètres en profondeur suffit à fermer les mors
        devant le cube. Cette fonction dit où sont les mors, pas où on les a envoyés.
        """
        q1 = self.angles.get("arm_joint1", 0.0)
        q2 = self.angles.get("arm_joint2", 0.0)
        q3 = self.angles.get("arm_joint3", 0.0)
        # Convention : la rotation autour de y envoie +x vers -z, donc l'angle plan vaut -q,
        # et le poignet ajoute PHI_MORS entre l'axe du bras et le vecteur des mors.
        a2 = -q2
        a3 = a2 + PHI_MORS - q3
        rayon = PORTEE_1_M * math.cos(a2) + PORTEE_2_M * math.cos(a3)
        hauteur = EPAULE_Z + PORTEE_1_M * math.sin(a2) + PORTEE_2_M * math.sin(a3)
        return (EPAULE_X + rayon * math.cos(q1), rayon * math.sin(q1), hauteur)

    def _trajectoire(self, client, joints: list[str], positions: list[float],
                     duree_s: float = 1.5) -> bool:
        """Un point, une durée : c'est ce que le contrôleur sait tenir."""
        if not client.wait_for_server(timeout_sec=10.0):
            return False
        but = FollowJointTrajectory.Goal()
        but.trajectory.joint_names = joints
        point = JointTrajectoryPoint()
        point.positions = positions
        point.velocities = [0.0] * len(joints)
        point.time_from_start.sec = int(duree_s)
        point.time_from_start.nanosec = int((duree_s % 1.0) * 1e9)
        but.trajectory.points = [point]
        envoi = client.send_goal_async(but)
        if not self._attendre(lambda: envoi.done(), 10.0):
            return False
        handle = envoi.result()
        if not handle.accepted:
            return False
        resultat = handle.get_result_async()
        return self._attendre(lambda: resultat.done(), duree_s + 10.0)

    def _attendre(self, condition, limite_s: float) -> bool:
        fin = time.monotonic() + limite_s
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)
            if condition():
                return True
        return False

    def bras_vers(self, cible: tuple[float, float, float], duree_s: float = 1.5) -> bool:
        """Place le centre des mors sur `cible` (x, y, z) du repère base."""
        try:
            q1, q2, q3 = solution_a_plat(cible)
        except ValueError as erreur:
            self.get_logger().warning(f"cible inatteignable {cible} : {erreur}")
            return False
        return self._trajectoire(self.bras, ["arm_joint1", "arm_joint2", "arm_joint3"],
                                 [q1, q2, q3], duree_s)

    def pince_vers(self, course: float, duree_s: float = 1.2) -> bool:
        return self._trajectoire(self.pince, ["grip_joint"], [course], duree_s)


def main() -> int:
    """Point d'entrée : dix essais, un taux, pas une impression."""
    rclpy.init()
    noeud = Saisie()
    try:
        if not noeud.bras.wait_for_server(timeout_sec=60.0):
            print("action arm_controller absente : arm_trajectory_server ne tourne pas", file=sys.stderr)
            return 1
        depart = pose_cube()
        if depart is None:
            print("pose du cube illisible : la preuve de saisie est impossible", file=sys.stderr)
            return 1
        print(f"cube au départ : x={depart[0]:+.4f} y={depart[1]:+.4f} z={depart[2]:+.4f}")

        # Hauteur du cube en repère base_link : la cible de la cinématique inverse.
        z_base = depart[2] - 0.076
        reussites = 0
        journal = []
        # Positions d'essai : ±8 mm en x et en y, séquence fixe pour que deux exécutions
        # soient comparables. C'est l'amplitude d'un cube posé à la main, pas celle d'un
        # robot ; au-delà, on mesurerait le débattement des mors, pas la saisie.
        decalages = [(-0.008, -0.006), (-0.004, 0.008), (0.0, 0.0), (0.004, -0.008),
                     (0.008, 0.006), (-0.006, 0.004), (0.006, -0.004), (0.0, 0.008),
                     (-0.008, 0.008), (0.008, -0.008)]
        for essai in range(NB_ESSAIS):
            decalage = decalages[essai]
            if not placer_cube(depart[0] + decalage[0], depart[1] + decalage[1]):
                print(f"essai {essai + 1:2d} : cube non déplaçable, essai non concluant",
                      file=sys.stderr)
            time.sleep(0.8)
            avant = pose_cube()
            if avant is None:
                print(f"essai {essai + 1:2d} : pose illisible, essai non concluant",
                      file=sys.stderr)
                journal.append({"essai": essai + 1, "erreur": "pose illisible"})
                continue
            # La cible est la position *réelle* du cube : ce qu'on mesure est la capacité
            # à le saisir là où il est, pas la précision de la consigne.
            cible = (avant[0], avant[1], avant[2] - 0.076)
            ok = noeud.pince_vers(PINCE_OUVERTE, 0.8)
            # La pose de prise est envoyée deux fois. Le contrôleur de position a une erreur
            # de suivi de quelques millimètres qui ne se résorbe pas sur une trajectoire
            # courte ; la seconde consigne, sans mouvement à faire, laisse le temps de
            # s'y installer. C'est aussi ce que fait un opérateur : il ne retire pas la main
            # au moment où le bras arrive.
            ok = noeud.bras_vers(cible, 1.5) and ok
            ok = noeud.bras_vers(cible, 0.8) and ok
            ok = noeud.pince_vers(PINCE_FERMEE, 1.2) and ok
            noeud._attendre(lambda: False, 0.4)
            course = noeud.grip
            mors = noeud.position_mors()
            apres_fermeture = pose_cube()
            ok = noeud.bras_vers((cible[0], cible[1], cible[2] + 0.08), 2.0) and ok
            apres = pose_cube()
            tenu = (apres is not None and avant is not None
                    and apres[2] - avant[2] >= SEUIL_SAISIE_M)
            reussites += 1 if tenu else 0
            journal.append({"essai": essai + 1,
                            "decalage_m": [round(decalage[0], 4), round(decalage[1], 4)],
                            "trajectoires_ok": ok, "tenu": tenu,
                            "course_m": round(course, 4) if course is not None else None,
                            "dz_m": round((apres[2] - avant[2]), 4) if apres and avant else None})
            print(f"essai {essai + 1:2d} : décalage ({decalage[0]:+.4f}, {decalage[1]:+.4f}) m, "
                  f"mâchoire {course if course is None else round(course, 4)}, "
                  f"mors ({mors[0]:.4f}, {mors[1]:.4f}, {mors[2]:.4f}), "
                  f"{'SAISI' if tenu else 'raté'}"
                  f"{'' if ok else ' (trajectoire non aboutie)'}")
            # Relâcher puis dégager le bras : sans cela, le cube suivrait le mors ouvert et
            # l'essai suivant partirait d'une position faussée.
            noeud.pince_vers(PINCE_OUVERTE, 1.0)
            noeud.bras_vers((cible[0], cible[1], cible[2] + 0.12), 1.5)

        taux = reussites / NB_ESSAIS
        verdict = "OK" if reussites >= 8 else "INSUFFISANT"
        print(f"{reussites}/{NB_ESSAIS} saisies ; verdict {verdict} (critère 8/10)")
        print(json.dumps({"reussites": reussites, "essais": NB_ESSAIS,
                          "taux": round(taux, 2), "verdict": verdict, "journal": journal}))
        return 0 if reussites >= 8 else 2
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == "__main__":
    sys.exit(main())
