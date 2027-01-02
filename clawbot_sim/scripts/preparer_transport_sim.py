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
    parser.add_argument('--mesure-flux', dest='mesure_flux', default='',
                        help='écrit la mesure RTF / cadences dans ce fichier JSON')
    args = parser.parse_args()
    # Garde-fou conservé : pas de matériel joignable, et jamais le domaine du robot (28).
    # Le domaine 30 n'est plus imposé — c'est le numéro d'une session de banc, pas une
    # propriété de sûreté, et le figer empêchait toute autre session SIM de préparer le bras.
    # HIL à blanc : deux conteneurs sur un réseau Docker privé, donc pas de boucle locale. La
    # variable seule ne suffit pas : domaine 30 exigé, aucun port série, et plus bas la
    # provenance « physique: false » publiée par la simulation.
    hil_blanc = os.getenv('CLAWBOT_HIL_BLANC') == '1' and os.getenv('ROS_DOMAIN_ID') == '30'
    series = [p for motif in ('ttyUSB*', 'ttyACM*', 'ttyTHS*') for p in glob.glob(f'/dev/{motif}')]
    if ((os.getenv('ROS_LOCALHOST_ONLY') != '1' and not hil_blanc)
            or os.getenv('ROS_DOMAIN_ID') == '28' or series):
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
    mode, etat, mesure, flux = {}, {}, [], None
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

    def mesurer_flux(duree=10.0):
        """RTF par derive de /clock, cadences REELLES de /scan et /odom.

        Le PBIT juge la fraicheur des mesures : sous ~0,8 de facteur temps reel, /scan passe
        sous 8 Hz et il rend `pbit_capteurs_non_sains`. On mesure donc la machine avant de le
        lui demander, au lieu de decouvrir le refus apres coup.
        """
        from rosgraph_msgs.msg import Clock
        from nav_msgs.msg import Odometry
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import LaserScan
        horloge = {'t': [], 'sim': []}
        compte = {'scan': 0, 'odom': 0}

        def lire_clock(m):
            horloge['t'].append(time.monotonic())
            horloge['sim'].append(m.clock.sec + m.clock.nanosec * 1e-9)

        abonnements = [
            n.create_subscription(Clock, '/clock', lire_clock, 50),
            n.create_subscription(LaserScan, '/scan',
                                  lambda m: compte.__setitem__('scan', compte['scan'] + 1),
                                  qos_profile_sensor_data),
            n.create_subscription(Odometry, '/odom',
                                  lambda m: compte.__setitem__('odom', compte['odom'] + 1),
                                  qos_profile_sensor_data),
        ]
        attendre(lambda: False, duree)
        for abonnement in abonnements:
            n.destroy_subscription(abonnement)
        if len(horloge['t']) < 2:
            return {'rtf': 0.0, 'scan_hz': 0.0, 'odom_hz': 0.0, 'fenetre_s': 0.0,
                    'motif': '/clock muet'}
        fenetre = horloge['t'][-1] - horloge['t'][0]
        if fenetre <= 0:
            return {'rtf': 0.0, 'scan_hz': 0.0, 'odom_hz': 0.0, 'fenetre_s': 0.0,
                    'motif': 'fenetre nulle'}
        return {'rtf': round((horloge['sim'][-1] - horloge['sim'][0]) / fenetre, 3),
                'scan_hz': round(compte['scan'] / fenetre, 2),
                'odom_hz': round(compte['odom'] / fenetre, 2),
                'fenetre_s': round(fenetre, 1)}

    def service(nom):
        """Appelle un Trigger et rend le motif exact : absent, muet, ou refuse + son message."""
        c = n.create_client(Trigger, nom)
        if not c.wait_for_service(timeout_sec=5):
            raise RuntimeError(f'{nom} muet : service absent du graphe')
        f = c.call_async(Trigger.Request())
        if not attendre(f.done, 10):
            n.destroy_client(c)
            raise RuntimeError(f'{nom} muet : aucune reponse en 10 s')
        rep = f.result()
        n.destroy_client(c)
        if rep is None:
            raise RuntimeError(f'{nom} muet : reponse illisible')
        if not rep.success:
            raise RuntimeError(f'{nom} refuse : {rep.message or "(message vide)"}')
        return rep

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
            flux = mesurer_flux(10.0)
            if args.mesure_flux:
                Path(args.mesure_flux).write_text(json.dumps(flux) + '\n', encoding='utf-8')
            if (flux.get('motif') or flux['rtf'] < 0.85
                    or flux['scan_hz'] < 8.0 or flux['odom_hz'] < 8.0):
                raise RuntimeError('simulation trop lente pour le PBIT (exige RTF >= 0.85 et '
                                   '/scan, /odom >= 8 Hz) : ' + json.dumps(flux))
            service('/safety/complete_pbit')
            service('/safety/arm_autonomous')
            if not attendre(lambda: etat.get('state') == 'ARMED_AUTONOMOUS' and
                            not etat.get('estop_latched', True), 5):
                raise RuntimeError('armement SIM non constaté')
        print(json.dumps({'mode': mode['mode'], 'pose_mesuree_deg': mesure,
                          'cible_deg': cible, 'base_armee': args.armer_base,
                          'flux': flux, 'ok': True}))
        return 0
    except Exception as exc:
        motif = str(exc)
        print(json.dumps({'ok': False, 'motif': motif}))
        # 3 : refus du PBIT, defaut verrouille -> le harnais doit relancer la simulation.
        return 3 if 'complete_pbit' in motif else 2
    finally:
        n.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
