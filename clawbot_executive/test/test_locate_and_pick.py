"""Tests unitaires sans Gazebo des actions `locate_object` et `pick` (Étape 5)."""
from __future__ import annotations

import math

from clawbot_executive.action_saisir import executer_saisie
from clawbot_executive.localisation_objet import executer_localisation

TRANSPORT = (0.0, math.pi / 2, -math.pi / 2, -math.pi / 2, 0.0)


# ── locate_object ────────────────────────────────────────────────────────────
def test_locate_object_ignore_detections_anterieures_a_depuis():
    t = [10.0]
    detections = [
        (9.5, (9.0, 9.0, 0.14)),   # antérieure à depuis=10.0 -> doit être ignorée
        (10.0, (8.0, 8.0, 0.14)),  # égale à depuis -> ignorée
        (10.1, (1.56, 0.00, 0.141)),
        (10.2, (1.562, 0.001, 0.140)),
        (10.3, (1.559, -0.001, 0.142)),
    ]
    res = executer_localisation(
        phrase="red ball",
        label="balle_rouge",
        nb_mesures=3,
        timeout_s=5.0,
        envoyer_vocabulaire=lambda lbl, phr, to: (True, 10.0, ""),
        lire_detections=lambda lbl, depuis: detections,
        attendre=lambda s: t.__setitem__(0, t[0] + s),
        annule=lambda: False,
        maintenant=lambda: t[0],
    )
    assert res.ok
    assert abs(res.point_odom[0] - 1.56) < 0.005
    assert res.mesures == 3


def test_locate_object_refus_vocabulaire_et_absent():
    t = [0.0]
    r1 = executer_localisation(
        phrase="red ball", label="c", nb_mesures=3, timeout_s=1.0,
        envoyer_vocabulaire=lambda l, p, to: (False, None, "refusé"),
        lire_detections=lambda l, d: [],
        attendre=lambda s: t.__setitem__(0, t[0] + s),
        annule=lambda: False, maintenant=lambda: t[0],
    )
    assert not r1.ok and r1.code == "VOCAB_REFUSED"

    r2 = executer_localisation(
        phrase="green ball", label="c", nb_mesures=3, timeout_s=0.3,
        envoyer_vocabulaire=lambda l, p, to: (True, 1.0, ""),
        lire_detections=lambda l, d: [(0.5, (1.0, 0.0, 0.1))],
        attendre=lambda s: t.__setitem__(0, t[0] + s),
        annule=lambda: False, maintenant=lambda: t[0],
    )
    assert not r2.ok and r2.code == "OBJECT_NOT_FOUND"


# ── pick ─────────────────────────────────────────────────────────────────────
def _pick_kwargs(**overrides):
    appels = []
    kw = dict(
        point_base=(0.33, 0.0, 0.141 - 0.076),
        largeur_m=0.04,
        sol_z_m=0.12,
        age_position_s=0.2,
        age_max_position_s=2.0,
        seuil_prise_deg=103.0,
        age_max_angle_s=1.5,
        vitesse_base_mps=lambda: 0.0,
        lire_pose_bras_rad=lambda: TRANSPORT,
        lire_servo6=lambda: (96.0, 0.1),
        bouger_bras=lambda q, d: (appels.append(("bras", q)), (True, "", "ok"))[1],
        bouger_pince=lambda q, d: (appels.append(("pince", q)), (True, "", "ok"))[1],
        attendre=lambda s: None,
        annule=lambda: False,
        arret_urgence=lambda: False,
    )
    kw.update(overrides)
    return kw, appels


def test_pick_nominal_confirme_par_servo6():
    kw, appels = _pick_kwargs()
    res = executer_saisie(**kw)
    assert res.ok and not res.canceled and res.verdict_prise == "tenu"
    assert [a[0] for a in appels] == ["pince", "bras", "bras", "pince", "bras"]


def test_pick_a_vide_echoue_grasp_not_confirmed():
    kw, _ = _pick_kwargs(lire_servo6=lambda: (109.0, 0.1))
    res = executer_saisie(**kw)
    assert not res.ok and res.code == "GRASP_NOT_CONFIRMED" and res.verdict_prise == "vide"


def test_pick_angle_absent_ou_perime_refuse():
    kw, _ = _pick_kwargs(lire_servo6=lambda: (None, None))
    res = executer_saisie(**kw)
    assert not res.ok and res.code == "SENSOR_STALE"


def test_pick_refus_avant_mouvement_position_perimee_base_en_mouvement_hors_atteinte():
    kw1, a1 = _pick_kwargs(age_position_s=5.0, age_max_position_s=2.0)
    assert executer_saisie(**kw1).code == "POSITION_PERIMEE" and not a1

    kw2, a2 = _pick_kwargs(vitesse_base_mps=lambda: 0.02)
    assert executer_saisie(**kw2).code == "BASE_EN_MOUVEMENT" and not a2

    kw3, a3 = _pick_kwargs(point_base=(0.90, 0.0, 0.10))
    assert executer_saisie(**kw3).code == "HORS_ATTEINTE" and not a3


def test_pick_annulation_pendant_levee_retourne_transport_pince_fermee():
    annule_flag = [False]
    appels = []

    def bouger_bras(q, d):
        appels.append(("bras", q))
        if len(appels) == 5:  # 5e appel = levée (après ouverture, approche, descente, fermeture)
            annule_flag[0] = True
        return True, "", "ok"

    def bouger_pince(q, d):
        appels.append(("pince", q))
        return True, "", "ok"

    kw, _ = _pick_kwargs(bouger_bras=bouger_bras, bouger_pince=bouger_pince,
                         annule=lambda: annule_flag[0])
    res = executer_saisie(**kw)
    assert not res.ok and res.canceled and res.code == "CANCELED"
    # L'ordre après fermeture : retour au transport AVANT ouverture de la pince
    assert appels[-2] == ("bras", TRANSPORT)
    assert appels[-1][0] == "pince"


def test_pick_estop_arrete_sans_ouvrir_pince():
    estop_flag = [False]
    appels = []

    def bouger_pince(q, d):
        appels.append(("pince", q))
        if len(appels) == 4:  # fermeture -> estop déclenché
            estop_flag[0] = True
        return True, "", "ok"

    def bouger_bras(q, d):
        appels.append(("bras", q))
        return True, "", "ok"

    kw, _ = _pick_kwargs(bouger_bras=bouger_bras, bouger_pince=bouger_pince,
                         arret_urgence=lambda: estop_flag[0])
    res = executer_saisie(**kw)
    assert not res.ok and res.code == "SAFETY_ESTOP"
    # Aucune ouverture après estop
    assert len(appels) == 4
