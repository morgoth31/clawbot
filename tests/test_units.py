"""Forme des fichiers d'unité systemd du robot (P02).

REQ-OPS-010 : politique de redémarrage et d'arrêt normalisée.
REQ-OPS-012 : la documentation n'écoute que sur la boucle locale.
REQ-OPS-013 : aucune commande de masse (pkill, killall, pgrep -f).

Le test lit les fichiers du dépôt, jamais /etc : les unités de
/etc/systemd/system sont des liens vers `services/` ou `systemd/`.
"""
from __future__ import annotations

import configparser
from pathlib import Path

import yaml

import pytest

REPO = Path(__file__).resolve().parents[1]

# Les unités du robot qui suivent la politique P02 (RestartSec=2, TimeoutStopSec=10).
# Exceptions assumées, chacune avec sa raison : `clawbot-skill-server` et
# `clawbot-capability-manager` (KillSignal=SIGINT, 3 s / 15 s pour laisser le nœud
# rendre la main), `clawbot-mission-executive` (3/15), `clawbot-move-group` (5/15,
# MoveIt), `clawbot-nav2` (10/30, Nav2), `clawbot-arm-controller`, `clawbot-joy-teleop`
# et `clawbot-lidar` (5 s avant relance, matériel).
UNITES_ACTIVES = [
    "clawbot-director.service",
    "clawbot-ekf.service",
    "clawbot-health-monitor.service",
    "clawbot-safety-arbitrator.service",
    "clawbot-sentinel.service",
    "clawbot-slam.service",
    "clawbot-wrist-camera.service",
    "clawbot-yolo.service",
    "orbbec-camera.service",
    "ros2-driver-node.service",
    "ros2-hardware-service.service",
    "ros2-llm-bridge-cpp.service",
]

# Unités à la demande ou hors cible : décrites dans le dépôt, politiques propres.
UNITES_A_LA_DEMANDE = [
    "clawbot-arm-controller.service",
    "clawbot-capability-manager.service",
    "clawbot-joy-teleop.service",
    "clawbot-mission-executive.service",
    "clawbot-move-group.service",
    "clawbot-nav2.service",
    "clawbot-skill-server.service",
    "clawbot-lidar.service",
]

# Deux unités actives dont /etc porte encore une copie et non un lien : le dépôt doit tout
# de même les décrire (la bascule est une écriture dans /etc).
UNITES_HORS_LIEN = [
    "clawbot-description.service",
    "yahboom_oled.service",
]

# Unités à la demande et hors lien, vérifiées avec les autres.
UNITES_ROBOT = UNITES_ACTIVES + UNITES_HORS_LIEN + UNITES_A_LA_DEMANDE

# Decision operateur du 2026-11-22 (P14b) : aucune exception. Les huit unites qui
# portaient des valeurs propres (Nav2, MoveIt, skill-server...) sont alignees, et la
# politique attendue se lit dans requirements/OPS.yaml, jamais dans une copie du test.
UNITES_POLITIQUE = UNITES_ROBOT

def _politique() -> dict:
    """Valeurs attendues, lues dans requirements/OPS.yaml (REQ-OPS-010)."""
    document = yaml.safe_load((REPO / "requirements" / "OPS.yaml").read_text(encoding="utf-8"))
    for exigence in document["requirements"]:
        if exigence["id"] == "REQ-OPS-010":
            return exigence["unit_policy"]
    raise AssertionError("REQ-OPS-010 absente de requirements/OPS.yaml")


POLITIQUE = _politique()


def _chemin(nom: str) -> Path:
    for dossier in ("services", "systemd"):
        candidat = REPO / dossier / nom
        if candidat.is_file():
            return candidat
    raise FileNotFoundError(f"{nom} introuvable dans services/ ou systemd/")


def _lire(nom: str) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(strict=False, interpolation=None)
    with _chemin(nom).open(encoding="utf-8") as flux:
        cp.read_file(flux)
    return cp


# ── REQ-OPS-010 ──────────────────────────────────────────────────────────────

