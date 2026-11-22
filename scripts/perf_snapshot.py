#!/usr/bin/python3
"""Relevé de performance du robot : cadences C12, CPU, RAM, GPU (P15, REQ-PERF-002/003).

Lecture seule : le script s'abonne aux topics, lit /proc et tegrastats, et n'écrit qu'un
JSON. Il peut tourner dans le domaine 28 sans publier quoi que ce soit.

    scripts/perf_snapshot.py --duration 60 --output deploy/perf/2026-11-22_repos.json
    scripts/perf_snapshot.py --duration 60 --compare deploy/perf/reference_repos.json

`--compare` sort en code 1 dès qu'une cadence baisse de plus de 10 % ou qu'un objectif
O01 à O05 est dépassé, et nomme le topic ou l'objectif fautif.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]

# C12 : cadences de référence du cahier (seuil de régression : -10 %).
CADENCES_C12 = {
    "/scan": 10.1, "/imu/data_raw": 10.0, "/joint_states": 20.0, "/director/state": 5.0,
    "/cmd_vel_safe": 20.0, "/safety/state": 20.0, "/voltage": 10.0, "/odom": 10.0,
}
SEUIL_BAISSE = 0.10          # C12 : régression au-delà de -10 %
CPU_MAX_PCT = 100.0          # O04 : un cœur entier
RAM_MAX_MO = 1536.0          # O05 : 1,5 Go hors inférence

UNITES_ROBOT = (
    "ros2-driver-node", "clawbot-safety-arbitrator", "clawbot-ekf", "clawbot-lidar",
    "clawbot-skill-server", "clawbot-mission-executive", "clawbot-director",
    "clawbot-sentinel", "clawbot-health-monitor", "clawbot-slam", "clawbot-nav2",
    "clawbot-wrist-camera", "clawbot-yolo", "orbbec-camera", "ros2-llm-bridge-cpp",
)


# ── analyse pure (testée sans robot) ─────────────────────────────────────────────────
def analyser_tegrastats(lignes: list[str]) -> dict:
    """Extrait la moyenne et le maximum de GR3D_FREQ d'une sortie tegrastats."""
    valeurs = []
    for ligne in lignes:
        trouve = re.search(r"GR3D_FREQ\s+(\d+)%", ligne)
        if trouve:
            valeurs.append(float(trouve.group(1)))
    if not valeurs:
        return {"gr3d_moyen_pct": None, "gr3d_max_pct": None, "echantillons": 0}
    return {"gr3d_moyen_pct": sum(valeurs) / len(valeurs),
            "gr3d_max_pct": max(valeurs), "echantillons": len(valeurs)}


def analyser_proc_stat(contenu: str, horloge_hz: float = 100.0) -> dict:
    """Champs utiles de /proc/<pid>/stat : utime, stime, rss (pages)."""
    champs = contenu.rsplit(")", 1)[-1].split()
    return {"utime": int(champs[11]), "stime": int(champs[12]),
            "starttime": int(champs[19]), "rss_pages": int(champs[21]),
            "tique_s": 1.0 / horloge_hz}


def analyser_proc_status(contenu: str) -> dict:
    """RSS et pic de RSS depuis /proc/<pid>/status, en Mo."""
    resultat = {}
    for ligne in contenu.splitlines():
        for cle, champ in (("VmRSS", "rss_mo"), ("VmHWM", "pic_mo")):
            if ligne.startswith(cle + ":"):
                resultat[champ] = int(ligne.split()[1]) / 1024.0
    return resultat


def comparer(releve: dict, reference: dict) -> list[str]:
    """Liste des régressions ; vide si tout est conforme (REQ-PERF-003)."""
    problemes = []
    cadences_ref = reference.get("cadences", {})
    for topic, attendu in cadences_ref.items():
        mesure = releve.get("cadences", {}).get(topic)
        if mesure is None:
            problemes.append(f"{topic} : absent du relevé")
            continue
        if attendu and mesure < attendu * (1.0 - SEUIL_BAISSE):
            baisse = 100.0 * (1.0 - mesure / attendu)
            problemes.append(f"{topic} : {mesure:.2f} Hz contre {attendu:.2f} Hz (-{baisse:.1f} %)")
    cpu = releve.get("cpu_total_pct")
    if cpu is not None and cpu > CPU_MAX_PCT:
        problemes.append(f"O04 : {cpu:.1f} % CPU > {CPU_MAX_PCT:.0f} %")
    ram = releve.get("rss_total_mo")
    if ram is not None and ram > RAM_MAX_MO:
        problemes.append(f"O05 : {ram:.0f} Mo de RSS > {RAM_MAX_MO:.0f} Mo")
    return problemes


