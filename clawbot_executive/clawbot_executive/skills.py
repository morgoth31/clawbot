"""Skills du registre (REQ-EXEC-001 à 007).

Un skill reçoit ses états par le contexte du serveur : il ne crée aucun abonnement
et ne publie que sur `/cmd_vel/skill`, par l'intermédiaire de l'éditeur fourni.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field

from clawbot_common import preconditions as regles_preconditions

from . import bras
from .deplacement import Deplacement, code_safety
from .registre import Definition

SUCCEEDED = 0
FAILED = 1
CANCELED = 2
REJECTED = 3


@dataclass
class Resultat:
    outcome: int
    error_code: str = ""
    message: str = ""
    result_json: str = ""
    detail: dict = field(default_factory=dict)


class Skill:
    """Base commune : préconditions puis exécution."""

    def __init__(self, definition: Definition, regles=None):
        self.definition = definition
        self.nom = definition.nom
        # Enveloppe de repos : chargée par le serveur, injectée ici pour que les tests
        # n'aient pas à dépendre du fichier de configuration installé.
        self.regles = regles

    # ── préconditions ────────────────────────────────────────────────────────
    def capacites_requises(self, params=None) -> list[str]:
        """Capacités exigées, éventuellement dépendantes d'un paramètre.

        `requires_by_param: {camera: {wrist: [...], astra: [...]}}` : la valeur du
        paramètre choisit la liste (REQ-PERC-005). Sans paramètre, on retombe sur
        `requires`, ce qui garde le comportement d'avant P11.
        """
        par_param = getattr(self.definition, "requires_by_param", None) or {}
        for nom, valeurs in par_param.items():
            if params is not None and nom in params and params[nom] in valeurs:
                return list(valeurs[params[nom]])
        return list(self.definition.requires)

    def capacite_manquante(self, etats, params=None) -> str | None:
        for capacite in self.capacites_requises(params):
            if not etats.capacite_active(capacite):
                return capacite
        return None

    def detail_precondition(self, etats, params=None) -> str:
        return self.refus_precondition(etats, params)[1]

    def refus_precondition(self, etats, params=None) -> tuple[str | None, str]:
        """(code, raison) du refus, ou (None, "") si le skill peut démarrer.

        Deux familles : la capacité exigée (P08) et, pour un skill qui déplace la base,
        l'enveloppe de repos du bras (REQ-ARM-004). Le silence n'est pas un feu vert :
        des angles jamais reçus ou périmés valent refus.
        """
        manquante = self.capacite_manquante(etats, params)
        if manquante:
            return "CAPABILITY_INACTIVE", f"capacité {manquante} inactive"

        regles = self._regles()
        if regles.exige_bras_replie(self.nom):
            ok, raison = regles_preconditions.verifier_bras(
                etats.servo_angles, etats.age_servo(), regles)
            if not ok:
                return "ARM_NOT_AT_REST", raison
        return None, ""

    def check_preconditions(self, etats, params=None) -> str | None:
        """Code d'erreur si le skill ne peut pas démarrer, sinon None."""
        return self.refus_precondition(etats, params)[0]

    def _regles(self):
        if self.regles is None:
            self.regles = regles_preconditions.charger()
        return self.regles

    # ── exécution ────────────────────────────────────────────────────────────
    def execute(self, ctx) -> Resultat:            # pragma: no cover - interface
        raise NotImplementedError


class Stop(Skill):
    """Consigne nulle immédiate, puis succès."""

    def execute(self, ctx) -> Resultat:
        ctx.publier(0.0, 0.0, 0.0)
        ctx.attendre(0.05)
        return Resultat(SUCCEEDED, message="consigne nulle publiée")


class Wait(Skill):
    """Attente bornée, annulable."""

    def execute(self, ctx) -> Resultat:
        secondes = float(ctx.params["seconds"])
        fin = ctx.maintenant() + secondes
        while ctx.maintenant() < fin:
            if ctx.annule():
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(CANCELED, message="attente annulée")
            # DEC-LAB-14 : l'échéance du goal borne aussi une attente. Sans ce test,
            # un goal expiré continuait jusqu'à son terme puis se déclarait réussi.
            if ctx.expire():
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, "TIMEOUT",
                                f"échéance atteinte pendant l'attente ({secondes:.1f} s demandées)")
            ctx.feedback("waiting", (secondes - (fin - ctx.maintenant())) / secondes
                         if secondes else 1.0)
            ctx.attendre(min(ctx.periode, max(0.0, fin - ctx.maintenant())))
        return Resultat(SUCCEEDED, message=f"{secondes:.1f} s écoulées")


