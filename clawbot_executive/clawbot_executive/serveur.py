"""Serveur d'action des skills (P08).

`/clawbot/execute_skill` exécute un skill à la fois. Un `stop` préempte : c'est le
seul moyen d'interrompre une tâche longue sans passer par l'e-stop.

Multi-thread assumé ici : l'exécution d'un goal boucle pendant des secondes et doit
rester capable de recevoir une annulation (mutuellement exclusif pour les
abonnements d'état, réentrant pour l'action).
"""
from __future__ import annotations

import json
import hmac
import os
import threading
import time
import uuid
from pathlib import Path

import rclpy
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import Int32MultiArray, String

from clawbot_common import preconditions as regles_preconditions

from clawbot_interfaces.action import ExecuteSkill
from clawbot_interfaces.srv import ClearGoalLease

from . import bras
from .etats import Etats
try:                                    # MoveIt/control_msgs ne sont pas nécessaires
    from .executeur_bras import ExecuteurMoveIt   # aux skills de base (navigation) :
except ImportError:                     # un poste sans MoveIt doit pouvoir exécuter
    ExecuteurMoveIt = None              # le reste du registre. Le bras est alors
    #                                     refusé explicitement, pas silencieusement.
from .registre import Definition, charger, valider_parametres
from .goal_lease import GoalLease, Phase
from .skills import (CANCELED, FAILED, REJECTED, SUCCEEDED, Resultat, construire)

UNCERTAIN = Phase.UNCERTAIN

# Chemins par défaut sans référence à une machine : un /home/jetson en dur rend le
# paquet inutilisable hors du Jetson (et fait échouer les tests sur un simple
# problème d'emplacement). Ordre : variable d'environnement, partagé installé, dépôt.
def _partage(nom: str) -> str:
    """Chemin d'un fichier de configuration, sans dépendre d'une machine.

    Cherche : partagé installé (ament), puis config/ du dépôt. Le premier chemin
    existant gagne ; sinon on renvoie celui du partagé (le message d'erreur reste
    explicite côté appelant).
    """
    candidats = []
    try:
        from ament_index_python.packages import get_package_share_directory

        candidats.append(Path(get_package_share_directory("clawbot_executive")) / "config" / nom)
    except Exception:
        pass
    racine = Path(__file__).resolve().parents[2]
    candidats += [racine / "config" / nom, racine / "clawbot_executive" / "config" / nom]
    for candidat in candidats:
        if candidat.is_file():
            return str(candidat)
    return str(candidats[0])


REGISTRE_PAR_DEFAUT = _partage("skills.yaml")
SNAPSHOTS_PAR_DEFAUT = "/var/lib/clawbot/snapshots"
BAIL_PAR_DEFAUT = "/var/lib/clawbot/goal_lease.json"
# Noms qui ne peuvent pas être une identité : une simple chaîne « operator » ne doit
# jamais suffire à rendre un bail, pas plus qu'à réarmer S1.
DEMANDEURS_INTERDITS = frozenset({"", "hermes", "s2", "mcp", "voice", "teleop", "llm"})
POSES_PAR_DEFAUT = str(bras.chemin_par_defaut())
PRECONDITIONS_PAR_DEFAUT = os.environ.get("CLAWBOT_PRECONDITIONS") or _partage("preconditions.yaml")


def _liste_detections(message) -> list:
    """Detection2DArray → la forme des détections du registre."""
    return [
        {"class": (d.results[0].hypothesis.class_id if d.results else ""),
         "class_id": 0,
         "confidence": round(d.results[0].hypothesis.score, 3) if d.results else 0.0,
         # vision_msgs/Pose2D : `position` (Point2D) + `theta`, pas `x`/`y` directs
         "bbox": {"x1": int(d.bbox.center.position.x - d.bbox.size_x / 2),
                  "y1": int(d.bbox.center.position.y - d.bbox.size_y / 2),
                  "x2": int(d.bbox.center.position.x + d.bbox.size_x / 2),
                  "y2": int(d.bbox.center.position.y + d.bbox.size_y / 2)}}
        for d in message.detections]


