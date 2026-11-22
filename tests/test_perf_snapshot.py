"""REQ-PERF-002/003 — perf_snapshot : analyse pure et comparateur.

Les tests portent sur des sorties enregistrées (`tegrastats`, `/proc/<pid>/stat`), pas sur
le robot : le script doit rester vérifiable hors domaine 28.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("perf_snapshot", RACINE / "scripts" / "perf_snapshot.py")
perf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(perf)


# ── REQ-PERF-002 : analyse des sorties ───────────────────────────────────────────────
@pytest.mark.req("REQ-PERF-002")
def test_tegrastats_donne_moyenne_et_maximum_gr3d():
    lignes = [
        "RAM 3456/7620MB GR3D_FREQ 12% cpu@1.4GHz",
        "RAM 3456/7620MB GR3D_FREQ 40% cpu@1.4GHz",
        "RAM 3456/7620MB GR3D_FREQ 8% cpu@1.4GHz",
    ]
    resultat = perf.analyser_tegrastats(lignes)
    assert resultat["echantillons"] == 3
    assert resultat["gr3d_max_pct"] == 40.0
    assert resultat["gr3d_moyen_pct"] == pytest.approx(20.0)


@pytest.mark.req("REQ-PERF-002")
def test_tegrastats_sans_gr3d_ne_leve_pas():
    resultat = perf.analyser_tegrastats(["RAM 1/2MB", ""])
    assert resultat == {"gr3d_moyen_pct": None, "gr3d_max_pct": None, "echantillons": 0}


@pytest.mark.req("REQ-PERF-002")
def test_proc_stat_et_status_donnent_cpu_et_rss():
    # Format réel : le nom du processus peut contenir des espaces et des parenthèses.
    contenu = "1234 (ros2 launch) S 1 1234 1234 0 -1 4194304 100 0 0 0 250 150 0 0 20 0 1 0 999 0 5120"
    stat = perf.analyser_proc_stat(contenu)
    assert stat["utime"] == 250 and stat["stime"] == 150
    assert stat["rss_pages"] == 5120
    status = "Name:\tros2\nVmRSS:\t  204800 kB\nVmHWM:\t  307200 kB\n"
    valeurs = perf.analyser_proc_status(status)
    assert valeurs["rss_mo"] == pytest.approx(200.0)
    assert valeurs["pic_mo"] == pytest.approx(300.0)


# ── REQ-PERF-003 : comparateur ───────────────────────────────────────────────────────
REFERENCE = {
    "cadences": {"/scan": 10.0, "/odom": 10.0, "/cmd_vel_safe": 20.0},
    "cpu_total_pct": 80.0, "rss_total_mo": 900.0,
}


@pytest.mark.req("REQ-PERF-003")
def test_un_releve_conforme_ne_signale_rien():
    releve = {"cadences": {"/scan": 10.05, "/odom": 9.9, "/cmd_vel_safe": 19.8},
              "cpu_total_pct": 78.0, "rss_total_mo": 880.0}
    assert perf.comparer(releve, REFERENCE) == []


@pytest.mark.req("REQ-PERF-003")
def test_une_baisse_de_15_pourcent_est_refusee_et_nommee():
    releve = {"cadences": {"/scan": 8.5, "/odom": 10.0, "/cmd_vel_safe": 20.0},
              "cpu_total_pct": 70.0, "rss_total_mo": 800.0}
    problemes = perf.comparer(releve, REFERENCE)
    assert len(problemes) == 1
    assert "/scan" in problemes[0] and "-15" in problemes[0]


@pytest.mark.req("REQ-PERF-003")
def test_un_objectif_depasse_est_nomme():
    releve = {"cadences": {"/scan": 10.0, "/odom": 10.0, "/cmd_vel_safe": 20.0},
              "cpu_total_pct": 140.0, "rss_total_mo": 1600.0}
    problemes = perf.comparer(releve, REFERENCE)
    assert any("O04" in p for p in problemes), problemes
    assert any("O05" in p for p in problemes), problemes


@pytest.mark.req("REQ-PERF-003")
def test_un_topic_absent_du_releve_est_signale():
    releve = {"cadences": {"/scan": 10.0}, "cpu_total_pct": 10.0, "rss_total_mo": 100.0}
    problemes = perf.comparer(releve, REFERENCE)
    assert any("/odom" in p and "absent" in p for p in problemes)


@pytest.mark.req("REQ-PERF-002")
def test_le_json_du_releve_porte_les_cadences_de_reference(tmp_path):
    sortie = tmp_path / "releve.json"
    code = perf.main(["--duration", "0", "--sans-ros", "--output", str(sortie)])
    assert code == 0
    document = json.loads(sortie.read_text(encoding="utf-8"))
    assert document["schema"] == "clawbot.perf/1"
    assert set(document["cadences_ref"]) == set(perf.CADENCES_C12)
    assert "date" in document and "duree_s" in document