@pytest.mark.req("REQ-OPS-010")
@pytest.mark.parametrize("nom", UNITES_POLITIQUE, ids=UNITES_POLITIQUE)
def test_politique_de_redemarrage_normalisee(nom):
    """Redémarrage sur panne avec délai, et arrêt borné."""
    cp = _lire(nom)
    attendu = {
        ("Unit", "StartLimitIntervalSec"): str(POLITIQUE["start_limit_interval_sec"]),
        ("Unit", "StartLimitBurst"): str(POLITIQUE["start_limit_burst"]),
        ("Service", "Restart"): POLITIQUE["restart"],
        ("Service", "RestartSec"): str(POLITIQUE["restart_sec"]),
        ("Service", "TimeoutStopSec"): str(POLITIQUE["timeout_stop_sec"]),
    }
    for (section, cle), valeur in attendu.items():
        lue = cp.get(section, cle, fallback=None)
        assert lue == valeur, (
            f"{nom} : {cle}={valeur} attendu (REQ-OPS-010), lu {lue}")


# ── REQ-OPS-012 ──────────────────────────────────────────────────────────────

@pytest.mark.req("REQ-OPS-012")
def test_documentation_ecoute_en_local():
    """mkdocs ne doit pas être joignable depuis le réseau."""
    cp = _lire("clawbot-docs.service")
    exec_start = cp.get("Service", "ExecStart")

    # P14 (Q12) : `mkdocs build` puis service statique, lié à la boucle locale.
    assert "mkdocs build" in exec_start, f"construction absente : {exec_start!r}"
    assert "--bind 127.0.0.1" in exec_start, f"liaison locale absente : {exec_start!r}"
    assert "0.0.0.0" not in exec_start, f"écoute réseau encore présente : {exec_start!r}"


# ── REQ-OPS-013 ──────────────────────────────────────────────────────────────

FICHIERS_UNITE = sorted(
    [*(REPO / "services").glob("*.service"), *(REPO / "systemd").glob("*.service")]
)


@pytest.mark.req("REQ-OPS-013")
@pytest.mark.parametrize("fichier", FICHIERS_UNITE, ids=[f.name for f in FICHIERS_UNITE])
def test_aucune_commande_de_masse(fichier):
    """systemd est le seul contrôleur de processus autorisé."""
    texte = fichier.read_text(encoding="utf-8")
    for interdit in ("pkill", "killall", "pgrep -f"):
        assert interdit not in texte, f"{fichier.name} contient {interdit!r}"


# ── C03 : dépendances et dossier d'état ──────────────────────────────────────

@pytest.mark.req("REQ-EXEC-020")
def test_l_executif_de_mission_ne_depend_pas_du_serveur_de_skills():
    """Un plantage du serveur de skills ne doit pas arrêter l'exécutif de mission."""
    cp = _lire("clawbot-mission-executive.service")
    for cle in ("Requires", "BindsTo", "PartOf"):
        valeur = cp.get("Unit", cle, fallback="")
        assert "clawbot-skill-server" not in valeur, (
            f"{cle}= cite le serveur de skills ({valeur}) : un arrêt du serveur "
            "arrêterait l'exécutif et rien ne le relancerait")
    assert "clawbot-skill-server" in cp.get("Unit", "Wants", fallback=""), (
        "Wants= doit conserver l'ordonnancement sans propager l'arrêt")
    assert "clawbot-skill-server" in cp.get("Unit", "After", fallback="")


@pytest.mark.req("REQ-EXEC-022")
@pytest.mark.parametrize("nom", [
    "clawbot-skill-server.service",
    "clawbot-mission-executive.service",
    "clawbot-yolo.service",
])
def test_les_unites_qui_ecrivent_dans_var_lib_declarent_leur_etat(nom):
    """StateDirectory crée le dossier ; ReadWritePaths le supposait déjà présent."""
    chemin = _chemin(nom)
    texte = chemin.read_text(encoding="utf-8")
    assert "/var/lib/clawbot" in texte, f"{nom} doit citer /var/lib/clawbot"
    cp = _lire(nom)
    assert cp.get("Service", "StateDirectory", fallback=None) == "clawbot", (
        f"{nom} : StateDirectory=clawbot attendu")
    chemins = cp.get("Service", "ReadWritePaths", fallback="").strip()
    assert chemins == "", (
        f"{nom} : ReadWritePaths={chemins} fait doublon avec StateDirectory et fait "
        "échouer le démarrage avant la création du dossier (226/NAMESPACE)")