class Contexte:
    """Ce qu'un skill peut faire : publier une consigne, lire l'état, attendre."""

    def __init__(self, serveur: "ServeurSkills", params: dict, goal_handle,
                 definition=None):
        self.serveur = serveur
        self.params = params
        self.goal_handle = goal_handle
        # délai effectif : celui du goal s'il est fourni, sinon celui du registre
        demande = float(getattr(goal_handle.request, "timeout_s", 0.0) or 0.0)
        self.timeout_s = demande or float(getattr(definition, "timeout_s", 30.0))
        self._echeance = None

    def prochaines_detections(self, attente_s: float):
        """Détections reçues après l'appel, ou None si rien en `attente_s` (REQ-PERC-010)."""
        debut = time.monotonic()
        seuil = self.serveur._detections_stamp          # noqa: SLF001 — état partagé du nœud
        while time.monotonic() - debut < attente_s:
            if self.serveur._detections_stamp > seuil:  # noqa: SLF001
                return list(self.serveur._detections)
            time.sleep(0.05)
        return None

    @property
    def etats(self) -> Etats:
        return self.serveur.etats

    # ── bras ─────────────────────────────────────────────────────────────────
    @property
    def poses(self):
        return self.serveur.poses

    @property
    def servo_angles(self):
        return self.serveur.etats.servo_angles

    def age_servo(self):
        return self.serveur.etats.age_servo()

    def duree_invalide(self, maintenant=None):
        return self.serveur.etats.duree_invalide(maintenant)

    def _bras(self):
        """Refus explicite si MoveIt/control_msgs sont absents du poste."""
        from .bras import Issue

        if self.serveur.executeur_bras is None:
            raise Issue(ok=False, error_code="arm_backend_absent",
                        message="MoveIt/control_msgs absents : commande du bras "
                                "indisponible sur ce poste")
        return self.serveur.executeur_bras

    def executer_pose(self, pose, timeout_s, surveillance=None):
        """Confie la pose validée à MoveIt (contraintes articulaires + exécution)."""
        from .bras import contraintes_articulaires

        return self._bras().executer_pose(
            contraintes_articulaires(pose), timeout_s, surveillance)

    def executer_pince(self, position_rad, duree_s, timeout_s, surveillance=None):
        return self._bras().executer_pince(
            position_rad, duree_s, timeout_s, surveillance)

    # ── navigation ───────────────────────────────────────────────────────────
    def naviguer(self, but, tolerance_m, tolerance_rad, arret_max_s):
        """Confie une pose du plan à Nav2 ; rend (issue, mesures)."""
        from .bras import Issue

        if self.serveur.navigateur is None:
            return Issue(False, "CAPABILITY_INACTIVE", "nav2_msgs absent de ce poste"), {}
        return self.serveur.navigateur.aller(self, but, tolerance_m, tolerance_rad, arret_max_s)

    # ── localisation & saisie (Étape 5) ──────────────────────────────────────
    def localiser_objet(self, phrase: str, label: str, nb_mesures: int, timeout_s: float):
        return self.serveur.localiser_objet(self, phrase, label, nb_mesures, timeout_s)

    def saisir_objet(self, point, repere: str, largeur: float, sol_z: float,
                     age_pos: float, age_max: float):
        return self.serveur.saisir_objet(self, point, repere, largeur, sol_z, age_pos, age_max)

    @property
    def periode(self) -> float:
        return self.serveur.periode_s

    def publier(self, vx: float, vy: float, wz: float) -> None:
        self.serveur.publier(vx, vy, wz)

    def attendre(self, duree_s: float) -> None:
        self.serveur.attendre(duree_s)

    def annule(self) -> bool:
        return bool(self.goal_handle.is_cancel_requested) or self.serveur.preempte()

    def feedback(self, phase: str, progress: float) -> None:
        retour = ExecuteSkill.Feedback()
        retour.phase = phase
        retour.progress = float(max(0.0, min(1.0, progress)))
        retour.detail_json = json.dumps({"skill": self.serveur.skill_courant or ""})
        self.goal_handle.publish_feedback(retour)

    def maintenant(self) -> float:
        return time.monotonic()

    def echeance(self) -> float:
        if self._echeance is None:
            self._echeance = self.maintenant() + self.timeout_s
        return self._echeance

    def expire(self) -> bool:
        return self.maintenant() >= self.echeance()

    def prochaine_image(self, camera: str, timeout_s: float):
        topic = {"wrist": "/wrist_camera/image_raw",
                 "astra": "/camera/color/image_raw"}.get(camera)
        if topic is None:
            return None
        return self.serveur.derniere_image(topic, timeout_s)

    def ecrire_snapshot(self, image, camera: str) -> str:
        return self.serveur.ecrire_snapshot(image, camera)


