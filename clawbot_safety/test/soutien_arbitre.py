"""Outils de test de l'arbitre multiplexeur (P04).

Contexte rclpy privé (le contexte global est partagé par tout le processus
pytest), horloge simulée, capteurs sains injectés directement.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import rclpy
from geometry_msgs.msg import Twist
from rclpy.parameter import Parameter
from sensor_msgs.msg import Imu, LaserScan
from std_msgs.msg import Bool, Float32, Int32MultiArray


def contexte():
    ctx = rclpy.Context()
    rclpy.init(context=ctx)
    return ctx


def fermer(node, ctx):
    node.destroy_node()
    rclpy.shutdown(context=ctx)


def scan_sain():
    msg = LaserScan()
    msg.angle_min = -0.5
    msg.angle_increment = 0.01
    msg.range_min = 0.05
    msg.range_max = 10.0
    msg.ranges = [5.0] * 100
    return msg


def imu_saine():
    msg = Imu()
    msg.orientation.w = 1.0
    return msg


def capteurs_sains(arb, t):
    """Alimente scan, imu, tension et bras au repos : conditions d'un tick nominal.

    Depuis la refonte P04, l'autorité refuse toute consigne si le bras n'est pas
    déclaré au repos (INV-07 : les six servos mesurés, 1..5 dans l'enveloppe). Un
    test qui n'injecte que scan/imu/tension ne mesure donc pas la logique de
    multiplexage mais l'inhibition — c'est ce qui se produisait avant cet ajout.
    """
    arb._now = lambda: float(t)
    arb._horloge = lambda: float(t)          # horloge du nœud (voir _now_mono)
    arb.on_scan(scan_sain())
    arb.on_imu(imu_saine())
    for _ in range(20):
        arb.on_volt(Float32(data=11.9))
    bras_au_repos(arb)


def bras_au_repos(arb):
    """Injecte la mesure des six servos à la pose de repos (degrés bruts)."""
    from clawbot_safety.arm_proprioception import REST_POSE_DEG

    msg = Int32MultiArray()
    msg.data = [int(round(v)) for v in REST_POSE_DEG] + [int(round(REST_POSE_DEG[-1]))]
    arb.on_arm(msg)


def twist(vx):
    msg = Twist()
    msg.linear.x = vx
    return msg


JETON_BANC = "jeton-banc-safety-0001"


def configurer_jeton(arb):
    """Donne au nœud un jeton connu des deux extrémités, sans désactiver l'auth.

    `SafetyAuthority` refuse désormais toute transition quand le jeton est `None` :
    un banc qui n'en fournissait pas mesurait en réalité le refus d'armement, pas la
    logique qu'il annonçait. Le nœud lit le jeton à la construction, d'où la
    reconstruction de l'autorité avec la même configuration de seuils.
    """
    from clawbot_safety.safety_core import SafetyAuthority

    fichier = Path(tempfile.mkdtemp(prefix="jeton-s1-")) / "operator_token"
    fichier.write_text(JETON_BANC, encoding="utf-8")
    arb.set_parameters([Parameter("operator_token_file", value=str(fichier))])
    arb.authority = SafetyAuthority(
        cmd_timeout_s=float(arb.get_parameter("cmd_timeout_s").value),
        stale_s=float(arb.get_parameter("stale_s").value),
        operator_token=JETON_BANC,
        allow_holonomic_unqualified=False)
    return JETON_BANC


def armer(arb, mode="autonomous"):
    """Amène l'autorité de BOOT_INHIBITED à ARMED_*, comme le ferait l'opérateur.

    Depuis la refonte P04, l'arbitre démarre inhibé et n'émet aucune consigne avant
    un auto-test réussi puis un armement authentifié. Les tests doivent donc armer
    explicitement : sans cela ils vérifieraient seulement que l'inhibition marche.
    """
    if arb.authority._operator_token is None:
        configurer_jeton(arb)
    reponse = arb.authority.complete_pbit(True)
    if not reponse.accepted:                # pragma: no cover - dépend de l'état
        return reponse
    armement = arb.authority.arm_operator("operator", mode, arb.authority._operator_token)
    # L'homme-mort est une entrée distincte depuis P04 : sans lui, l'autorité
    # maintient la consigne à zéro même armée. Un banc de test l'arme explicitement.
    tenir_homme_mort(arb, True)
    return armement


def tenir_homme_mort(arb, tenu=True):
    """Positionne l'homme-mort et horodate la transition."""
    arb._on_deadman(Bool(data=bool(tenu)))


def parametre_lecture_seule(node, nom):
    """Vrai si le paramètre est déclaré read_only (set refusé)."""
    essai = node.set_parameters([Parameter(nom, value=node.get_parameter(nom).value)])
    return not essai[0].successful and "read-only" in essai[0].reason.lower()
