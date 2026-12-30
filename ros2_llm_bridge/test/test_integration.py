# Copyright 2026 Clawbot
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
Démarrage réel du nœud du pont, sans robot ni service matériel.

Ce fichier remplace un test écrit pour `launch_testing` qui ne pouvait pas s'exécuter :
colcon collecte les paquets Python avec pytest, et un fichier `launch_testing` lancé ainsi
échoue toujours (« Launch stopped before the active tests finished »), quel que soit
l'état du code. Il était censé être masqué par un `xfail(strict=True)`, mais pytest
n'applique pas les marqueurs de module à l'élément de module créé par le greffon
launch_testing : le test échouait donc réellement, à chaque exécution.

Celui-ci vérifie ce qui est vérifiable hors robot : le nœud se construit, il porte son nom
et il expose son éditeur de vitesse. Le comportement réseau du pont n'est pas couvert ici ;
il exige le service matériel, absent de la sandbox.
"""
import pytest
import rclpy

from ros2_llm_bridge.bridge_node import BridgeNode


@pytest.fixture
def noeud():
    """Construit le nœud, puis le détruit proprement."""
    rclpy.init()
    noeud = BridgeNode()
    try:
        yield noeud
    finally:
        noeud.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


@pytest.mark.integration
def test_noeud_demarre(noeud):
    """Le nœud démarre et porte le nom attendu par le reste de la chaîne."""
    assert noeud.get_name() == "llm_bridge_node"


@pytest.mark.integration
def test_editeur_cmd_vel(noeud):
    """La sortie de vitesse existe et vise cmd_vel, jamais une interface matérielle."""
    assert noeud.cmd_vel_pub is not None
    assert noeud.cmd_vel_pub.topic_name.rstrip("/").endswith("cmd_vel")


@pytest.mark.integration
def test_client_materiel_paresseux(noeud):
    """Le client du service matériel ne se connecte pas à la construction."""
    assert noeud._hw is not None
    assert noeud._hw.is_closed is False
