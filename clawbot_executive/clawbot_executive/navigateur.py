"""Client Nav2 du skill `navigate_to` (P3-04) : un goal, un suivi, une mesure à l'arrivée.

Trois règles, toutes venues d'erreurs déjà rencontrées ailleurs dans ce dépôt :

  - **« Nav2 a réussi » n'est pas « le robot est arrivé ».** La pose est relue par TF après
    le résultat, et comparée au but *demandé*. Une TF plus vieille que le résultat est
    refusée : elle dirait où le robot était.
  - **Annuler n'est fini que quand Nav2 le confirme.** Un goal accepté en retard, après
    l'abandon de l'appelant, est annulé lui aussi : sinon la base partirait toute seule.
  - **Un arrêt pour obstacle est transitoire.** Nav2 sait contourner ; on lui laisse
    `arret_max_s`. Un arrêt d'urgence ou un désarmement, lui, annule aussitôt.

Aucune vitesse n'est publiée ici : Nav2 sort sur `/cmd_vel/nav`, jugé par S1.
"""
from __future__ import annotations

import math
import time

from .bras import Issue
from .deplacement import code_safety

ACTION = "/navigate_to_pose"
ATTENTE_SERVEUR_S = 3.0
ATTENTE_ACCEPTATION_S = 5.0
ATTENTE_ANNULATION_S = 8.0
ATTENTE_POSE_S = 3.0
PERIODE_S = 0.05

# action_msgs/GoalStatus
REUSSI, ANNULE = 4, 5


def ecart(but: tuple, pose: tuple) -> tuple[float, float]:
    """(distance en mètres, |écart de cap| en radians) entre un but et une pose mesurée."""
    delta = but[2] - pose[2]
    return (math.hypot(but[0] - pose[0], but[1] - pose[1]),
            abs(math.atan2(math.sin(delta), math.cos(delta))))


