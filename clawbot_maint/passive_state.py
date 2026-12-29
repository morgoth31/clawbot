"""Observation passive de l'état robot pour le jalon S05 (CB-052) — lecture seule.

Traçabilité : CB-052 (S05), DIA-06 (contrat `RobotStateSnapshot`), ARCHITECTURE_MAINTENANCE.md §2,
SPECIFICATION_ROBOT_STATE_MANAGER.md §1.

Garanties de sûreté, vérifiées par les tests :

  - **lecture seule** : chaque sonde est une commande `ros2 topic echo --once`, `systemctl
    is-active` ou une lecture de `/proc` ; aucune ne publie, n'appelle un service, ne redémarre
    une unité ni n'écrit sur le disque ;
  - **aucune dépendance à `rclpy`** : le module est importable hors ROS et testable sans robot ;
  - **absence explicite** : une sonde muette rend `UNKNOWN` (ou `STALE` / `INVALID`) avec sa
    raison, jamais une valeur par défaut présentée comme valide ;
  - **contrat inchangé** : le snapshot produit est un `RobotStateSnapshot` de `clawbot_safety`,
    importé tel quel. Ce module ne modifie ni le contrat ni ses règles.

Le module ne remplace pas le nœud ROS 2 `RobotStateManager` (DIA-06, CB-050) : il produit la
même structure depuis l'hôte, pour l'ingénierie DEV/MAINT, sans s'insérer dans la chaîne S1.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Protocol, Sequence, Tuple

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT / "clawbot_safety") not in sys.path:
    sys.path.insert(0, str(ROOT / "clawbot_safety"))

from clawbot_safety.robot_state_manager import RobotStateSnapshot  # noqa: E402

#: Au-delà de ce délai, la valeur d'une sonde n'est plus une mesure mais un souvenir.
STALE_S = 2.0

#: Unités dont l'absence change l'interprétation de l'état (issues de capabilities.yaml).
UNITES_ATTENDUES = (
    "ros2-driver-node",
    "clawbot-safety-arbitrator",
    "clawbot-ekf",
    "clawbot-lidar",
    "clawbot-director",
    "clawbot-skill-server",
    "clawbot-health-monitor",
    "clawbot-capability-manager",
    "rosbridge",
)


@dataclass(frozen=True)
class Sonde:
    """Une commande de lecture et le budget de temps qui lui est accordé."""

    nom: str
    commande: Tuple[str, ...]
    timeout_s: float = 8.0


def _sonde_echo(topic: str, champ: Optional[str] = None) -> Sonde:
    cmd = ["ros2", "topic", "echo", topic, "--once", "--full-length"]
    if champ:
        cmd += ["--field", champ]
    return Sonde(nom=topic.strip("/").replace("/", "_"), commande=tuple(cmd))


#: Les sondes ROS 2. Aucune ne publie : `topic echo` s'abonne et sort au premier message.
SONDES_ROS: Tuple[Sonde, ...] = (
    _sonde_echo("/safety/state", "data"),
    _sonde_echo("/director/state", "data"),
    _sonde_echo("/arm/servo_angles", "data"),
    _sonde_echo("/voltage", "data"),
    _sonde_echo("/clawbot/capabilities/state", "data"),
    _sonde_echo("/imu/data_raw", "orientation_covariance"),
    _sonde_echo("/scan", "header"),
)


@dataclass
class ResultatSonde:
    """Ce qu'une sonde a rendu, et ce qu'on peut en conclure."""

    nom: str
    valeur: Any = None
    statut: str = "UNKNOWN"          # VALID | STALE | INVALID | UNKNOWN
    raison: str = ""
    duree_s: float = 0.0
    commande: Tuple[str, ...] = ()
    code_retour: int = 0
    erreur: str = ""

    def as_evidence(self) -> Dict[str, Any]:
        return {
            "nom": self.nom,
            "statut": self.statut,
            "raison": self.raison,
            "duree_s": round(self.duree_s, 3),
            "commande": " ".join(self.commande),
            "code_retour": self.code_retour,
            "erreur": self.erreur,
        }


class Executeur(Protocol):
    """Interface minimale, pour injecter un faux exécuteur dans les tests."""

    def lancer(self, commande: Sequence[str], timeout_s: float) -> ResultatSonde: ...


class ExecuteurLocal:
    """Exécute réellement les commandes. Ne fait que lire."""

    def __init__(self, domaine: str = "28") -> None:
        self.domaine = domaine

    def lancer(self, commande: Sequence[str], timeout_s: float) -> ResultatSonde:
        nom = commande[3].strip("/").replace("/", "_") if len(commande) > 3 else commande[0]
        debut = time.monotonic()
        try:
            proc = subprocess.run(
                list(commande),
                capture_output=True, text=True, timeout=timeout_s,
                env={"ROS_DOMAIN_ID": self.domaine, "PATH": "/usr/bin:/bin:/usr/local/bin"},
            )
            duree = time.monotonic() - debut
            sortie = (proc.stdout or "").strip()
            erreur = (proc.stderr or "").strip()
            if proc.returncode != 0 or not sortie:
                return ResultatSonde(
                    nom=nom, statut="UNKNOWN", raison="sonde muette ou en erreur",
                    duree_s=duree, commande=tuple(commande), code_retour=proc.returncode,
                    erreur=erreur[:400],
                )
            return ResultatSonde(
                nom=nom, valeur=sortie, statut="VALID", duree_s=duree,
                commande=tuple(commande), code_retour=0,
            )
        except subprocess.TimeoutExpired:
            return ResultatSonde(
                nom=nom, statut="UNKNOWN", raison=f"délai de {timeout_s:g} s dépassé",
                duree_s=time.monotonic() - debut, commande=tuple(commande), code_retour=124,
            )
        except OSError as exc:
            return ResultatSonde(
                nom=nom, statut="UNKNOWN", raison=f"exécution impossible : {exc}",
                duree_s=time.monotonic() - debut, commande=tuple(commande), code_retour=127,
            )


def _json_ou_none(texte: Any) -> Optional[Dict[str, Any]]:
    """Les topics d'état publient une chaîne JSON dans `data`."""
    if not isinstance(texte, str):
        return None
    brut = texte.strip()
    if brut.startswith("'"):
        brut = brut.strip("'")
    try:
        charge = json.loads(brut)
    except (ValueError, TypeError):
        return None
    return charge if isinstance(charge, dict) else None


