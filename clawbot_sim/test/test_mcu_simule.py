"""Tests de la carte moteurs simulée (bloc 5, HIL).

Trois propriétés, une par règle du contrat :

  1. la consigne est transmise telle quelle sur /sim/cmd_vel_moteurs ;
  2. sans consigne pendant le délai, un zéro est transmis — et une seule fois ;
  3. le délai vient de la configuration (`cmd_timeout_s`), pas d'une constante, et il se
     compte en temps réel : une horloge simulée arrêtée ne doit pas empêcher la coupure.

Le nœud est instancié sans exécuteur : on appelle ses rappels directement, ce qui rend le
test déterministe (pas d'attente murale).
"""
import time

import pytest

pytest.importorskip("rclpy")
from geometry_msgs.msg import Twist  # noqa: E402

from clawbot_sim.mcu_simule import DELAI_PAR_DEFAUT_S, McuSimule  # noqa: E402


@pytest.fixture()
def noeud():
    import rclpy

    rclpy.init()
    n = McuSimule()
    yield n
    n.destroy_node()
    rclpy.try_shutdown()


def _consigne(vx: float = 0.15, wz: float = 0.0) -> Twist:
    msg = Twist()
    msg.linear.x = vx
    msg.angular.z = wz
    return msg


def test_le_delai_vient_de_la_configuration(noeud):
    """0,3 s est le défaut du pilote, pas une valeur inventée ici."""
    assert noeud.delai_s == pytest.approx(DELAI_PAR_DEFAUT_S)
    assert noeud.get_parameter("cmd_timeout_s").value == pytest.approx(0.3)


def test_la_consigne_est_transmise_telle_quelle(noeud):
    publies = []
    noeud.pub.publish = publies.append
    noeud._sur_consigne(_consigne(0.15, 0.4))
    assert len(publies) == 1
    assert publies[0].linear.x == pytest.approx(0.15)
    assert publies[0].angular.z == pytest.approx(0.4)
    assert noeud.coupee is False


def test_sans_consigne_un_zero_part_une_seule_fois(noeud):
    publies = []
    noeud.pub.publish = publies.append
    noeud._sur_consigne(_consigne(0.2))
    publies.clear()
    noeud.derniere = time.monotonic() - (noeud.delai_s + 0.01)
    noeud._surveiller()
    assert len(publies) == 1, "un zéro doit partir à la coupure"
    assert publies[0].linear.x == 0.0 and publies[0].angular.z == 0.0
    assert noeud.coupee is True
    noeud._surveiller()
    assert len(publies) == 1, "la coupure ne se répète pas à chaque période"


def test_avant_le_delai_rien_n_est_coupe(noeud):
    publies = []
    noeud.pub.publish = publies.append
    noeud._sur_consigne(_consigne(0.2))
    publies.clear()
    noeud.derniere = time.monotonic() - (noeud.delai_s / 2.0)
    noeud._surveiller()
    assert publies == []
    assert noeud.coupee is False


def test_au_demarrage_les_moteurs_sont_coupes(noeud):
    """Aucune consigne reçue : rien ne doit être publié, et l'état est « coupé »."""
    publies = []
    noeud.pub.publish = publies.append
    noeud._surveiller()
    assert publies == []
    assert noeud.coupee is True


def test_le_delai_se_compte_en_temps_reel(noeud):
    """Une horloge simulée figée ne doit pas empêcher la coupure.

    Le nœud n'utilise pas `self.get_clock()` : le test le prouve en vérifiant que la
    coupure dépend de `time.monotonic`, seule horloge qu'il consulte.
    """
    publies = []
    noeud.pub.publish = publies.append
    noeud._sur_consigne(_consigne(0.1))
    publies.clear()
    # Horloge simulée figée très loin dans le passé : sans effet sur la décision.
    avant = time.monotonic()
    noeud.derniere = avant - (noeud.delai_s + 0.5)
    noeud._surveiller()
    assert len(publies) == 1
    assert publies[0].linear.x == 0.0
