"""ERR-009 : la consigne doit rester proportionnelle et ne pas fuir sous le seuil mort."""
import sys
from pathlib import Path

import pytest

# Module maintenu (clawbot_base_driver) : c'est lui qui porte le contrat CB-014 et que
# base_driver importe. La copie de yahboomcar_bringup est une copie fournisseur restée
# en arrière (dette de style fournisseur, suivie séparément) : la tester ici donnerait
# une couverture illusoire du mauvais module.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "clawbot_base_driver" / "clawbot_base_driver"))

from cmd_scaling import MAX_LINEAR, RAMP_STEP, feedback, ramp_cmd, scale_cmd_vel, scale_linear  # noqa: E402


def test_command_is_proportional():
    assert scale_linear(0.2) == 0.2
    assert abs(scale_linear(0.1) - 0.1) < 1e-9
    assert abs(scale_linear(0.05) - 0.05) < 1e-9


def test_deadband_does_not_leak_motion():
    assert scale_cmd_vel(0.001, 0.0, 0.0)[0] == 0.0
    assert scale_cmd_vel(0.0, -0.001, 0.0)[1] == 0.0
    assert scale_cmd_vel(0.0, 0.0, 0.005)[2] == 0.0


def test_command_is_clamped_to_limits():
    assert scale_linear(10.0) == MAX_LINEAR
    assert scale_linear(-10.0) == -MAX_LINEAR


def test_nan_never_reaches_the_mcu():
    assert scale_cmd_vel(float("nan"), float("inf"), float("-inf")) == (0.0, 0.0, 0.0)


def test_lateral_axis_is_handled_like_forward():
    # base mecanum : vy est une vraie consigne, pas un bruit
    assert scale_cmd_vel(0.0, 0.1, 0.0)[1] == 0.1


def test_feedback_est_identite_par_defaut_car_type_2():
    """Contrat actuel : car_type=2 (X3 Plus, moteurs 520) -> retour de signe natif.

    Deux mesures successives, conservées toutes les deux :
    - 2026-11-11 : trame à car_type=1 alors que le châssis est un X3 Plus -> le STM32
      renvoyait un signe inversé (consigne +0,05 -> retour négatif). La cause était la
      trame, pas la convention.
    - après passage à car_type=2 dans la trame ET en EEPROM : échelon +0,05 -> retour
      positif, sans emballement.
    L'inversion n'est donc plus implicite : elle s'obtient en passant `sign=-1.0`.
    """
    assert feedback(-0.843) == -0.843
    assert feedback(0.745) == 0.745


def test_feedback_inverse_quand_le_signe_est_explicite():
    assert feedback(-0.843, sign=-1.0) > 0
    assert feedback(0.745, sign=-1.0) < 0
    with pytest.raises(ValueError):
        feedback(1.0, sign=0.0)


@pytest.mark.hardware
def test_signe_du_retour_verifie_sur_cales():
    """Preuve à refaire sur le robot : consigne +0,05 -> signe du retour encodeur.

    Marquée `hardware` : jamais exécutée automatiquement, jamais conclue depuis le
    laboratoire. Tant qu'elle n'a pas été rejouée sur le châssis, le signe reste un
    point ouvert côté matériel — pas un échec produit en CI.
    """
    assert feedback(-0.843) > 0


def test_feedback_survives_nan():
    assert feedback(float("nan")) == 0.0


def test_ramp_reaches_target_without_step():
    prev = (0.0, 0.0, 0.0)
    for _ in range(10):
        nxt = ramp_cmd(prev, (0.05, 0.0, 0.0))
        assert abs(nxt[0] - prev[0]) <= RAMP_STEP + 1e-9
        prev = nxt
    assert abs(prev[0] - 0.05) < 1e-9