class MoveRelative(Skill):
    """Translation relative en ligne droite, boucle à 20 Hz sur /odom."""

    def execute(self, ctx) -> Resultat:
        dx = float(ctx.params.get("dx_m", 0.0))
        dy = float(ctx.params.get("dy_m", 0.0))
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            ctx.publier(0.0, 0.0, 0.0)
            return Resultat(SUCCEEDED, message="déplacement nul",
                            result_json='{"avance_m": 0.0, "no_op": true}')
        max_speed = float(ctx.params.get("max_speed_mps")
                          or self.definition.bornes.get("max_speed_mps", 0.2))
        max_speed = min(max_speed, self.definition.bornes.get("max_speed_mps", 0.2))
        # DEC-LAB-10 : sans odométrie reçue, il n'existe aucun moyen de constater
        # l'effet d'une commande. On refuse au lieu de publier à l'aveugle.
        depart = ctx.etats.snapshot_odom(ctx.maintenant())
        if depart is None:
            ctx.publier(0.0, 0.0, 0.0)
            return Resultat(FAILED, "ODOM_UNAVAILABLE", "odométrie absente ou invalide")
        boucle = Deplacement(cible_m=math.hypot(dx, dy), max_speed=max_speed)
        if boucle.cible <= boucle.tolerance:
            ctx.publier(0.0, 0.0, 0.0)
            return Resultat(FAILED, "EFFECT_NOT_VERIFIED", "cible non nulle sous la résolution du skill")
        # cap : on avance dans la direction demandée, sans réorientation
        cap = math.atan2(dy, dx) if (dx or dy) else 0.0
        # Initialisée avant la boucle : la branche d'expiration la cite dans son detail, et
        # si le délai expirait au premier tour le skill levait NameError au lieu de rendre
        # un TIMEOUT propre (F821 relevé par le lint, 2026-11-23).
        avance = 0.0
        dernier_stamp = depart[3]
        while True:
            if ctx.annule():
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(CANCELED, message="déplacement annulé")
            if ctx.expire():
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, "TIMEOUT",
                                f"cible non atteinte en {ctx.timeout_s:.1f} s",
                                detail={"avance_m": avance})
            code = code_safety(ctx.etats.safety_state, ctx.etats.estop_latched,
                               ctx.etats.protective_stop, ctx.etats.safety_reason)
            if code:
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, code, "arrêt de sûreté", detail={"avance_m": avance})
            mesure = ctx.etats.snapshot_odom(ctx.maintenant())
            if mesure is None or mesure[3] < dernier_stamp:
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, "ODOM_UNAVAILABLE", "odométrie perdue ou incohérente")
            dernier_stamp = mesure[3]
            # Objectif exprimé dans base_link au départ, mesure dans odom.
            axe = depart[2] + cap
            delta_x, delta_y = mesure[0] - depart[0], mesure[1] - depart[1]
            avance = delta_x * math.cos(axe) + delta_y * math.sin(axe)
            lateral = -delta_x * math.sin(axe) + delta_y * math.cos(axe)
            # Critère conservateur candidat : même tolérance que la boucle (2 cm).
            # Une trajectoire latérale ou inverse n'est pas une réussite.
            lacet = math.atan2(math.sin(mesure[2] - depart[2]), math.cos(mesure[2] - depart[2]))
            if (avance < -boucle.tolerance or abs(lateral) > boucle.tolerance or abs(lacet) > 0.02):
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, "EFFECT_NOT_VERIFIED", "trajectoire hors objectif",
                                detail={"avance_m": avance, "ecart_lateral_m": lateral})
            pas = boucle.pas(max(0.0, avance), None, ctx.maintenant())
            if pas.termine:
                ctx.publier(0.0, 0.0, 0.0)
                if pas.code:
                    message = ("blocage : aucune progression mesurée"
                               if pas.code == "NO_PROGRESS"
                               else f"arrêt de sûreté : {pas.code}")
                    return Resultat(FAILED, pas.code, message,
                                    detail={"avance_m": avance})
                # DEC-LAB-10 : la réussite est prononcée sur une mesure, pas sur une
                # consigne. Il faut avoir réellement parcouru la cible à la tolérance
                # près, avec une odométrie fraîche.
                # Même échelle que la boucle : si l'immobilisation dans la résolution de la
                # base a été acceptée, l'écart correspondant doit l'être aussi, sinon on
                # refuse le résultat qu'on vient d'accepter. Le chiffre rendu reste la
                # mesure (avance_m), pas la cible.
                if abs(avance - boucle.cible) > max(boucle.tolerance, boucle.resolution_m) + 1e-9:
                    return Resultat(FAILED, "EFFECT_NOT_VERIFIED",
                                    f"cible {boucle.cible:.3f} m, parcouru {avance:.3f} m",
                                    detail={"avance_m": avance})
                return Resultat(SUCCEEDED, message=f"arrivé à {avance:.3f} m",
                                result_json=json.dumps({"avance_m": round(avance, 3),
                                                        "ecart_lateral_m": round(lateral, 3),
                                                        "ecart_lacet_rad": round(lacet, 3)}))
            ctx.feedback("moving", pas.progress)
            ctx.publier(pas.vitesse_mps * math.cos(cap), pas.vitesse_mps * math.sin(cap), 0.0)
            ctx.attendre(boucle.periode_s)


