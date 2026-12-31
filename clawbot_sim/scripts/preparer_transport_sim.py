#!/usr/bin/env python3
"""Précondition des scénarios SIM, avec mesure du bras (jamais sur le robot).

Réutilise les poses et le mapping existants. N'arme la base que sur option explicite
pour les harnais de simulation. Ne constitue pas un planificateur de manipulation.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from pathlib import Path
import time

import yaml

from clawbot_sim.etat_bras_sim import charger_specs


def cible_transport(mapping, poses):
    specs = charger_specs(mapping)
    pose = yaml.safe_load(Path(poses).read_text(encoding='utf-8'))['poses']['repos']
    angles = pose['servo_deg']
    if len(angles) != len(specs) or not all(s.min_deg <= a <= s.max_deg for s, a in zip(specs, angles)):
        raise ValueError('pose repos hors limites')
    return [s.joint for s in specs], [s.to_joint_rad(a) for s, a in zip(specs, angles)], angles


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--armer-base', action='store_true', help='harnais SIM seulement')
    args = parser.parse_args()
    # Garde-fou conservé : pas de matériel joignable, et jamais le domaine du robot (28).
    # Le domaine 30 n'est plus imposé — c'est le numéro d'une session de banc, pas une
    # propriété de sûreté, et le figer empêchait toute autre session SIM de préparer le bras.
    if (os.getenv('ROS_LOCALHOST_ONLY') != '1'
            or os.getenv('ROS_DOMAIN_ID') == '28'
            or glob.glob('/dev/ttyUSB*') or glob.glob('/dev/ttyACM*')):
        raise SystemExit('Refus : exécuter uniquement dans le conteneur SIM local sans matériel.')
    import rclpy
    from rclpy.action import ActionClient
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, DurabilityPolicy, ReliabilityPolicy
    from std_msgs.msg import String, Int32MultiArray
    from std_srvs.srv import Trigger
    from control_msgs.action import FollowJointTrajectory
    from trajectory_msgs.msg import JointTrajectoryPoint
    from builtin_interfaces.msg import Duration
    from action_msgs.msg import GoalStatus

    racine = Path(__file__).resolve().parents[2]
    noms, q, cible = cible_transport(racine/'clawbot_arm_controller/config/arm_controller.yaml',
                                     racine/'config/arm_poses.yaml')
    rclpy.init()
    n = Node('preparer_transport_sim')
    mode, etat, mesure = {}, {}, []
    instant = [0.0]

    def doc(message, d):
        d.clear()
        try:
            lu = json.loads(message.data)
            if isinstance(lu, dict):
                d.update(lu)
        except (ValueError, TypeError):
            pass

    def angles(message):
        mesure[:] = list(message.data)
        instant[0] = time.monotonic()

    qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL)
    n.create_subscription(String, '/sim/provenance', lambda m: doc(m, mode), qos)
    n.create_subscription(String, '/safety/state', lambda m: doc(m, etat), qos)
    n.create_subscription(Int32MultiArray, '/arm/servo_angles', angles, 10)

    def attendre(condition, duree):
        fin = time.monotonic()+duree
        while time.monotonic() < fin:
            rclpy.spin_once(n, timeout_sec=.05)
            if condition():
                return True
        return False

    def service(nom):
        c = n.create_client(Trigger, nom)
        if not c.wait_for_service(timeout_sec=5):
            raise RuntimeError(f'{nom} absent')
        f = c.call_async(Trigger.Request())
        if not attendre(f.done, 10) or not f.result().success:
            raise RuntimeError(f'{nom} refusé ou muet')
        n.destroy_client(c)

    def au_repos():
        return (len(mesure) == 6 and time.monotonic()-instant[0] < .5
                and all(a >= 0 and abs(a-b) <= 5 for a,b in zip(mesure,cible)))

    def trajectoire(topic, joints, positions):
        cli = ActionClient(n, FollowJointTrajectory, topic)
        if not cli.wait_for_server(timeout_sec=60):
            raise RuntimeError(f'{topic} absent')
        g = FollowJointTrajectory.Goal()
        g.trajectory.joint_names = joints
        g.trajectory.points = [JointTrajectoryPoint(positions=positions,
                                                     time_from_start=Duration(sec=6))]
        f = cli.send_goal_async(g)
        if not attendre(f.done, 10):
            raise RuntimeError('acceptation inconnue : arrêter le banc SIM avant reprise')
        h = f.result()
        if not h.accepted:
            raise RuntimeError(f'{topic} refusée')
        f = h.get_result_async()
        if not attendre(f.done, 30):
            h.cancel_goal_async()
            attendre(f.done, 5)
            raise RuntimeError('trajectoire non terminée : ne pas armer la base')
        rep = f.result()
        if rep.status != GoalStatus.STATUS_SUCCEEDED or rep.result.error_code != 0:
            raise RuntimeError(f'{topic} échec {rep.status}/{rep.result.error_code}')

    try:
        if not attendre(lambda: mode.get('physique') is False and mode.get('mode') in ('sim','test'), 15):
            raise RuntimeError('provenance SIM/TEST absente')
        # La mesure du bras arrive à 10 Hz : la juger avant le premier message revient à
        # conclure « pas au repos » sur une liste vide. En `sim` ce faux négatif était
        # masqué (on commande le bras), en `hil`/`test` il faisait échouer la préparation
        # avec « état de test inattendu » alors que le backend publiait déjà la pose de
        # repos. Attendre la première mesure, puis juger.
        if not attendre(lambda: len(mesure) == 6, 5):
            raise RuntimeError('angles de servo jamais mesurés : /arm/servo_angles muet')
        if not au_repos():
            if mode['mode'] != 'sim':
                raise RuntimeError('état de test inattendu')
            service('/safety/disarm')
            if not attendre(lambda: etat.get('state') in ('SAFE_IDLE','BOOT_INHIBITED','READY_DISARMED')
                            and not etat.get('estop_latched', True), 5):
                raise RuntimeError('base non désarmée ou arrêt verrouillé')
            # Les contrôleurs sont encore en configuration juste après le lancement : un
            # goal envoyé à ce moment est refusé (`accepted=false`) sans autre explication.
            # Mesuré : « /bras_controller/follow_joint_trajectory refusée » alors que les
            # axes du goal correspondent exactement à ceux du contrôleur. On réessaie,
            # sans jamais changer la consigne.
            dernier = None
            for essai in range(4):
                try:
                    trajectoire('/bras_controller/follow_joint_trajectory', noms[:5], q[:5])
                    trajectoire('/pince_controller/follow_joint_trajectory', noms[5:], q[5:])
                    dernier = None
                    break
                except RuntimeError as exc:
                    dernier = exc
                    attendre(lambda: False, 5)
            if dernier is not None:
                raise dernier
        if not attendre(au_repos, 10):
            raise RuntimeError(f'pose non mesurée : {mesure}')
        if args.armer_base:
            service('/safety/complete_pbit')
            service('/safety/arm_autonomous')
            if not attendre(lambda: etat.get('state') == 'ARMED_AUTONOMOUS' and
                            not etat.get('estop_latched', True), 5):
                raise RuntimeError('armement SIM non constaté')
        print(json.dumps({'mode': mode['mode'], 'pose_mesuree_deg': mesure,
                          'cible_deg': cible, 'base_armee': args.armer_base, 'ok': True}))
        return 0
    except Exception as exc:
        print(json.dumps({'ok': False, 'motif': str(exc)}))
        return 2
    finally:
        n.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