def _liste_yaml(texte: Any) -> Optional[List[str]]:
    """`ros2 topic echo --field data` rend une liste YAML (`- 93`), pas du JSON."""
    if not isinstance(texte, str):
        return None
    valeurs = [ligne.strip()[2:].strip() for ligne in texte.splitlines() if ligne.strip().startswith("- ")]
    return valeurs or None


def construire_snapshot(
    resultats: Dict[str, ResultatSonde],
    *,
    maintenant: float,
    versions: Optional[Dict[str, str]] = None,
    disque: Optional[Dict[str, Any]] = None,
    memoire: Optional[Dict[str, Any]] = None,
    unites_actives: Optional[Iterable[str]] = None,
) -> RobotStateSnapshot:
    """Assemble un `RobotStateSnapshot` **sans jamais inventer** une valeur absente.

    Chaque domaine porte son statut et sa raison ; `data_validity` récapitule les âges et les
    validités pour qu'un consommateur puisse juger sans faire confiance.
    """
    def res(nom: str) -> ResultatSonde:
        return resultats.get(nom) or ResultatSonde(nom=nom, statut="UNKNOWN", raison="sonde non exécutée")

    securite = res("safety_state")
    mission = res("director_state")
    servos = res("arm_servo_angles")
    tension = res("voltage")
    capacites = res("clawbot_capabilities_state")
    imu = res("imu_data_raw")
    scan = res("scan")

    charge_securite = _json_ou_none(securite.valeur) or {}
    charge_mission = _json_ou_none(mission.valeur) or {}
    charge_capa = _json_ou_none(capacites.valeur) or {}

    # ── servos : la valeur -1 est un défaut de lecture, pas un angle ────────────
    angles = _liste_yaml(servos.valeur) or []
    servos_etat: Dict[str, Dict[str, Any]] = {}
    for index, brut in enumerate(angles, start=1):
        try:
            angle = int(float(brut))
        except (TypeError, ValueError):
            servos_etat[str(index)] = {"status": "UNKNOWN", "raw": brut, "reason": "illisible"}
            continue
        if angle == -1:
            servos_etat[str(index)] = {
                "status": "INVALID", "raw": angle,
                "reason": "relecture -1 : servo absent, câblage ou adresse UART",
            }
        else:
            servos_etat[str(index)] = {"status": "VALID", "raw": angle, "reason": ""}

    # ── IMU : covariance[0] = -1 signifie « orientation non fournie » (REP-145) ──
    cov0 = None
    valeurs_cov = _liste_yaml(imu.valeur) or []
    if valeurs_cov:
        try:
            cov0 = float(valeurs_cov[0])
        except (TypeError, ValueError):
            cov0 = None
    if cov0 is None:
        imu_etat = {"status": "UNKNOWN", "reason": imu.raison or "covariance illisible"}
    elif cov0 < 0:
        imu_etat = {
            "status": "UNKNOWN", "reason": "orientation_covariance[0] = -1 : attitude non fournie",
            "cov0": cov0,
        }
    else:
        imu_etat = {"status": "VALID", "reason": "", "cov0": cov0}

    age_scan = None
    if scan.valeur:
        for ligne in str(scan.valeur).splitlines():
            if "sec:" in ligne:
                try:
                    age_scan = max(0.0, maintenant - float(ligne.split("sec:")[1].strip()))
                except (TypeError, ValueError):
                    age_scan = None

    # ── capacités : l'état publié, et ce qu'il rend indisponible ────────────────
    indisponibles: Dict[str, str] = {}
    disponibles: List[str] = []
    for capacite in charge_capa.get("capabilities", []) or []:
        nom = str(capacite.get("name", "?"))
        etat = str(capacite.get("state", "UNKNOWN"))
        if etat == "ACTIVE":
            disponibles.append(nom)
        else:
            indisponibles[nom] = etat

    actives = set(unites_actives or ())
    unites_absentes = [u for u in UNITES_ATTENDUES if actives and u not in actives]
    # Une sonde déclarée mais jamais exécutée est muette elle aussi : elle doit figurer
    # dans la liste. Ne lister que les résultats obtenus reviendrait à déclarer sain ce
    # qu'on n'a pas interrogé (REQ-OPS-073 : « aucune valeur inventée »).
    domaine = {
        "safety_state": "safety",
        "director_state": "mission",
        "arm_servo_angles": "servos",
        "voltage": "voltage",
        "clawbot_capabilities_state": "capabilities",
        "imu_data_raw": "imu",
        "scan": "scan",
    }
    muettes = {domaine.get(nom, nom) for nom, res in resultats.items() if res.statut != "VALID"}
    muettes |= {domaine.get(s.nom, s.nom) for s in SONDES_ROS if s.nom not in resultats}
    sondes_muettes = sorted(muettes)

    validity: Dict[str, str] = {
        "safety": securite.statut,
        "mission": mission.statut,
        "servos": servos.statut,
        "voltage": tension.statut,
        "capabilities": capacites.statut,
        "imu": imu_etat["status"],
        "scan": scan.statut if age_scan is None or age_scan <= STALE_S else "STALE",
    }
    for nom, etat in servos_etat.items():
        if etat["status"] != "VALID":
            validity[f"servo_{nom}"] = etat["status"]

    return RobotStateSnapshot(
        timestamp_mono_s=maintenant,
        contract_version="1.0",
        software_versions=dict(versions or {}),
        system_health={
            "status": "DEGRADED" if (indisponibles or unites_absentes or sondes_muettes) else "VALID",
            "sondes_muettes": sondes_muettes,
            "unites_absentes": unites_absentes,
            "disque": disque or {},
            "memoire": memoire or {},
        },
        mcu_state={
            "connected": tension.statut == "VALID" and bool(angles),
            "reason": "" if tension.statut == "VALID" else tension.raison,
            "voltage_status": tension.statut,
        },
        sensors_state={
            "imu": imu_etat,
            "lidar": {"status": validity["scan"], "age_s": round(age_scan, 3) if age_scan is not None else None},
        },
        actuators_measured={"servos": servos_etat, "wheels": {"status": "NON MESURE"}},
        energy_state={
            "voltage_v": float(tension.valeur) if tension.statut == "VALID" and _est_flottant(tension.valeur) else None,
            "soc_pct": None,
            "reason": "" if tension.statut == "VALID" else tension.raison,
        },
        localization_state={
            "status": "VALID" if "mapping" in disponibles else "UNKNOWN",
            "map_version": charge_capa.get("stamp"),
        },
        safety_state={
            "global_state": charge_securite.get("state", "UNKNOWN"),
            "estop_latched": bool(charge_securite.get("estop_latched", False)),
            "source": charge_securite.get("source"),
            "max_callback_ms": charge_securite.get("max_callback_ms"),
        },
        current_mission={
            "state": charge_mission.get("state"),
            "task_id": charge_mission.get("task_id"),
            "skill": charge_mission.get("skill"),
            "steps": charge_mission.get("steps"),
            "arm_folded": charge_mission.get("arm_folded"),
        } if charge_mission else None,
        available_capabilities=sorted(disponibles),
        unavailable_capabilities=indisponibles,
        data_validity=validity,
    )