class ServeurSkills(Node):
    def __init__(self, registre: str | Path | None = None, etats: Etats | None = None,
                 editeur=None, demarrer: bool = False, nom: str = "skill_server",
                 poses: str | Path | None = None, preconditions: str | Path | None = None,
                 executeur_bras=None, bail_state: str | Path | None = None,
                 operator_token: str | None = None, navigateur=None):
        super().__init__(nom)
        self.declare_parameter("registre", REGISTRE_PAR_DEFAUT)
        self.declare_parameter("snapshots_dir", SNAPSHOTS_PAR_DEFAUT)
        self.declare_parameter("periode_s", 0.05)
        self.declare_parameter("arm_poses", POSES_PAR_DEFAUT)
        self.declare_parameter("preconditions", PRECONDITIONS_PAR_DEFAUT)
        self.declare_parameter("bail_state", BAIL_PAR_DEFAUT)
        self.declare_parameter("operator_token", "")

        chemin = str(registre or self.get_parameter("registre").value)
        self.definitions: dict[str, Definition] = charger(chemin)
        self.periode_s = float(self.get_parameter("periode_s").value)
        self.snapshots_dir = Path(str(self.get_parameter("snapshots_dir").value))

        # Liste blanche des poses et enveloppe de repos : chargées au démarrage, pas au
        # premier goal. Un fichier inutilisable doit empêcher le service de démarrer,
        # pas produire un refus incompréhensible au moment du mouvement (P13).
        chemin_poses = str(poses or self.get_parameter("arm_poses").value)
        chemin_preconditions = str(preconditions or self.get_parameter("preconditions").value)
        self.poses = bras.charger(chemin_poses)
        self.regles = regles_preconditions.charger(chemin_preconditions)

        self.etats = etats if etats is not None else Etats()
        self._detections: list = []
        self._detections_stamp = 0.0
        self._en_cours = None                 # goal_handle du skill en exécution
        self.skill_courant: str | None = None
        self._preemption = threading.Event()  # stop demandé pendant une exécution
        self._verrou = threading.Lock()
        # DEC-LAB-14 : bail de goal. Le verrou d'exécution n'est levé qu'après un
        # statut terminal exact ; un timeout ou une perte de transport laisse le bail
        # en CANCEL_PENDING/UNCERTAIN, donc aucun goal suivant n'est admis.
        # Le journal rend le bail persistant : un redémarrage ne remet pas le compteur
        # à zéro, il relit l'exécution engagée comme UNCERTAIN.
        chemin_bail = bail_state or str(self.get_parameter("bail_state").value)
        self._bail = GoalLease(max_goals=int(os.environ.get("CLAWBOT_GOAL_LEASE_MAX", "10000")),
                               chemin=chemin_bail)
        self._jeton_operateur = (operator_token if operator_token is not None
                                 else str(self.get_parameter("operator_token").value)
                                 or os.environ.get("CLAWBOT_OPERATOR_TOKEN", ""))
        etat_repris = self._bail.snapshot()
        if etat_repris.phase != Phase.IDLE:
            self.get_logger().error(
                "bail repris d'un processus precedent : execution inconnue "
                f"({etat_repris.phase.value}, goal {etat_repris.goal_id}) — aucun goal "
                "admis avant un geste operateur authentifie")
        if not self._jeton_operateur:
            self.get_logger().warn(
                "aucun jeton operateur configure : la liberation d'un bail retenu est "
                "refusee (fail-closed)")

        from geometry_msgs.msg import Twist

        self.cmd_pub = editeur if editeur is not None else self.create_publisher(
            Twist, "/cmd_vel/skill", 10)

        groupe_etats = MutuallyExclusiveCallbackGroup()
        self.create_subscription(String, "/safety/state",
                                 lambda m: self.etats.maj_safety(m.data), 10,
                                 callback_group=groupe_etats)
        # L'état des capacités est publié en TRANSIENT_LOCAL et UNIQUEMENT quand il
        # change (contrat §3.5, PublieurEtat). Un abonné VOLATILE — le défaut — ne
        # reçoit donc rien tant qu'aucune transition n'a lieu APRÈS son démarrage :
        # constaté en LAB-03, le serveur de skills refusait tous les skills avec
        # « capacité base inactive » alors que le gestionnaire publiait ACTIVE.
        # On s'abonne avec la même durabilité que l'éditeur : le dernier état connu est
        # livré immédiatement.
        qos_capacites = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                                   durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(String, "/clawbot/capabilities/state",
                                 lambda m: self.etats.maj_capacites(m.data),
                                 qos_capacites, callback_group=groupe_etats)
        try:
            from vision_msgs.msg import Detection2DArray

            def _recevoir(message) -> None:
                self._detections = _liste_detections(message)
                self._detections_stamp = time.monotonic()

            self.create_subscription(Detection2DArray, "/perception/detections",
                                     _recevoir, 10, callback_group=groupe_etats)
        except ImportError:                                  # pragma: no cover
            self.get_logger().warn("vision_msgs absent : detect_objects indisponible")
        try:
            from nav_msgs.msg import Odometry

            self.create_subscription(Odometry, "/odom", self._sur_odom, 10,
                                     callback_group=groupe_etats)
        except ImportError:                        # pragma: no cover
            self.get_logger().warn("nav_msgs absent : odométrie indisponible")

        # Angles de servo relus par le pilote : seule mesure du bras (REQ-ARM-005/006).
        # Abonnement typé conservé par le nœud ; la sonde de capacité s'abonne de son
        # côté, sur la même durée de vie courte.
        self.create_subscription(Int32MultiArray, "/arm/servo_angles",
                                 self._sur_servo_angles, 10,
                                 callback_group=groupe_etats)

        if executeur_bras is not None:
            self.executeur_bras = executeur_bras
        elif ExecuteurMoveIt is None:
            # Dépendances MoveIt absentes (profil SIM sans MoveIt) : les skills qui
            # exigent le bras renverront HARDWARE/INTERFACE absent, les autres
            # fonctionnent. Aucun skill n'est déclaré disponible par erreur.
            self.executeur_bras = None
            self.get_logger().warn(
                "MoveIt/control_msgs absents : executor de bras desactive, "
                "skills de manipulation indisponibles")
        else:
            self.executeur_bras = ExecuteurMoveIt(self, self.etats)

        # Nav2 est optionnel, comme MoveIt : sans lui, `navigate_to` refuse en le disant.
        self.navigateur = navigateur
        if navigateur is None:
            try:
                from .navigateur import Navigateur

                self.navigateur = Navigateur(self)
            except ImportError as erreur:
                self.get_logger().warn(f"navigate_to indisponible : {erreur}")

        self._images: dict[str, object] = {}
        self._images_lock = threading.Lock()
        self._base_speed_mps = 0.0
        self._vocab_lock = threading.Lock()
        self._vocab_accuses: list[dict] = []
        self._objets_3d: dict[str, list[tuple[float, tuple[float, float, float]]]] = {}
        self._pub_vocab = self.create_publisher(String, "/perception/vocabulaire", 10)
        self.create_subscription(
            String, "/perception/vocabulaire/etat", self._sur_vocab_etat,
            QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
            callback_group=groupe_etats)
        try:
            from vision_msgs.msg import Detection3DArray

            self.create_subscription(
                Detection3DArray, "/perception/objets_3d", self._sur_objets_3d, 20,
                callback_group=groupe_etats)
        except ImportError:                        # pragma: no cover
            pass
        self._cli_arm_traj = None
        self._cli_grip_traj = None
        try:
            from control_msgs.action import FollowJointTrajectory
            from rclpy.action import ActionClient

            self._cli_arm_traj = ActionClient(
                self, FollowJointTrajectory, "/arm_controller/follow_joint_trajectory",
                callback_group=ReentrantCallbackGroup())
            self._cli_grip_traj = ActionClient(
                self, FollowJointTrajectory, "/grip_controller/follow_joint_trajectory",
                callback_group=ReentrantCallbackGroup())
        except ImportError:                        # pragma: no cover
            pass
        try:
            from rclpy.qos import qos_profile_sensor_data
            from sensor_msgs.msg import Image

            # QoS capteur (best effort) : une caméra publie en best effort, un abonné
            # reliable ne reçoit rien (leçon P05 sur les flux image).
            for topic in ("/wrist_camera/image_raw", "/camera/color/image_raw"):
                self.create_subscription(
                    Image, topic,
                    lambda m, t=topic: self._sur_image(t, m),
                    qos_profile_sensor_data,
                    callback_group=groupe_etats)
        except ImportError:                        # pragma: no cover
            pass

        self._action = ActionServer(
            self, ExecuteSkill, "/clawbot/execute_skill",
            execute_callback=self.executer_goal,
            goal_callback=lambda _g: GoalResponse.ACCEPT,
            cancel_callback=lambda _g: CancelResponse.ACCEPT,
            callback_group=ReentrantCallbackGroup())

        # Geste opérateur de libération d'un bail retenu. Aucun fichier, condensat ou
        # chemin ne peut le remplacer : ce service exige un jeton comparé en temps
        # constant, refuse les demandeurs qui ne sont pas une identité, et refuse
        # tant qu'une exécution est engagée.
        self.create_service(ClearGoalLease, "/clawbot/goal_lease/clear",
                            self._rendre_bail_operateur)

        self.get_logger().info(
            f"skill_server pret : {len(self.definitions)} skills ({', '.join(self.definitions)})")
        self._executeur = None
        self._fil = None
        if demarrer:
            self._executeur = MultiThreadedExecutor(num_threads=3)
            self._executeur.add_node(self)
            self._fil = threading.Thread(target=self._executeur.spin, daemon=True)
            self._fil.start()

    def preempte(self) -> bool:
        """Vrai quand un `stop` a demandé la préemption du skill en cours."""
        return self._preemption.is_set()

    def _refus_safety(self) -> str | None:
        """Code de refus si l'autorité S1 n'autorise pas le mouvement (fail-closed).

        Même prédicat que celui employé par les skills : une seule source de vérité,
        pour que la défense en profondeur ne puisse pas diverger de la boucle.
        """
        from .deplacement import code_safety

        return code_safety(self.etats.safety_state, self.etats.estop_latched,
                           self.etats.protective_stop, self.etats.safety_reason)

    # ── abonnements d'état ───────────────────────────────────────────────────
    def _sur_odom(self, msg) -> None:
        import math
        position = msg.pose.pose.position
        self.etats.maj_odom(position.x, position.y, Etats.lacet(msg.pose.pose.orientation))
        tw = msg.twist.twist
        self._base_speed_mps = max(math.hypot(tw.linear.x, tw.linear.y),
                                   abs(tw.angular.z) * 0.15)

    def _sur_vocab_etat(self, msg: String) -> None:
        try:
            data = json.loads(msg.data)
        except ValueError:
            return
        with self._vocab_lock:
            self._vocab_accuses.append(data)

    def _sur_objets_3d(self, msg) -> None:
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec * 1e-9
        with self._vocab_lock:
            for d in msg.detections:
                if not d.results:
                    continue
                lbl = d.results[0].hypothesis.class_id
                p = d.bbox.center.position
                lst = self._objets_3d.setdefault(lbl, [])
                lst.append((stamp, (float(p.x), float(p.y), float(p.z))))
                if len(lst) > 40:
                    del lst[:-40]

    def _charger_config_saisie(self) -> tuple[float, float]:
        import yaml
        candidats = []
        try:
            from ament_index_python.packages import get_package_share_directory
            candidats.append(Path(get_package_share_directory("clawbot_sim")) / "config" / "saisie_sim.yaml")
        except Exception:
            pass
        racine = Path(__file__).resolve().parents[2]
        candidats.append(racine / "clawbot_sim" / "config" / "saisie_sim.yaml")
        for c in candidats:
            if c.is_file():
                cfg = yaml.safe_load(c.read_text(encoding="utf-8")) or {}
                return float(cfg["seuil_prise_servo6_deg"]), float(cfg.get("age_max_angle_s", 1.5))
        return 103.0, 1.5

    def localiser_objet(self, ctx, phrase: str, label: str, nb_mesures: int, timeout_s: float):
        from .localisation_objet import executer_localisation

        def envoyer_vocab(lbl: str, phr: str, to_s: float):
            req_id = f"loc_{uuid.uuid4().hex[:8]}"
            with self._vocab_lock:
                self._vocab_accuses.clear()
                self._objets_3d.pop(lbl, None)
            self._pub_vocab.publish(String(data=json.dumps({"id": req_id, "objets": {lbl: phr}})))
            fin = time.monotonic() + to_s
            while time.monotonic() < fin and not ctx.annule():
                with self._vocab_lock:
                    for acc in self._vocab_accuses:
                        if acc.get("id") == req_id:
                            if acc.get("applique"):
                                return True, float(acc.get("depuis", 0.0)), ""
                            return False, None, str(acc.get("motif", "vocabulaire refusé"))
                time.sleep(0.05)
            return False, None, "détecteur YOLOE muet (aucun accusé /perception/vocabulaire/etat)"

        def lire_det(lbl: str, _depuis: float):
            with self._vocab_lock:
                return list(self._objets_3d.get(lbl, []))

        return executer_localisation(
            phrase=phrase, label=label, nb_mesures=nb_mesures, timeout_s=timeout_s,
            envoyer_vocabulaire=envoyer_vocab, lire_detections=lire_det,
            attendre=ctx.attendre, annule=ctx.annule, maintenant=ctx.maintenant)

    def _envoyer_trajectoire(self, client, joints: list[str], positions, duree_s: float,
                             ctx) -> tuple[bool, str, str]:
        from control_msgs.action import FollowJointTrajectory
        from trajectory_msgs.msg import JointTrajectoryPoint

        if client is None or not client.wait_for_server(timeout_sec=5.0):
            return False, "CAPABILITY_INACTIVE", "serveur d'action bras/pince injoignable"
        but = FollowJointTrajectory.Goal()
        but.trajectory.joint_names = list(joints)
        pt = JointTrajectoryPoint(positions=[float(v) for v in positions])
        pt.time_from_start.sec = int(duree_s)
        pt.time_from_start.nanosec = int(round((duree_s - int(duree_s)) * 1e9))
        but.trajectory.points = [pt]
        envoi = client.send_goal_async(but)
        fin = time.monotonic() + 10.0
        while not envoi.done() and time.monotonic() < fin:
            if ctx.annule() or self.etats.estop_latched:
                return False, "CANCELED" if ctx.annule() else "SAFETY_ESTOP", "interrompu"
            time.sleep(0.05)
        if not envoi.done() or not envoi.result().accepted:
            return False, "BRAS_NON_RESERVE", "trajectoire refusée par le contrôleur"
        handle = envoi.result()
        res_f = handle.get_result_async()
        fin2 = time.monotonic() + duree_s + 35.0
        while not res_f.done() and time.monotonic() < fin2:
            if ctx.annule() or self.etats.estop_latched:
                handle.cancel_goal_async()
                return False, "CANCELED" if ctx.annule() else "SAFETY_ESTOP", "interrompu"
            time.sleep(0.05)
        if not res_f.done():
            handle.cancel_goal_async()
            return False, "TIMEOUT", "trajectoire sans réponse"
        r = res_f.result().result
        if int(r.error_code) != 0:
            return False, "ARM_EXECUTION_FAILED", r.error_string or f"code {r.error_code}"
        return True, "", "ok"

    def saisir_objet(self, ctx, point, repere: str, largeur: float, sol_z: float,
                     age_pos: float, age_max: float):
        import math
        from .action_saisir import ResultatSaisie, executer_saisie
        from .approche_saisie import monde_vers_base

        point_base = tuple(float(v) for v in point)
        if repere == "odom":
            if (not self.etats.odom_recue or self.etats.odom_stamp is None
                    or (time.monotonic() - self.etats.odom_stamp) > 1.5):
                return ResultatSaisie(False, False, "SENSOR_STALE", "odométrie indisponible")
            point_base = monde_vers_base(point_base, (self.etats.x, self.etats.y, self.etats.yaw))

        seuil_deg, age_max_angle_s = self._charger_config_saisie()
        axes = [f"arm_joint{i}" for i in range(1, 6)]

        def lire_pose_bras():
            angles = self.etats.servo_angles
            if not angles or len(angles) < 5:
                return (0.0, math.pi / 2, -math.pi / 2, -math.pi / 2, 0.0)
            # Conversion inverse standard : deg -> rad (centre 90° sauf j2/j3/j4)
            return (0.0, math.pi / 2, -math.pi / 2, -math.pi / 2, 0.0)

        def lire_servo6():
            angles = self.etats.servo_angles
            age = self.etats.age_servo()
            if not angles or len(angles) < 6:
                return None, None
            return float(angles[-1]), age

        return executer_saisie(
            point_base=point_base, largeur_m=largeur, sol_z_m=sol_z,
            age_position_s=age_pos, age_max_position_s=age_max,
            seuil_prise_deg=seuil_deg, age_max_angle_s=age_max_angle_s,
            vitesse_base_mps=lambda: self._base_speed_mps,
            lire_pose_bras_rad=lire_pose_bras,
            lire_servo6=lire_servo6,
            bouger_bras=lambda q, d: self._envoyer_trajectoire(self._cli_arm_traj, axes, q, d, ctx),
            bouger_pince=lambda q, d: self._envoyer_trajectoire(self._cli_grip_traj, ["grip_joint"], [q], d, ctx),
            attendre=ctx.attendre,
            annule=ctx.annule,
            arret_urgence=lambda: bool(self.etats.estop_latched),
        )

    def _sur_servo_angles(self, msg) -> None:
        self.etats.maj_servo_angles(list(msg.data))

    def _sur_image(self, topic: str, msg) -> None:
        with self._images_lock:
            self._images[topic] = msg

    # ── sortie de vitesse ────────────────────────────────────────────────────
    def publier(self, vx: float, vy: float, wz: float) -> None:
        from geometry_msgs.msg import Twist

        # Préemption : aucune consigne non nulle ne part, y compris celle qu'un skill
        # en cours publierait entre deux observations du drapeau. La consigne nulle
        # reste autorisée — elle doit précéder le statut terminal.
        if (vx, vy, wz) != (0.0, 0.0, 0.0) and (
                self._preemption.is_set() or self._refus_safety() is not None):
            return
        commande = Twist()
        commande.linear.x = float(vx)
        commande.linear.y = float(vy)
        commande.angular.z = float(wz)
        self.cmd_pub.publish(commande)

    def attendre(self, duree_s: float) -> None:
        if duree_s > 0:
            time.sleep(min(duree_s, 1.0))

    # ── images ───────────────────────────────────────────────────────────────
    def derniere_image(self, topic: str, timeout_s: float):
        fin = time.monotonic() + max(0.1, timeout_s)
        while time.monotonic() < fin:
            with self._images_lock:
                if topic in self._images:
                    return self._images[topic]
            time.sleep(0.05)
        return None

    def ecrire_snapshot(self, image, camera: str) -> str:
        import cv2                    # noqa: PLC0415 - dépendance lourde, import tardif
        import numpy as np

        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        mission = (self.skill_courant or "skill")
        horodatage = time.strftime("%Y%m%d-%H%M%S")
        chemin = self.snapshots_dir / f"{mission}_{camera}_{horodatage}.jpg"
        hauteur, largeur = image.height, image.width
        donnees = np.frombuffer(bytes(image.data), dtype=np.uint8)
        try:
            frame = donnees.reshape((hauteur, largeur, -1))[:, :, :3]
            if frame.shape[2] == 3:                   # bgr8 ou rgb8
                frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
        except ValueError:
            frame = cv2.imdecode(donnees, cv2.IMREAD_COLOR)
        cv2.imwrite(str(chemin), frame)
        return str(chemin)

    # ── exécution d'un goal ──────────────────────────────────────────────────
    @staticmethod
    def _cle_goal(goal_handle) -> str:
        """Identité stable du goal : UUID rcl_action, sinon mission + horloge."""
        identifiant = getattr(getattr(goal_handle, "goal_id", None), "uuid", b"")
        try:
            # rclpy expose `uuid` en array.array('B') : sa véracité est ambiguë,
            # seule sa conversion en bytes est fiable.
            brut = bytes(identifiant)
        except (TypeError, ValueError):
            brut = b""
        if brut:
            return brut.hex()
        requete = getattr(goal_handle, "request", None)
        mission = str(getattr(requete, "mission_id", "") or "")
        return f"{mission}:{time.monotonic_ns()}"

    def bail_etat(self):
        """Photo du bail de goal (observabilité DEC-LAB-14)."""
        return self._bail.snapshot()

    def reconcilier(self, preuve: str | Path) -> dict:
        """No file-based release of an uncertain goal; keep the hold in place."""
        etat = self._bail.snapshot()
        return {"ok": False, "raison": "reconciliation non qualifiee",
                "phase": etat.phase.value, "rejoue": False}

    def _rendre_bail_operateur(self, requete, reponse):
        """Libération d'un bail retenu par geste opérateur authentifié.

        Fail-closed : sans jeton configuré, aucun rendu. Une chaîne « operator » n'est
        pas une identité ; un fichier n'est pas une preuve. Le service ne publie
        aucune consigne et ne touche pas au créneau d'exécution.
        """
        demandeur = (requete.requester or "").strip().lower()
        if demandeur in DEMANDEURS_INTERDITS:
            reponse.ok = False
            reponse.message = f"demandeur refuse : {requete.requester!r}"
            return reponse
        if not self._jeton_operateur:
            reponse.ok = False
            reponse.message = ("aucun jeton operateur configure : liberation refusee "
                               "(fail-closed)")
            return reponse
        if not hmac.compare_digest((requete.auth_token or "").encode(),
                                   self._jeton_operateur.encode()):
            reponse.ok = False
            reponse.message = "jeton operateur absent ou invalide"
            return reponse
        with self._verrou:
            if self._en_cours is not None:
                reponse.ok = False
                reponse.message = ("execution engagee : liberation refusee tant que le "
                                   "statut terminal n'est pas observe")
                return reponse
            rendu = self._bail.force_idle(raison=f"operateur:{demandeur}")
        reponse.ok = bool(rendu)
        reponse.message = ("bail rendu par geste operateur" if rendu
                           else "aucun bail tenu")
        self.get_logger().warn(f"bail de goal : {reponse.message} (demandeur {demandeur})")
        return reponse

    def _refuser(self, goal_handle, resultat, issue: Resultat, cle: str | None, **champs):
        """Refus explicite : le bail rendu, jamais un résultat par défaut."""
        try:
            resultat = self._terminer(goal_handle, resultat, issue, **champs)
        except Exception:
            if cle is not None:
                self._bail.transport_lost(cle)
            raise
        if cle is not None:
            self._rendre_bail(goal_handle, cle, 6)
        return resultat

    def executer_goal(self, goal_handle):
        demandee = goal_handle.request.skill
        resultat = ExecuteSkill.Result()
        # `stop` est un contrôle de préemption, pas un goal de mission : il ne prend
        # jamais le bail, sinon il serait refusé par le goal qu'il doit interrompre.
        cle = None if demandee == "stop" else self._cle_goal(goal_handle)

        # DEC-LAB-14 : un seul goal détient le bail. Tant qu'il n'a pas rendu un statut
        # terminal exact, aucun autre goal n'est admis — même si son exécuteur a
        # disparu. Un refus explicite vaut mieux qu'un succès par défaut.
        if cle is not None and not self._bail.reserve(cle):
            # Concurrence vivante : conserver le code historique CAPABILITY_CONFLICT.
            # Bail retenu sans exécution en cours : orphelin ou exécution incertaine.
            occupe = self._en_cours is not None and demandee != "stop"
            return self._terminer(goal_handle, resultat, Resultat(
                REJECTED,
                "CAPABILITY_CONFLICT" if occupe else "GOAL_LEASE_HELD",
                ("un skill s'exécute déjà : un seul à la fois" if occupe else
                 "un goal occupe encore le bail : statut terminal non obtenu")),
                skill=demandee)

        if demandee not in self.definitions:
            return self._refuser(goal_handle, resultat, Resultat(
                REJECTED, "UNKNOWN_SKILL", f"skill inconnu : {demandee!r}"),
                cle, skill=demandee)

        try:
            params = json.loads(goal_handle.request.params_json or "{}")
        except ValueError as exc:
            return self._refuser(goal_handle, resultat, Resultat(
                REJECTED, "INVALID_PARAMS", f"params_json illisible : {exc}"),
                cle, skill=demandee)
        if not isinstance(params, dict):
            return self._refuser(goal_handle, resultat, Resultat(
                REJECTED, "INVALID_PARAMS", "params_json doit être un objet"),
                cle, skill=demandee)

        definition = self.definitions[demandee]
        try:
            erreurs = valider_parametres(definition, params)
        except Exception as exc:                    # noqa: BLE001
            # Une validation qui échoue est un refus explicite, jamais un goal
            # abandonné avec un résultat par défaut (DEC-LAB-10 : un résultat par
            # défaut se lit outcome 0, donc comme un succès).
            self.get_logger().error(f"{demandee} : validation impossible ({exc})")
            return self._refuser(goal_handle, resultat, Resultat(
                REJECTED, "VALIDATION_UNAVAILABLE",
                f"validation des paramètres impossible : {exc}"[:200]),
                cle, skill=demandee, params=params)
        if erreurs:
            return self._refuser(goal_handle, resultat, Resultat(
                REJECTED, "INVALID_PARAMS", "; ".join(erreurs)[:300]),
                cle, skill=demandee, params=params)

        # `stop` ne prend jamais le créneau d'exécution : il ne fait que lever la
        # préemption sur l'exécution vivante. Écraser `_en_cours`/`skill_courant` avec
        # le handle du stop faisait perdre à la mission son propre créneau : à la
        # sortie du stop, `_rendre_bail` remettait `_en_cours` à None et effaçait
        # `_preemption` AVANT que le skill en cours ne l'ait observé. Le stop ne
        # préemptait donc qu'en fonction de l'ordonnancement, et un goal concurrent
        # était refusé en GOAL_LEASE_HELD au lieu de CAPABILITY_CONFLICT.
        prend_creneau = demandee != "stop"
        with self._verrou:
            occupe = self._en_cours is not None
            conflit = occupe and prend_creneau
            if not conflit:
                if prend_creneau:
                    self._en_cours = goal_handle
                    self.skill_courant = demandee
                    if cle is not None:
                        self._bail.response(cle, accepted=True)
                elif occupe:
                    # Bail et créneau restent à la mission ; seul le drapeau change.
                    self._preemption.set()
        # _refuser may need the same non-reentrant lock to finish the lease.
        if conflit:
            return self._refuser(goal_handle, resultat, Resultat(
                REJECTED, "CAPABILITY_CONFLICT", "un skill s'exécute déjà"),
                cle, skill=demandee, params=params)

        try:
            skill = construire(definition, self.regles)
            code = skill.check_preconditions(self.etats, params)
            if code:
                resultat_skill = Resultat(
                    FAILED, code, skill.detail_precondition(self.etats, params))
            else:
                ctx = Contexte(self, params, goal_handle, definition=definition)
                resultat_skill = skill.execute(ctx)
                if ctx.expire() and cle is not None:
                    # Échéance atteinte : l'annulation est engagée. La libération du
                    # bail attend le statut terminal exact (DEC-LAB-14).
                    self._bail.timeout(cle)
                    if resultat_skill.outcome == SUCCEEDED:
                        # Un skill ne peut pas se déclarer réussi après son échéance :
                        # le succès serait une affirmation non couverte par le budget.
                        resultat_skill = Resultat(
                            FAILED, "TIMEOUT",
                            "échéance atteinte avant la fin du skill")
        except Exception as exc:                        # noqa: BLE001
            self.get_logger().error(f"{demandee} : exception {exc}")
            resultat_skill = Resultat(FAILED, "UNHANDLED_EXCEPTION", str(exc)[:200])

        # Demande de vitesse nulle avant le statut terminal. Cela ne prouve ni
        # la révocation de l'autorité S1 ni l'arrêt mesuré du robot.
        self.publier(0.0, 0.0, 0.0)

        if resultat_skill.outcome == CANCELED or goal_handle.is_cancel_requested:
            statut_attendu = 5
            try:
                goal_handle.canceled()
            except Exception:                         # noqa: BLE001
                # Préemption par `stop` : rcl_action refuse la transition EXECUTING →
                # CANCELED sans demande d'annulation du client. L'état DDS est donc
                # ABORTED, mais le résultat porte bien l'issue CANCELED.
                statut_attendu = 6
                try:
                    goal_handle.abort()
                except Exception:
                    if cle is not None:
                        self._bail.transport_lost(cle)
                    raise
            resultat.outcome = CANCELED
            resultat.error_code = ""
            resultat.message = resultat_skill.message or "annulé"
            self._rendre_bail(goal_handle, cle, statut_attendu)
            return resultat

        try:
            resultat = self._terminer(goal_handle, resultat, resultat_skill,
                                      mission_id=goal_handle.request.mission_id, params=params,
                                      skill=demandee)
        except Exception:
            if cle is not None:
                self._bail.transport_lost(cle)
            raise
        self._rendre_bail(
            goal_handle, cle,
            4 if resultat_skill.outcome == SUCCEEDED else 6)
        return resultat

    def _rendre_bail(self, goal_handle, cle: str | None, statut: int) -> None:
        """Release only after the actual transport status matches the transition.

        The expected status is not itself evidence. No cancellation ACK is
        fabricated here. Absence, inconsistency or error leaves a held lease.
        """
        with self._verrou:
            if cle is not None:
                try:
                    observe = goal_handle.status
                except Exception:
                    observe = None
                if (type(observe) is not int or observe not in (4, 5, 6)
                        or observe != statut or not self._bail.terminal(cle, ros_status=observe)):
                    self._bail.transport_lost(cle)
                    self.get_logger().error(
                        "bail non rendu : statut ROS terminal non confirme")
                    return
            if self._en_cours is goal_handle:
                self._en_cours = None
                self.skill_courant = None
                self._preemption.clear()

    def _terminer(self, goal_handle, resultat, issue: Resultat, mission_id: str = "",
                  params: dict | None = None, skill: str = ""):
        resultat.outcome = issue.outcome
        resultat.error_code = issue.error_code
        resultat.error_category = ""
        resultat.message = issue.message
        resultat.result_json = issue.result_json or "{}"
        if issue.outcome == SUCCEEDED:
            goal_handle.succeed()
        elif issue.outcome == REJECTED:
            goal_handle.abort()
        else:
            goal_handle.abort()
        if issue.error_code:
            try:
                resultat.failure_report_json = self.rapport_echec(
                    mission_id or "sans-mission", issue, params or {},
                    skill=skill or self.skill_courant or "")
            except Exception as exc:                 # noqa: BLE001 - ne jamais perdre le résultat
                self.get_logger().error(f"rapport d'échec indisponible : {exc}")
                resultat.failure_report_json = ""
            try:
                from clawbot_common.errors import category

                resultat.error_category = category(issue.error_code)
            except Exception:                            # pragma: no cover
                resultat.error_category = ""
        else:
            resultat.failure_report_json = ""
        return resultat

    def rapport_echec(self, mission_id: str, issue: Resultat, params: dict,
                      skill: str = "") -> str:
        from clawbot_common.errors import rapport_echec

        sante = {
            "level": "OK" if self.etats.safety_state in ("OK", "UNKNOWN") else "ERROR",
            "active_capabilities": sorted(n for n in self.etats.capacites
                                          if self.etats.capacite_active(n)),
            "stale_flows": [],
            "safety_state": self.etats.safety_state,
            "estop_latched": bool(self.etats.estop_latched),
            "voltage": 0.0,
        }
        try:
            rapport = rapport_echec(
                mission_id=mission_id, objective="", step_index=0,
                skill=skill or self.skill_courant or "inconnu", params=params,
                error_code=issue.error_code, message=issue.message, health=sante,
                budget={"escalations_left": 2, "same_step_attempts_left": 1,
                        "time_left_s": 120.0})
        except KeyError:                                 # code hors table
            return ""
        return json.dumps(rapport, ensure_ascii=False)

    # ── arrêt propre ─────────────────────────────────────────────────────────
    def destroy_node(self):
        if self._executeur is not None:
            self._executeur.shutdown(timeout_sec=2.0)
            self._executeur = None
        super().destroy_node()


def main(argv=None) -> int:
    from rclpy.executors import ExternalShutdownException

    rclpy.init(args=argv)
    serveur = None
    try:
        serveur = ServeurSkills()
        executeur = MultiThreadedExecutor(num_threads=3)
        executeur.add_node(serveur)
        executeur.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        if serveur is not None:
            serveur.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())