class Rotate(Skill):
    """Rotation relative, boucle à 20 Hz sur le lacet de /odom."""

    def execute(self, ctx) -> Resultat:
        angle = float(ctx.params.get("angle_rad", 0.0))
        if abs(angle) < 1e-6:
            ctx.publier(0.0, 0.0, 0.0)
            return Resultat(SUCCEEDED, message="rotation nulle",
                            result_json='{"angle_rad": 0.0, "no_op": true}')
        max_speed = float(ctx.params.get("max_speed_rps")
                          or self.definition.bornes.get("max_speed_rps", 0.8))
        max_speed = min(max_speed, self.definition.bornes.get("max_speed_rps", 0.8))
        depart = ctx.etats.snapshot_odom(ctx.maintenant())
        if depart is None:
            ctx.publier(0.0, 0.0, 0.0)
            return Resultat(FAILED, "ODOM_UNAVAILABLE", "odométrie absente ou invalide")
        dernier_stamp = depart[3]
        dernier_yaw = depart[2]
        parcouru = 0.0
        boucle = Deplacement(cible_m=angle, max_speed=max_speed)
        if boucle.cible <= boucle.tolerance:
            ctx.publier(0.0, 0.0, 0.0)
            return Resultat(FAILED, "EFFECT_NOT_VERIFIED", "cible non nulle sous la résolution du skill")
        while True:
            if ctx.annule():
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(CANCELED, message="rotation annulée")
            if ctx.expire():
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, "TIMEOUT",
                                f"angle non atteint en {ctx.timeout_s:.1f} s")
            code = code_safety(ctx.etats.safety_state, ctx.etats.estop_latched,
                               ctx.etats.protective_stop, ctx.etats.safety_reason)
            if code:
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, code, "arrêt de sûreté", detail={"angle_rad": parcouru})
            mesure = ctx.etats.snapshot_odom(ctx.maintenant())
            if mesure is None or mesure[3] < dernier_stamp:
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, "ODOM_UNAVAILABLE", "odométrie perdue ou incohérente")
            if math.hypot(mesure[0] - depart[0], mesure[1] - depart[1]) > 0.02:
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, "EFFECT_NOT_VERIFIED", "rotation hors place")
            if mesure[3] > dernier_stamp:
                delta = math.atan2(math.sin(mesure[2] - dernier_yaw),
                                   math.cos(mesure[2] - dernier_yaw))
                if abs(delta) >= math.pi - 1e-9:
                    ctx.publier(0.0, 0.0, 0.0)
                    return Resultat(FAILED, "EFFECT_NOT_VERIFIED", "rotation ambiguë")
                parcouru += delta
                dernier_stamp, dernier_yaw = mesure[3], mesure[2]
            avance_signee = parcouru * boucle.signe
            if avance_signee < -boucle.tolerance:
                ctx.publier(0.0, 0.0, 0.0)
                return Resultat(FAILED, "EFFECT_NOT_VERIFIED", "rotation inverse de l'objectif")
            pas = boucle.pas(max(0.0, avance_signee), None, ctx.maintenant())
            if pas.termine:
                ctx.publier(0.0, 0.0, 0.0)
                if pas.code:
                    message = ("blocage : aucune rotation mesurée"
                               if pas.code == "NO_PROGRESS"
                               else f"arrêt de sûreté : {pas.code}")
                    return Resultat(FAILED, pas.code, message,
                                    detail={"angle_rad": parcouru})
                if abs(parcouru - angle) > max(boucle.tolerance, boucle.resolution_m) + 1e-9:
                    return Resultat(FAILED, "EFFECT_NOT_VERIFIED",
                                    f"cible {boucle.cible:.3f} rad, "
                                    f"parcouru {parcouru:.3f} rad",
                                    detail={"angle_rad": parcouru})
                return Resultat(SUCCEEDED, message=f"rotation de {parcouru:.3f} rad",
                                result_json=json.dumps({"angle_rad": round(parcouru, 3)}))
            ctx.feedback("rotating", pas.progress)
            ctx.publier(0.0, 0.0, pas.vitesse_mps)
            ctx.attendre(boucle.periode_s)