def _est_flottant(valeur: Any) -> bool:
    try:
        float(valeur)
        return True
    except (TypeError, ValueError):
        return False


def ressources_hote() -> Dict[str, Any]:
    """Disque, mémoire et charge — lectures de `/proc` et `statvfs`, sans commande."""
    info: Dict[str, Any] = {}
    try:
        usage = shutil.disk_usage("/")
        info["disque"] = {
            "total_gio": round(usage.total / 2**30, 1),
            "libre_gio": round(usage.free / 2**30, 1),
            "pct_utilise": round(100 * usage.used / usage.total, 1),
        }
    except OSError as exc:
        info["disque"] = {"erreur": str(exc)}
    try:
        mem = pathlib.Path("/proc/meminfo").read_text(encoding="utf-8").splitlines()
        valeurs = {}
        for ligne in mem:
            cle, _, reste = ligne.partition(":")
            if cle in ("MemTotal", "MemAvailable"):
                valeurs[cle] = int(reste.split()[0])
        if "MemTotal" in valeurs and "MemAvailable" in valeurs:
            info["memoire"] = {
                "total_mio": round(valeurs["MemTotal"] / 1024),
                "disponible_mio": round(valeurs["MemAvailable"] / 1024),
                "pct_utilise": round(100 * (1 - valeurs["MemAvailable"] / valeurs["MemTotal"]), 1),
            }
    except (OSError, ValueError, IndexError):
        info["memoire"] = {"erreur": "indisponible"}
    try:
        charge = pathlib.Path("/proc/loadavg").read_text(encoding="utf-8").split()[:3]
        info["charge_1_5_15"] = [float(x) for x in charge]
    except (OSError, ValueError):
        info["charge_1_5_15"] = None
    return info


