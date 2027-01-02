"""Logique pure de l'action `pick` (`saisir`, Étape 5, conforme à docs/conception/action-saisir.md).

Utilise `saisie.planifier()` et la chaîne gardée (`arm_controller` / `grip_controller` via
`arm_guard`), jamais de commande directe aux servos.

Règles :
  - Refus avant tout mouvement : `POSITION_PERIMEE`, `BASE_EN_MOUVEMENT`, `HORS_ATTEINTE`
    (ou motif exact de `saisie.planifier`), `INVALID_PARAMS`.
  - Annulation / arrêt d'urgence honorés à chaque étape ; la pince ne s'ouvre JAMAIS en l'air
    (retour à `pose_depart` pince fermée si annulé après fermeture/pendant levée).
  - `SUCCEEDED` UNIQUEMENT si `prise_confirmee()` rend `"tenu"` 2 s après la levée.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import saisie

VITESSE_BASE_MAX_MPS = 0.005
ATTENTE_CONFIRMATION_S = 2.0
BASE_Z_M = 0.076


@dataclass(frozen=True)
class ResultatSaisie:
    ok: bool
    canceled: bool
    code: str
    message: str
    verdict_prise: str = "inconnu"
    angle_servo6_deg: float | None = None
    etapes: tuple[dict, ...] = ()


def executer_saisie(
    *,
    point_base: tuple[float, float, float],
    largeur_m: float,
    sol_z_m: float,
    age_position_s: float,
    age_max_position_s: float,
    seuil_prise_deg: float,
    age_max_angle_s: float,
    vitesse_base_mps,
    lire_pose_bras_rad,
    lire_servo6,
    bouger_bras,
    bouger_pince,
    attendre,
    annule,
    arret_urgence,
    pince_ouverte_securite_rad: float = -1.0,
) -> ResultatSaisie:
    """Exécute la séquence complète de saisie par callbacks injectables (testable sans ROS).

    Callbacks :
      - `vitesse_base_mps() -> float` (norme vitesse linéaire/angulaire de la base)
      - `lire_pose_bras_rad() -> tuple[float, ...] | None` (5 axes courants au départ)
      - `lire_servo6() -> (angle_deg | None, age_s | None)`
      - `bouger_bras(q_5axes, duree_s) -> (ok, code, msg)` (via `arm_controller` / `arm_guard`)
      - `bouger_pince(q_grip, duree_s) -> (ok, code, msg)` (via `grip_controller` / `arm_guard`)
    """
    journal: list[dict] = []

    if age_position_s < 0.0 or age_position_s > age_max_position_s:
        return ResultatSaisie(False, False, "POSITION_PERIMEE",
                              f"position âgée de {age_position_s:.2f} s (> {age_max_position_s:.1f} s)")
    if vitesse_base_mps() > VITESSE_BASE_MAX_MPS:
        return ResultatSaisie(False, False, "BASE_EN_MOUVEMENT",
                              f"base en mouvement ({vitesse_base_mps():.3f} m/s > {VITESSE_BASE_MAX_MPS} m/s)")

    plan, motif = saisie.planifier(point_base, largeur_m, sol_z_m - BASE_Z_M)
    if plan is None:
        return ResultatSaisie(False, False, motif or "HORS_ATTEINTE",
                              f"point refusé par saisie.planifier : {motif}")

    pose_depart = lire_pose_bras_rad()
    pince_fermee_en_cours = False

    def _interruption() -> ResultatSaisie | None:
        if arret_urgence():
            return ResultatSaisie(False, False, "SAFETY_ESTOP",
                                  "arrêt d'urgence : bras arrêté, pince maintenue",
                                  etapes=tuple(journal))
        if annule():
            # Annulation : ne JAMAIS ouvrir la pince en l'air. Retour à la pose de départ
            # mesurée au début, pince fermée si la prise a déjà eu lieu.
            if pose_depart is not None:
                ok_r, code_r, msg_r = bouger_bras(pose_depart, 3.0)
                journal.append({"etape": "retour_transport_annulation", "pince_fermee": pince_fermee_en_cours,
                                "ok": ok_r, "code": code_r, "message": msg_r})
                if ok_r and pince_fermee_en_cours:
                    bouger_pince(pince_ouverte_securite_rad, 2.0)
                    journal.append({"etape": "ouverture_apres_pose", "ok": True})
            return ResultatSaisie(False, True, "CANCELED",
                                  "saisie annulée, retour au transport sûr",
                                  etapes=tuple(journal))
        return None

    etapes_mvt = (
        ("ouverture", lambda: bouger_pince(plan.pince_ouverte, 2.5), False),
        ("approche", lambda: bouger_bras(plan.approche, 3.0), False),
        ("descente", lambda: bouger_bras(plan.saisie, 3.0), False),
        ("fermeture", lambda: bouger_pince(plan.pince_serree, 3.0), True),
        ("levee", lambda: bouger_bras(plan.levee, 3.0), True),
    )

    for nom, action, apres_fermeture in etapes_mvt:
        if (inter := _interruption()) is not None:
            return inter
        if vitesse_base_mps() > VITESSE_BASE_MAX_MPS:
            return ResultatSaisie(False, False, "BASE_EN_MOUVEMENT",
                                  f"base en mouvement avant {nom}", etapes=tuple(journal))
        ok, code, msg = action()
        journal.append({"etape": nom, "ok": ok, "code": code, "message": msg})
        if nom == "fermeture" and ok:
            pince_fermee_en_cours = True
        if not ok:
            if arret_urgence():
                return ResultatSaisie(False, False, "SAFETY_ESTOP",
                                      f"arrêt d'urgence pendant {nom}", etapes=tuple(journal))
            if annule():
                return _interruption()
            return ResultatSaisie(False, False, code or "ARM_EXECUTION_FAILED",
                                  f"échec {nom} : {msg}", etapes=tuple(journal))

    # Maintien 2 s après levée, interruptible
    pas = 0.1
    nb_pas = int(round(ATTENTE_CONFIRMATION_S / pas))
    for _ in range(nb_pas):
        if (inter := _interruption()) is not None:
            return inter
        attendre(pas)

    angle_deg, age_s = lire_servo6()
    verdict = saisie.prise_confirmee(angle_deg, seuil_prise_deg, age_s, age_max_angle_s)
    journal.append({"etape": "confirmation", "angle_servo6_deg": angle_deg,
                    "age_s": age_s, "verdict": verdict})
    if verdict == "tenu":
        return ResultatSaisie(True, False, "",
                              f"prise confirmée (servo 6 = {angle_deg:.1f}° ≤ {seuil_prise_deg:.1f}°)",
                              verdict_prise=verdict, angle_servo6_deg=angle_deg,
                              etapes=tuple(journal))
    if verdict == "vide":
        return ResultatSaisie(False, False, "GRASP_NOT_CONFIRMED",
                              f"prise à vide détectée (servo 6 = {angle_deg:.1f}° > {seuil_prise_deg:.1f}°)",
                              verdict_prise=verdict, angle_servo6_deg=angle_deg,
                              etapes=tuple(journal))
    return ResultatSaisie(False, False, "SENSOR_STALE",
                          f"confirmation de prise impossible (angle={angle_deg}, age={age_s})",
                          verdict_prise=verdict, angle_servo6_deg=angle_deg,
                          etapes=tuple(journal))