class CaptureImage(Skill):
    """Prend la prochaine image de la caméra demandée et l'écrit en JPEG.

    La capacité exigée dépend de la caméra (`requires_by_param`), pour que l'Astra
    ne soit jamais refusée parce que la caméra du poignet est indisponible.
    """
    """Prend la prochaine image de la caméra demandée et l'écrit en JPEG."""

    def execute(self, ctx) -> Resultat:
        camera = ctx.params["camera"]
        image = ctx.prochaine_image(camera, timeout_s=self.definition.timeout_s)
        if image is None:
            return Resultat(FAILED, "TIMEOUT", f"aucune image sur la caméra {camera}")
        chemin = ctx.ecrire_snapshot(image, camera)
        return Resultat(SUCCEEDED, message=f"image écrite : {chemin}",
                        result_json=json.dumps({"path": chemin, "camera": camera}))


class DetectObjects(Skill):
    """Attend la prochaine détection publiée et filtre par classes (REQ-PERC-010).

    Le skill n'active pas la capacité : si `detection` est inactive, la précondition
    répond CAPABILITY_INACTIVE et c'est à l'appelant de l'activer puis de relancer.
    """

    def execute(self, ctx) -> Resultat:
        classes = list(ctx.params.get("classes") or [])
        attente = float(ctx.params.get("timeout_s", self.definition.timeout_s))
        detections = ctx.prochaines_detections(attente)
        if detections is None:
            return Resultat(FAILED, "TIMEOUT",
                            f"aucune détection sur /perception/detections en {attente} s")
        if classes:
            detections = [d for d in detections if d.get("class") in classes]
        return Resultat(SUCCEEDED, message=f"{len(detections)} détection(s)",
                        result_json=json.dumps({"detections": detections}))


class NavigateTo(Skill):
    """Va à une pose du plan par Nav2, puis vérifie la pose mesurée contre le but demandé."""

    def execute(self, ctx) -> Resultat:
        but = tuple(float(ctx.params.get(cle, 0.0)) for cle in ("x", "y", "yaw"))
        if not all(math.isfinite(v) for v in but):
            return Resultat(FAILED, "INVALID_PARAMS", "x, y et yaw doivent être des nombres finis")
        bornes = self.definition.bornes
        issue, mesures = ctx.naviguer(
            but, tolerance_m=float(bornes.get("ecart_max_m", 0.15)),
            tolerance_rad=float(bornes.get("ecart_max_rad", 0.35)),
            arret_max_s=float(bornes.get("arret_max_s", 10.0)))
        if issue.error_code == "ANNULE":
            return Resultat(CANCELED, message=issue.message)
        return Resultat(SUCCEEDED if issue.ok else FAILED, issue.error_code, issue.message,
                        result_json=json.dumps(mesures), detail=mesures)


