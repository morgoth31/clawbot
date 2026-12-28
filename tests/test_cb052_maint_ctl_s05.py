"""Tests TDD de la brique S05 de `clawbot-maint-ctl` (CB-052) — préparation, non exécutés.

Écrits pendant que le jalon `E_READY` n'est pas qualifié : ils ne s'exécutent pas dans un
sandbox insuffisamment isolé. Ils n'ont besoin ni de ROS ni du robot : toutes les sondes sont
injectées, et les valeurs de référence viennent d'une observation réelle en lecture seule du
2026-12-28T18:39 (voir `artifacts/s05/observation_20261228T1839/observation.txt`).

Chaque test porte l'exigence qu'il couvre, pour que `trace_check.py` la rattache au ticket.
"""
import hashlib
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clawbot_safety"))

from clawbot_maint import evidence, passive_state  # noqa: E402
from clawbot_safety.evolution_classifier import classify_change  # noqa: E402
from clawbot_safety.robot_state_manager import AutoDiagnosticEngine  # noqa: E402


# ── valeurs de référence, relevées sur le robot le 2026-12-28T18:39 (lecture seule) ──────
SECURITE = ('{"estop_latched": false, "max_callback_ms": 5.372, "source": null, "state": "OK"}')
MISSION = (
    '{"state": "IDLE", "task_id": null, "skill": null, "step": null, "steps": 0, "elapsed_s": 0.0,'
    ' "reason": null, "safety": "OK", "safety_age_s": 0.013, "safety_stale": false,'
    ' "arm_angles": [93, 131, -1, 33, 42, 156], "arm_age_s": 0.023, "arm_folded": false,'
    ' "published_at": 1798479585.105}'
)
SERVOS = "- 93\n- 131\n- -1\n- 33\n- 42\n- 156"
TENSION = "12.0"
CAPACITES = json.dumps({
    "capabilities": [
        {"name": "base", "state": "ACTIVE", "requires": [], "conflicts": [], "units": []},
        {"name": "lidar", "state": "ACTIVE", "requires": ["base"], "conflicts": [], "units": []},
        {"name": "mapping", "state": "ACTIVE", "requires": ["base"], "conflicts": [], "units": []},
        {"name": "navigation", "state": "INACTIVE", "requires": ["base"], "conflicts": ["mapping"], "units": []},
        {"name": "arm", "state": "INACTIVE", "requires": ["base"], "conflicts": [], "units": []},
    ],
    "stamp": 1798472257.965302,
})
COVARIANCE_IMU = "- -1.0\n- 0.0\n- 0.0\n- 0.0\n- 0.0"
ENTETE_SCAN = "stamp:\n  sec: 1798479596\n  nanosec: 289534000\nframe_id: laser_link"


class FauxExecuteur:
    """Rend des valeurs figées, sans lancer aucune commande (aucun accès au robot)."""

    def __init__(self, reponses):
        self.reponses = dict(reponses)
        self.appels = []

    def lancer(self, commande, timeout_s):
        self.appels.append(tuple(commande))
        cle = commande[3].strip("/").replace("/", "_") if len(commande) > 3 else commande[0]
        valeur = self.reponses.get(cle)
        if valeur is None:
            return passive_state.ResultatSonde(
                nom=cle, statut="UNKNOWN", raison="sonde non couverte par le faux exécuteur",
                commande=tuple(commande), code_retour=1,
            )
        return passive_state.ResultatSonde(
            nom=cle, valeur=valeur, statut="VALID", duree_s=0.08,
            commande=tuple(commande), code_retour=0,
        )


def executeur_complet():
    return FauxExecuteur({
        "safety_state": SECURITE,
        "director_state": MISSION,
        "arm_servo_angles": SERVOS,
        "voltage": TENSION,
        "clawbot_capabilities_state": CAPACITES,
        "imu_data_raw": COVARIANCE_IMU,
        "scan": ENTETE_SCAN,
    })


# ── garde-fou de conception : aucune sonde ne peut écrire ─────────────────────────────────
@pytest.mark.req("REQ-OPS-070")
def test_sondes_ne_publient_ni_n_appellent_de_service():
    for sonde in passive_state.SONDES_ROS:
        texte = " ".join(sonde.commande)
        assert sonde.commande[:3] == ("ros2", "topic", "echo"), texte
        assert "--once" in sonde.commande, texte
        for interdit in ("pub", "publish", "call", "service", "param set", "set_", "lifecycle"):
            assert interdit not in texte, f"{sonde.nom} contient {interdit}"


