"""DEC-LAB-10 — vérification des effets : une consigne n'est pas un mouvement.

Contexte : en LAB-03, `move_relative` a renvoyé `outcome: 0` (SUCCEEDED) alors que la
base n'avait pas bougé, bloquée par l'arrêt protecteur de S1 sur obstacle. Le bilan
annonçait donc un déplacement inexistant. Ces tests figent le comportement attendu :
la réussite se prononce sur une mesure d'odométrie, jamais sur l'émission d'une
consigne.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clawbot_executive.deplacement import Deplacement, code_safety  # noqa: E402
from clawbot_executive.etats import Etats  # noqa: E402


# ── boucle de déplacement ────────────────────────────────────────────────────────
def test_arret_protecteur_pour_obstacle_est_un_refus_pas_un_silence():
    """S1 sur OBSTACLE_STOP doit produire un code, sinon le skill publie dans le vide."""
    assert code_safety("OBSTACLE_STOP", False) == "SAFETY_OBSTACLE"
    assert code_safety("PROTECTIVE_STOP", False) == "SAFETY_OBSTACLE"
    assert code_safety("SAFE_IDLE", False) == "SAFETY_NOT_ARMED"


def test_absence_de_progression_rend_un_echec_explicite():
    """Consigne émise, distance inchangée pendant 2 s : blocage, pas succès."""
    boucle = Deplacement(cible_m=0.5, max_speed=0.15, sans_progres_s=2.0)
    t = 100.0
    assert boucle.pas(0.0, None, t).termine is False
    t += 1.0
    assert boucle.pas(0.0, None, t).termine is False
    t += 1.1
    pas = boucle.pas(0.0, None, t)
    assert pas.termine is True
    assert pas.code == "NO_PROGRESS"
    assert pas.vitesse_mps == 0.0


def test_immobilisation_dans_la_resolution_declare_sur_la_mesure():
    """Cible 0,20 m, robot arrêté à 0,1794 m : ce n'est pas un blocage, c'est la résolution.

    Mesuré : le déficit d'une marche est additif et vaut 0,0196 m. Avec une tolérance de
    0,02 m, un déplacement latéral de 0,20 m s'arrête à 0,1794 m — 0,6 mm sous la
    tolérance — et l'ancienne boucle le déclarait « blocage : aucune progression » alors
    que la base avait fait exactement ce qu'elle sait faire.
    """
    boucle = Deplacement(cible_m=0.20, max_speed=0.20, sans_progres_s=2.0)
    t = 100.0
    assert boucle.pas(0.1794, None, t).termine is False
    t += 2.1
    pas = boucle.pas(0.1794, None, t)
    assert pas.termine is True
    assert pas.code is None, f"resolution mal appliquee : {pas.code}"
    assert pas.vitesse_mps == 0.0
    # progress est une fraction de la cible : 0,1794/0,20 = 0,897, pas 0,1794.
    assert 0.85 < pas.progress < 1.0, f"progression incoherente : {pas.progress}"


def test_immobilisation_hors_resolution_reste_un_blocage():
    """0,10 m parcourus sur 0,50 : là, c'est bien un blocage."""
    boucle = Deplacement(cible_m=0.50, max_speed=0.20, sans_progres_s=2.0)
    t = 100.0
    assert boucle.pas(0.10, None, t).termine is False
    t += 2.1
    pas = boucle.pas(0.10, None, t)
    assert pas.termine is True
    assert pas.code == "NO_PROGRESS"


def test_une_progression_reelle_efface_le_risque_de_faux_blocage():
    boucle = Deplacement(cible_m=0.5, max_speed=0.15, sans_progres_s=2.0)
    t = 0.0
    for i in range(1, 8):                      # 0,05 m par pas, toutes les 0,5 s
        t += 0.5
        pas = boucle.pas(0.05 * i, None, t)
        assert pas.code != "NO_PROGRESS"


def test_arrivee_reelle_sur_la_cible_est_un_succes():
    boucle = Deplacement(cible_m=0.5, max_speed=0.15, tolerance_m=0.02)
    pas = boucle.pas(0.49, None, 10.0)
    assert pas.termine and pas.code is None


# ── états : fraîcheur de la mesure ───────────────────────────────────────────────
def test_odometrie_datee_a_la_reception_pas_a_son_horodatage():
    """Une donnée ancienne ne devient pas valide parce qu'elle vient d'arriver."""
    etats = Etats()
    etats.maj_odom(1.0, 2.0, 0.0, maintenant=100.0)
    assert etats.age_odom(maintenant=100.0) == 0.0
    assert etats.age_odom(maintenant=105.0) == 5.0          # périmée au bout de 5 s
    assert etats.odom_recue is True


def test_odometrie_jamais_recue_n_a_pas_d_age():
    assert Etats().age_odom() is None


def test_angles_de_servo_ont_leur_propre_fraicheur():
    etats = Etats()
    etats.maj_servo_angles([90, 180, 90, 90, 90, 90], maintenant=50.0)
    assert etats.age_servo(maintenant=51.5) == 1.5
    # Six servos, un seul horodatage : la fraîcheur est celle du retour complet.
    assert len(etats.servo_angles) == 6


def test_la_cible_et_le_parcours_ne_se_confondent_pas():
    """Garde-fou de lecture : la classe garde la cible, la mesure reste externe."""
    boucle = Deplacement(cible_m=0.4, max_speed=0.1)
    boucle.pas(0.0, None, 1.0)
    assert math.isclose(boucle.cible, 0.4)


# ── état protecteur transitoire ──────────────────────────────────────────────────
def test_arret_protecteur_transitoire_est_vu_meme_si_l_etat_reste_arme():
    """S1 garde `state = ARMED_AUTONOMOUS` et publie le motif à part : le skill doit
    voir l'arrêt protecteur, sinon il publie dans le vide jusqu'au délai."""
    assert code_safety("ARMED_AUTONOMOUS", False, "OBSTACLE_STOP") == "SAFETY_OBSTACLE"
    assert code_safety("ARMED_AUTONOMOUS", False, None, "OBSTACLE_STOP") == "SAFETY_OBSTACLE"
    assert code_safety("ARMED_AUTONOMOUS", False, None, "OK") is None
    # Un état non autorisant n'est pas un silence : c'est un refus explicite.
    assert code_safety("SAFE_IDLE", False) == "SAFETY_NOT_ARMED"
    assert code_safety("UNKNOWN", False) == "SAFETY_NOT_ARMED"


def test_etats_lit_le_motif_protecteur():
    etats = Etats()
    etats.maj_safety('{"state": "ARMED_AUTONOMOUS", "estop_latched": false, '
                     '"protective_stop": "OBSTACLE_STOP", "reason": "OBSTACLE_STOP"}')
    assert etats.protective_stop == "OBSTACLE_STOP"
    assert code_safety(etats.safety_state, etats.estop_latched,
                       etats.protective_stop, etats.safety_reason) == "SAFETY_OBSTACLE"
    etats.maj_safety('{"state": "ARMED_AUTONOMOUS", "estop_latched": false, '
                     '"protective_stop": null, "reason": "OK"}')
    assert etats.protective_stop is None
