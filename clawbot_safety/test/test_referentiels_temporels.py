"""DEC-LAB-09 — référentiels temporels : le temps simulé ne se soustrait pas au nôtre.

Cas couverts :
  - un horodatage de capteur en temps simulé (Gazebo, quelques milliers de secondes)
    reçu alors que l'horloge du nœud est en temps système ne doit PAS être interprété
    comme un délai de transport de plusieurs décennies : la fraîcheur du capteur doit
    rester valide, sinon PBIT refuse d'armer et toute la pile est bloquée ;
  - un horodatage réellement en retard de quelques dizaines de millisecondes reste,
    lui, un délai de transport mesuré ;
  - une pause de simulation (le temps simulé s'arrête, les messages aussi) ne doit pas
    provoquer de reprise automatique : la fraîcheur se dégrade, l'autorité retombe en
    arrêt protecteur, et rien ne repart sans reprise explicite.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clawbot_safety.arbitrator import MAX_DELAI_PLAUSIBLE_S, Arbitrator  # noqa: E402
from clawbot_safety.safety_core import GlobalState  # noqa: E402


class _Horodatage:
    def __init__(self, sec: int, nanosec: int = 0):
        self.sec = sec
        self.nanosec = nanosec


class _Horloge:
    def __init__(self, ns: int):
        self._ns = ns

    def now(self):
        outer = self

        class _T:
            nanoseconds = outer._ns

        return _T()


def _arbitre(now_ns: int) -> Arbitrator:
    n = Arbitrator.__new__(Arbitrator)          # noyau sans rclpy : on teste la méthode
    n.get_clock = lambda: _Horloge(now_ns)      # type: ignore[assignment]
    n._horodatages_hors_referentiel = 0
    n.get_logger = lambda: type("L", (), {"warn": staticmethod(lambda *a, **k: None)})()
    return n


def test_horodatage_en_temps_simule_n_est_pas_un_delai_de_transport():
    """Gazebo à 2125 s face à une horloge système à 1,79e9 s : écart absurde -> 0."""
    n = _arbitre(1_798_000_000_000_000_000)
    delai = n._estimate_rx_delay(_Horodatage(2125, 0))
    assert delai == 0.0
    assert n._horodatages_hors_referentiel == 1


def test_delai_reel_de_quelques_millisecondes_reste_mesure():
    n = _arbitre(1_000_000_000_000)                       # 1000 s en ns
    stamp_ns = 1_000_000_000_000 - 30_000_000             # 30 ms plus tôt
    delai = n._estimate_rx_delay(_Horodatage(stamp_ns // 10**9, stamp_ns % 10**9))
    assert abs(delai - 0.030) < 1e-6


def test_seuil_de_plausibilite_est_bien_de_l_ordre_de_la_minute():
    """Garde-fou de conception : la constante reste dans un ordre de grandeur sain."""
    assert 1.0 <= MAX_DELAI_PLAUSIBLE_S <= 300.0


def test_pause_de_simulation_ne_reattribue_pas_les_anciennes_commandes():
    """Une discontinuité de simulation suspend ; elle ne relance jamais la mission."""
    from clawbot_safety.safety_core import SafetyAuthority

    a = SafetyAuthority(cmd_timeout_s=0.5, stale_s=2.0, operator_token="jeton-de-banc")
    a.complete_pbit(True)
    a.arm_operator("operator", "autonomous", "jeton-de-banc")

    t = 500.0
    a.update_deadman(True, t)
    a.submit_input("teleop", (0.2, 0.0, 0.0), t, deadman=True)
    d = a.step(now_mono=t, front_m=1.0, roll=0.0, pitch=0.0, servo2=90.0,
               voltage_v=11.9, age_scan_s=0.05, age_imu_s=0.05, age_voltage_s=0.05,
               arm_at_rest=True)
    assert d.cmd == (0.2, 0.0, 0.0)

    # Pause : l'horloge monotone continue d'avancer, plus aucune commande n'arrive.
    d = a.step(now_mono=t + 30.0, front_m=1.0, roll=0.0, pitch=0.0, servo2=90.0,
               voltage_v=11.9, age_scan_s=0.05, age_imu_s=0.05, age_voltage_s=0.05,
               arm_at_rest=True)
    assert d.cmd == (0.0, 0.0, 0.0)
    assert a.resume_required is True, "la mission ne reprend pas d'elle-même"
    assert a.global_state == GlobalState.SAFE_IDLE