# ── le défaut servo 3 est rendu comme INVALID, jamais comme un angle ─────────────────────
@pytest.mark.req("REQ-OPS-071")
def test_servo_minus_un_devient_invalide_et_leve_un_diagnostic_p0():
    snapshot, resultats = passive_state.collecter(executeur_complet(), maintenant=1000.0)
    assert resultats["arm_servo_angles"].statut == "VALID"
    assert snapshot.actuators_measured["servos"]["3"]["status"] == "INVALID"
    assert snapshot.actuators_measured["servos"]["1"]["raw"] == 93
    assert snapshot.data_validity["servo_3"] == "INVALID"

    rapports = AutoDiagnosticEngine().analyze(snapshot)
    identifiants = {r.anomaly_id for r in rapports}
    assert "DIAG-ARM-3" in identifiants
    assert all(r.side_effects_executed == [] for r in rapports)


# ── l'IMU sans attitude ne doit jamais être présentée comme valide ───────────────────────
@pytest.mark.req("REQ-OPS-072")
def test_imu_covariance_negative_reste_unknown_et_leve_un_diagnostic():
    snapshot, _ = passive_state.collecter(executeur_complet(), maintenant=1000.0)
    assert snapshot.sensors_state["imu"]["status"] == "UNKNOWN"
    assert "attitude non fournie" in snapshot.sensors_state["imu"]["reason"]
    rapports = {r.anomaly_id for r in AutoDiagnosticEngine().analyze(snapshot)}
    assert "DIAG-IMU-ATTITUDE" in rapports


# ── un robot muet produit un état partiel explicite, jamais une exception ────────────────
@pytest.mark.req("REQ-OPS-073")
def test_toutes_sondes_muettes_produit_un_snapshot_degrade_sans_exception():
    muet = FauxExecuteur({})
    snapshot, resultats = passive_state.collecter(muet, maintenant=1000.0)
    assert all(res.statut == "UNKNOWN" for res in resultats.values())
    charge = snapshot.to_mcp_snapshot()
    assert charge["system_health"]["status"] == "DEGRADED"
    assert "safety" in charge["system_health"]["sondes_muettes"]
    assert charge["energy_state"]["voltage_v"] is None
    assert charge["safety_state"]["global_state"] == "UNKNOWN"
    # aucune valeur inventée : rien n'est déclaré disponible
    assert charge["available_capabilities"] == []


# ── les preuves exportées ne portent aucun secret ─────────────────────────────────────────
@pytest.mark.req("REQ-OPS-074")
def test_nettoyage_neutralise_jetons_empreintes_et_courriels():
    brut = (
        "token=abcdef123456\n"
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload\n"
        "cle sk-ABCDEFGHIJKLMNOPQRSTUV\n"
        "empreinte 3f" + "a" * 62 + "\n"
        "contact operateur@example.org\n"
    )
    nettoye, motifs = evidence.nettoyer(brut)
    assert "abcdef123456" not in nettoye
    assert "payload" not in nettoye
    assert "sk-ABCDEF" not in nettoye
    assert "3f" + "a" * 62 not in nettoye
    assert "operateur@example.org" not in nettoye
    assert len(motifs) >= 5


@pytest.mark.req("REQ-OPS-074")
def test_dossier_de_preuves_scelle_par_sha256(tmp_path):
    faux = FauxExecuteur({"systemctl": "unite active"})
    manifeste = evidence.collecter_preuves(tmp_path, horodatage="2026-12-28T18:45:00+0100",
                                           executeur=faux)
    assert manifeste["nombre_fichiers"] == len(evidence.CONSTATS)
    for fichier in manifeste["fichiers"]:
        chemin = tmp_path / fichier["nom"]
        assert chemin.exists()
        assert hashlib.sha256(chemin.read_bytes()).hexdigest() == fichier["sha256"]
    assert (tmp_path / "MANIFESTE.json").exists()


# ── la classification est indépendante de mes déclarations ──────────────────────────────
@pytest.mark.req("REQ-EVO-001")
def test_ce_module_est_classe_categorie_d():
    resultat = classify_change(["clawbot_maint/passive_state.py"])
    assert resultat.category.name == "D"
    assert resultat.independent_validation_required is True