class Navigateur:
    """Confie une pose du plan à Nav2. `client` et `lire_pose` sont injectables en test."""

    def __init__(self, node, client=None, lire_pose=None, fabriquer=None) -> None:
        self.node = node
        self.fabriquer = fabriquer or self._goal
        if client is None:
            from nav2_msgs.action import NavigateToPose
            from rclpy.action import ActionClient

            client = ActionClient(node, NavigateToPose, ACTION)
        self.client = client
        if lire_pose is None:
            from tf2_ros import Buffer, TransformListener

            self._tampon = Buffer()
            self._ecoute = TransformListener(self._tampon, node)
            lire_pose = self._pose_tf
        self.lire_pose = lire_pose

    # ── ROS ──────────────────────────────────────────────────────────────────
    @staticmethod
    def _goal(x: float, y: float, yaw: float):
        from nav2_msgs.action import NavigateToPose

        but = NavigateToPose.Goal()
        but.pose.header.frame_id = "map"       # date nulle : cible fixe, TF la plus récente
        but.pose.pose.position.x, but.pose.pose.position.y = x, y
        but.pose.pose.orientation.z = math.sin(yaw / 2.0)
        but.pose.pose.orientation.w = math.cos(yaw / 2.0)
        return but

    def _pose_tf(self):
        """(x, y, lacet, date) de la base dans `map`, ou None."""
        from rclpy.time import Time
        from tf2_ros import TransformException

        try:
            tf = self._tampon.lookup_transform("map", "base_link", Time())
        except TransformException:
            return None
        q, t, date = tf.transform.rotation, tf.transform.translation, tf.header.stamp
        lacet = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        return t.x, t.y, lacet, date.sec + date.nanosec * 1e-9

    # ── navigation ───────────────────────────────────────────────────────────
    def aller(self, ctx, but: tuple, tolerance_m: float, tolerance_rad: float,
              arret_max_s: float) -> tuple[Issue, dict]:
        """Va à `but` (x, y, lacet) ; rend (issue, mesures). `ANNULE` = demande honorée."""
        if not self.client.wait_for_server(timeout_sec=ATTENTE_SERVEUR_S):
            return Issue(False, "CAPABILITY_INACTIVE", f"serveur {ACTION} injoignable"), {}
        depart = self.lire_pose()
        if depart is None:
            return Issue(False, "SENSOR_STALE", "pose map -> base_link indisponible"), {}

        suivi = {"restant_m": None}
        envoi = self.client.send_goal_async(
            self.fabriquer(*but), feedback_callback=lambda m: suivi.update(
                restant_m=float(m.feedback.distance_remaining)))
        fin = time.monotonic() + ATTENTE_ACCEPTATION_S
        while not envoi.done() and time.monotonic() < fin and not ctx.annule():
            ctx.attendre(PERIODE_S)
        if not envoi.done():
            envoi.add_done_callback(self._annuler_tardif)
            if ctx.annule():
                return Issue(False, "ANNULE", "annulé avant acceptation par Nav2"), {}
            return Issue(False, "TIMEOUT", "Nav2 n'a pas répondu au goal"), {}
        prise = envoi.result()
        if prise is None or not prise.accepted:
            return Issue(False, "GOAL_UNREACHABLE", "Nav2 a refusé le goal"), {}

        fini = prise.get_result_async()
        distance = max(ecart(but, depart)[0], 1e-3)
        arret_depuis, motif_arret = None, ""
        while not fini.done():
            etats, instant = ctx.etats, time.monotonic()
            dur = code_safety(etats.safety_state, etats.estop_latched)
            doux = code_safety(etats.safety_state, etats.estop_latched,
                               etats.protective_stop, etats.safety_reason)
            if doux is None:
                arret_depuis = None
            else:
                arret_depuis = arret_depuis if arret_depuis is not None else instant
                motif_arret = doux
            if ctx.annule():
                return self._arreter(ctx, prise, fini, "ANNULE", "navigation annulée")
            if dur:
                return self._arreter(ctx, prise, fini, dur, "arrêt de sûreté")
            if arret_depuis is not None and instant - arret_depuis > arret_max_s:
                return self._arreter(ctx, prise, fini, doux,
                                     f"base retenue plus de {arret_max_s:.0f} s")
            if ctx.expire():
                return self._arreter(ctx, prise, fini, "TIMEOUT", "but non atteint à temps")
            if suivi["restant_m"] is not None:
                ctx.feedback("navigating", 1.0 - suivi["restant_m"] / distance)
            ctx.attendre(PERIODE_S)

        statut = fini.result().status
        pose = self._pose_apres(ctx, self.lire_pose())
        if pose is None:
            return Issue(False, "SENSOR_STALE", "aucune pose fraîche à l'arrivée"), {}
        metres, radians = ecart(but, pose)
        mesures = {"x": round(pose[0], 3), "y": round(pose[1], 3), "yaw": round(pose[2], 3),
                   "ecart_m": round(metres, 3), "ecart_rad": round(radians, 3)}
        if statut != REUSSI:
            detail = f", dernier arrêt de sûreté : {motif_arret}" if motif_arret else ""
            return Issue(False, "GOAL_UNREACHABLE",
                         f"Nav2 a abandonné à {metres:.2f} m du but (statut {statut}){detail}"
                         ), mesures
        if metres > tolerance_m or radians > tolerance_rad:
            return Issue(False, "EFFECT_NOT_VERIFIED",
                         f"Nav2 annonce l'arrivée, mesure à {metres:.2f} m et "
                         f"{math.degrees(radians):.0f}° du but demandé"), mesures
        return Issue(True, "", f"arrivé à {metres:.2f} m du but demandé"), mesures

    def _pose_apres(self, ctx, reference):
        """Première pose plus récente que `reference` : l'horloge TF fait foi, pas la nôtre."""
        fin = time.monotonic() + ATTENTE_POSE_S
        while time.monotonic() < fin:
            pose = self.lire_pose()
            if pose is not None and (reference is None or pose[3] > reference[3]):
                return pose
            ctx.attendre(PERIODE_S)
        return None

    @staticmethod
    def _annuler_tardif(envoi) -> None:
        prise = envoi.result()
        if prise is not None and prise.accepted:
            prise.cancel_goal_async()

    def _arreter(self, ctx, prise, fini, code: str, message: str) -> tuple[Issue, dict]:
        """Annule et attend le statut terminal ; dit franchement s'il n'est pas venu."""
        prise.cancel_goal_async()
        fin = time.monotonic() + ATTENTE_ANNULATION_S
        while not fini.done() and time.monotonic() < fin:
            ctx.attendre(PERIODE_S)
        if not fini.done():
            # Pas TIMEOUT : ce code est relancé tout seul, et un goal est encore en vie.
            return Issue(False, "CAPABILITY_CONFLICT",
                         f"{message} ({code}), mais Nav2 n'a pas confirmé l'annulation"), {}
        return Issue(False, code, message), {}