class SaveMap(Skill):
    """Déclaré, mais refusé tant que la capacité `mapping` n'est pas servie."""

    def execute(self, ctx) -> Resultat:
        return Resultat(FAILED, "CAPABILITY_INACTIVE",
                        "mapping non pilotable par le service (P07 : unité systemd)")


class SkillBras(Skill):
    """Base des skills du bras : pose validée, puis vérification sur la mesure.

    MoveIt planifie et exécute la pose ; le contrôleur ne reçoit aucun retour de
    position, ses `/arm/joint_states` sont des consignes. Seul `/arm/servo_angles`,
    relu par le pilote, prouve le mouvement — c'est pourquoi ces skills ne rendent
    `SUCCEEDED` qu'après cette vérification (REQ-ARM-006).
    """

    def _borne(self, nom: str, defaut: float) -> float:
        return float(self.definition.bornes.get(nom, defaut))

    def _surveillance(self, ctx):
        def surveiller():
            return bras.surveillance_servo(ctx, ctx.maintenant())

        return surveiller

    def _attendre_mesure(self, ctx, pose: bras.Pose, timeout_s: float,
                         servos=None) -> Resultat:
        echeance = ctx.maintenant() + timeout_s
        dernier = "aucune mesure reçue"
        while ctx.maintenant() < echeance:
            code = bras.surveillance_servo(ctx, ctx.maintenant())
            if code:
                return Resultat(FAILED, code, "servo muet pendant la vérification")
            ok, raison = pose.mesure_conforme(ctx.servo_angles, ctx.age_servo(),
                                              servos=servos)
            if ok:
                return Resultat(SUCCEEDED, message=f"bras dans l'enveloppe : {ctx.servo_angles}",
                                result_json=json.dumps({"pose": pose.nom,
                                                        "servo_deg": list(ctx.servo_angles)}))
            dernier = raison
            if ctx.annule():
                return Resultat(CANCELED, message="vérification annulée")
            ctx.attendre(0.1)
        return Resultat(FAILED, "ARM_NOT_AT_REST", dernier)

    def _jouer_pose(self, ctx, pose: bras.Pose) -> Resultat:
        """MoveIt planifie et exécute les cinq axes, puis la pince par le contrôleur."""
        issue = ctx.executer_pose(pose, self.definition.timeout_s, self._surveillance(ctx))
        if not issue.ok:
            return Resultat(FAILED, issue.error_code, issue.message)
        issue = ctx.executer_pince(pose.position_pince_rad(), self._borne("duree_s", 1.5),
                                   self.definition.timeout_s, self._surveillance(ctx))
        if not issue.ok:
            return Resultat(FAILED, issue.error_code, issue.message)
        return self._attendre_mesure(ctx, pose, self._borne("verification_timeout_s", 5.0))


class ArmRest(SkillBras):
    """Ramène le bras dans l'enveloppe de repos validée (C10)."""

    def execute(self, ctx) -> Resultat:
        pose = ctx.poses.poses.get("repos")
        if pose is None:
            return Resultat(FAILED, "ARM_NOT_AT_REST",
                            "aucune pose `repos` validée dans config/arm_poses.yaml")
        return self._jouer_pose(ctx, pose)


class ArmNamedPose(SkillBras):
    """Exécute une pose nommée de la liste validée, jamais un angle libre."""

    def execute(self, ctx) -> Resultat:
        nom = ctx.params["pose"]
        pose = ctx.poses.poses.get(nom)
        if pose is None:
            connues = ", ".join(sorted(ctx.poses.poses)) or "aucune"
            return Resultat(REJECTED, "INVALID_PARAMS",
                            f"pose {nom!r} hors de la liste validée ({connues}) ; "
                            "aucun angle libre n'est accepté")
        return self._jouer_pose(ctx, pose)