# ── mesure (robot vivant) ───────────────────────────────────────────────────────────
def pid_principal(unite: str) -> int:
    sortie = subprocess.run(["systemctl", "show", f"{unite}.service", "-p", "MainPID",
                             "--value"], capture_output=True, text=True)
    try:
        return int(sortie.stdout.strip() or 0)
    except ValueError:
        return 0


def mesurer_processus(duree_s: float, periode_s: float = 1.0) -> dict:
    pids = {u: pid_principal(u) for u in UNITES_ROBOT}
    pids = {u: p for u, p in pids.items() if p > 0}
    if not pids:
        return {"cpu_total_pct": None, "rss_total_mo": None, "processus": {}}
    premiers = {}
    for u, pid in pids.items():
        try:
            premiers[u] = analyser_proc_stat(Path(f"/proc/{pid}/stat").read_text())
        except OSError:
            premiers[u] = None
    time.sleep(max(1.0, duree_s))
    resultat, cpu_total, rss_total = {}, 0.0, 0.0
    for u, pid in pids.items():
        try:
            stat = analyser_proc_stat(Path(f"/proc/{pid}/stat").read_text())
            status = analyser_proc_status(Path(f"/proc/{pid}/status").read_text())
        except OSError:
            continue
        premier = premiers.get(u)
        cpu = 0.0
        if premier:
            ticks = (stat["utime"] + stat["stime"]) - (premier["utime"] + premier["stime"])
            cpu = 100.0 * ticks * stat["tique_s"] / max(duree_s, periode_s)
        rss = status.get("rss_mo", 0.0)
        resultat[u] = {"pid": pid, "cpu_pct": round(cpu, 1), "rss_mo": round(rss, 1)}
        cpu_total += cpu
        rss_total += rss
    return {"cpu_total_pct": round(cpu_total, 1), "rss_total_mo": round(rss_total, 1),
            "processus": resultat}


def mesurer_gpu(duree_s: float) -> dict:
    try:
        sortie = subprocess.run(["tegrastats", "--interval", "1000"], capture_output=True,
                                text=True, timeout=duree_s + 5)
        return analyser_tegrastats(sortie.stdout.splitlines())
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"gr3d_moyen_pct": None, "gr3d_max_pct": None, "erreur": str(exc)[:120]}


def mesurer_cadences(duree_s: float) -> dict:
    """Cadences sur les topics C12, abonnements bruts, aucune publication."""
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from rosidl_runtime_py.utilities import get_message

    rclpy.init()
    noeud = rclpy.create_node("perf_snapshot")
    compteurs: dict[str, int] = {t: 0 for t in CADENCES_C12}
    abonnements = []
    for topic in CADENCES_C12:
        for nom, types in noeud.get_topic_names_and_types():
            if nom == topic and types:
                msg_type = get_message(types[0])
                abonnements.append(noeud.create_subscription(
                    msg_type, topic, lambda _m, t=topic: compteurs.__setitem__(t, compteurs[t] + 1),
                    qos_profile_sensor_data))
                break
    debut = time.monotonic()
    while time.monotonic() - debut < duree_s:
        rclpy.spin_once(noeud, timeout_sec=0.1)
    ecoule = time.monotonic() - debut
    noeud.destroy_node()
    rclpy.shutdown()
    return {t: round(c / ecoule, 2) for t, c in compteurs.items() if c}


def main(argv=None) -> int:
    parseur = argparse.ArgumentParser(description="Relevé de performance du Clawbot X3")
    parseur.add_argument("--duration", type=float, default=60.0)
    parseur.add_argument("--output", type=Path, default=None)
    parseur.add_argument("--compare", type=Path, default=None)
    parseur.add_argument("--sans-ros", action="store_true",
                         help="ne mesure que CPU/RAM/GPU (pas d'abonnement)")
    arguments = parseur.parse_args(argv)

    releve = {"schema": "clawbot.perf/1",
              "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "duree_s": arguments.duration,
              "cadences_ref": CADENCES_C12}
    releve.update(mesurer_processus(arguments.duration))
    releve["gpu"] = mesurer_gpu(arguments.duration)
    releve["cadences"] = {} if arguments.sans_ros else mesurer_cadences(arguments.duration)

    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(json.dumps(releve, indent=2) + "\n", encoding="utf-8")
        print(f"relevé écrit : {arguments.output}")

    print(json.dumps({k: releve[k] for k in ("cpu_total_pct", "rss_total_mo", "gpu")},
                     ensure_ascii=False))
    print("cadences : " + ", ".join(f"{t} {v} Hz" for t, v in releve["cadences"].items()))

    if arguments.compare:
        reference = json.loads(arguments.compare.read_text(encoding="utf-8"))
        problemes = comparer(releve, reference)
        if problemes:
            print("RÉGRESSION :", file=sys.stderr)
            for probleme in problemes:
                print(f"  - {probleme}", file=sys.stderr)
            return 1
        print("comparaison conforme")
    return 0


if __name__ == "__main__":
    sys.exit(main())