def collecter(executeur: Executeur, *, domaine: str = "28",
              maintenant: Optional[float] = None) -> Tuple[RobotStateSnapshot, Dict[str, ResultatSonde]]:
    """Lance les sondes dans l'ordre, puis assemble le snapshot.

    Une sonde qui échoue n'interrompt rien : elle rend `UNKNOWN` avec sa raison, et le snapshot
    reste produit. Un état partiel explicite vaut mieux qu'une absence de rapport.
    """
    temps = time.monotonic() if maintenant is None else maintenant
    resultats: Dict[str, ResultatSonde] = {}
    for sonde in SONDES_ROS:
        resultats[sonde.nom] = executeur.lancer(sonde.commande, sonde.timeout_s)
    ressources = ressources_hote()
    return (
        construire_snapshot(
            resultats,
            maintenant=temps,
            versions={"clawbot": _version_production()},
            disque=ressources.get("disque"),
            memoire=ressources.get("memoire"),
        ),
        resultats,
    )


def _version_production() -> str:
    """`git describe` sur la production, en lecture seule."""
    try:
        return subprocess.check_output(
            ["git", "-C", "/home/jetson/clawbot", "describe", "--tags", "--always"],
            text=True, timeout=5.0, stderr=subprocess.DEVNULL,
        ).strip()
    except (subprocess.SubprocessError, OSError):
        return "INCONNU"