class Gripper(SkillBras):
    """Ouvre ou ferme la pince (butées du SRDF, servo 6)."""

    def execute(self, ctx) -> Resultat:
        action = ctx.params["action"]
        try:
            cible = ctx.poses.pince.cible_rad(action)
            servo = ctx.poses.pince.ouvert_deg if action == "open" else ctx.poses.pince.ferme_deg
        except bras.PosesInvalides as exc:
            return Resultat(REJECTED, "INVALID_PARAMS", str(exc))

        issue = ctx.executer_pince(cible, self._borne("duree_s", 1.5),
                                   self.definition.timeout_s, self._surveillance(ctx))
        if not issue.ok:
            return Resultat(FAILED, issue.error_code, issue.message)

        pose = bras.Pose(nom=f"pince_{action}", servo_deg=tuple([0.0] * 5 + [servo]),
                         tolerance_deg=(5.0,) * 6)
        resultat = self._attendre_mesure(ctx, pose, self._borne("verification_timeout_s", 3.0),
                                         servos=[5])
        if resultat.outcome == SUCCEEDED:
            resultat.message = f"pince {action} : servo 6 à {int(servo)}°"
        return resultat


class LocateObject(Skill):
    """Localise un objet en 3D dans `odom` par description YOLOE-26 (Étape 5)."""

    def execute(self, ctx) -> Resultat:
        phrase = str(ctx.params["phrase"])
        label = str(ctx.params.get("label", "cible"))
        nb_mesures = int(ctx.params.get("nb_mesures", 5))
        timeout_s = float(ctx.params.get("timeout_s", 15.0))
        res = ctx.localiser_objet(phrase, label, nb_mesures, timeout_s)
        if not res.ok:
            outcome = CANCELED if res.code == "CANCELED" else FAILED
            return Resultat(outcome, res.code, res.message)
        payload = {
            "label": label,
            "phrase": phrase,
            "frame": "odom",
            "point": [round(v, 4) for v in res.point_odom],
            "mesures": res.mesures,
            "dispersion_m": res.dispersion_m,
            "depuis": res.depuis,
        }
        return Resultat(SUCCEEDED, message=res.message,
                        result_json=json.dumps(payload, ensure_ascii=False), detail=payload)


class Pick(Skill):
    """Saisit un objet via saisie.planifier() et la chaîne gardée du bras (Étape 5)."""

    def execute(self, ctx) -> Resultat:
        point = tuple(float(v) for v in ctx.params["point"])
        repere = str(ctx.params.get("repere", "base_link"))
        largeur = float(ctx.params.get("largeur", 0.04))
        sol_z = float(ctx.params.get("sol_z", 0.12))
        age_pos = float(ctx.params.get("age_position_s", 0.0))
        age_max = float(ctx.params.get("age_max_s", 2.0))
        res = ctx.saisir_objet(point, repere, largeur, sol_z, age_pos, age_max)
        detail = {
            "verdict_prise": res.verdict_prise,
            "angle_servo6_deg": res.angle_servo6_deg,
            "etapes": list(res.etapes),
        }
        if res.canceled:
            return Resultat(CANCELED, res.code, res.message,
                            result_json=json.dumps(detail, ensure_ascii=False), detail=detail)
        return Resultat(SUCCEEDED if res.ok else FAILED, res.code, res.message,
                        result_json=json.dumps(detail, ensure_ascii=False), detail=detail)


CLASSES = {
    "stop": Stop,
    "wait": Wait,
    "move_relative": MoveRelative,
    "rotate": Rotate,
    "capture_image": CaptureImage,
    "detect_objects": DetectObjects,
    "navigate_to": NavigateTo,
    "save_map": SaveMap,
    "arm_rest": ArmRest,
    "arm_named_pose": ArmNamedPose,
    "gripper": Gripper,
    "locate_object": LocateObject,
    "pick": Pick,
}


def construire(definition: Definition, regles=None) -> Skill:
    classe = CLASSES.get(definition.nom)
    if classe is None:
        raise KeyError(f"skill sans implémentation : {definition.nom}")
    return classe(definition, regles=regles)


def _ecart_angle(angle: float) -> float:
    """Ramène un écart de lacet dans ]-π, π]."""
    while angle > math.pi:
        angle -= 2.0 * math.pi
    while angle < -math.pi:
        angle += 2.0 * math.pi
    return angle
