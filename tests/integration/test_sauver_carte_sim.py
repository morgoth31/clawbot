"""Sauvegarde de bout en bout en domaine 99 : carte simulee, service et fichiers reels.

Le service `/slam_toolbox/serialize_map` est factice et ecrit deux fichiers temoins ; la
grille vient d'un editeur `/map` TRANSIENT_LOCAL et l'export passe par le vrai
`nav2_map_server/map_saver_cli`. Le domaine 28 n'est jamais touche.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

if os.environ.get("ROS_DOMAIN_ID") != "99":
    pytest.skip("test d'integration : domaine 99 requis", allow_module_level=True)

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / "scripts"))

import rclpy  # noqa: E402
import sauver_carte  # noqa: E402
from nav_msgs.msg import OccupancyGrid  # noqa: E402
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from rclpy.node import Node  # noqa: E402
from rclpy.qos import (DurabilityPolicy, HistoryPolicy, QoSProfile,  # noqa: E402
                       ReliabilityPolicy)
from slam_toolbox.srv import SerializePoseGraph  # noqa: E402


class FauxMonde(Node):
    """Publie une petite grille et repond a serialize_map en ecrivant deux fichiers."""

    def __init__(self) -> None:
        super().__init__("faux_monde_p15")
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL,
                         history=HistoryPolicy.KEEP_LAST)
        self.publisher = self.create_publisher(OccupancyGrid, "/map", qos)
        self.create_service(SerializePoseGraph, "/slam_toolbox/serialize_map",
                            self._serialiser)
        self.grille = self._grille()
        self.create_timer(0.2, self._publier)

    @staticmethod
    def _grille() -> OccupancyGrid:
        largeur = hauteur = 6
        donnees = [-1] * (largeur * hauteur)
        for ligne in range(1, 5):
            for colonne in range(1, 5):
                donnees[ligne * largeur + colonne] = 0
        for ligne, colonne in ((1, 1), (1, 2), (2, 1), (2, 2), (4, 4)):
            donnees[ligne * largeur + colonne] = 100
        message = OccupancyGrid()
        message.info.width = largeur
        message.info.height = hauteur
        message.info.resolution = 0.05
        message.info.origin.position.x = 0.0
        message.info.origin.position.y = 0.0
        message.data = donnees
        return message

    def _publier(self) -> None:
        self.publisher.publish(self.grille)

    def _serialiser(self, requete, reponse):
        Path(requete.filename + ".posegraph").write_bytes(b"faux graphe")
        Path(requete.filename + ".data").write_bytes(b"fausses donnees")
        reponse.result = 0
        return reponse


@pytest.mark.integration
@pytest.mark.req("REQ-OPS-060")
def test_une_carte_simulee_est_sauvee_et_verifiee(tmp_path):
    reference = {
        "largeur": 6, "hauteur": 6, "resolution": 0.05, "origin": [0.0, 0.0],
        "connues": 16, "libres": 11, "occupees": 5, "isolees": 1,
    }
    attendu = tmp_path / "attendu.json"
    attendu.write_text(json.dumps(reference), encoding="utf-8")

    rclpy.init()
    monde = FauxMonde()
    executeur = SingleThreadedExecutor()
    executeur.add_node(monde)
    fil = threading.Thread(target=executeur.spin, daemon=True)
    fil.start()
    time.sleep(2.0)  # decouverte DDS avant de lancer l'outil

    try:
        resultat = subprocess.run(
            [sys.executable, str(RACINE / "scripts" / "sauver_carte.py"),
             "--nom", "simule", "--dossier", str(tmp_path / "maps"),
             "--stockage", str(tmp_path / "var" / "maps"),
             "--attendu", str(attendu),
             "--pose-map", "0,0,0", "--pose-odom", "0,0,0"],
            capture_output=True, text=True, timeout=120,
            env=dict(os.environ, ROS_DOMAIN_ID="99"),
        )
    finally:
        executeur.shutdown()
        monde.destroy_node()
        rclpy.shutdown()

    assert resultat.returncode == 0, resultat.stderr
    dossier = tmp_path / "var" / "maps" / "simule"
    for nom in ("map.pgm", "map.yaml", "map.posegraph", "map.data", "meta.json"):
        assert (dossier / nom).is_file(), nom
    assert (tmp_path / "maps" / "simule.pgm").is_file()
    assert (tmp_path / "maps" / "simule.yaml").is_file()
    assert not (tmp_path / "maps" / "simule.posegraph").exists()
    obtenu = sauver_carte.metriques(dossier / "map.pgm", dossier / "map.yaml")
    assert obtenu == reference
    meta = json.loads((dossier / "meta.json").read_text(encoding="utf-8"))
    assert meta["poses"]["map_base_link"] == [0.0, 0.0, 0.0]
    assert meta["poses"]["odom_base_link"] == [0.0, 0.0, 0.0]
