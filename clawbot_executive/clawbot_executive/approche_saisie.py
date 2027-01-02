"""Approche en cinq temps vers une balle mémorisée dans `odom` (Étape 4).

La caméra Astra ne mesure rien sous 1,15 m : on ne peut pas asservir la base en continu sur
la profondeur jusqu'à 33 cm. La stratégie mesure la balle à l'arrêt (10 échantillons),
mémorise sa médiane dans `odom`, puis approche en réutilisant les skills existants
(`navigate_to`, `rotate`, `move_relative`), tous filtrés par S1.

Module pur (aucun import ROS) : entièrement testable sans Gazebo par injection de dépendances.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

from . import saisie

#: Distance visée devant la balle pour la phase Nav2 (dans la zone utile Astra 1,15–1,8 m).
DISTANCE_OBSERVATION_M = 1.30
#: Nombre d'échantillons 3D pris à l'arrêt pour calculer la médiane dans `odom`.
NB_MESURES = 10
#: Écart maximal toléré entre les 10 mesures et leur médiane (15 mm).
DISPERSION_MAX_M = 0.015
#: Durée de validité de la position mémorisée dans `odom` pendant l'approche (60 s).
AGE_MAX_APPROCHE_S = 60.0
#: Distance cible de la balle dans `base_link` en fin d'approche (x = 0,33 ± 0,03 m, |y| ≤ 0,03 m).
CIBLE_X_M = 0.33
TOLERANCE_X_M = 0.03
TOLERANCE_Y_M = 0.03
#: Vitesse maximale de la seconde avance finale (`move_relative`).
VITESSE_FINALE_MPS = 0.10
#: Seuil de rotation minimale (rad) au-dessous duquel on évite un `rotate` inutile.
SEUIL_ROTATION_RAD = 0.03
#: Hauteur de `base_link` au-dessus du sol (modèle URDF).
BASE_Z_M = 0.076


@dataclass(frozen=True)
class ResultatApproche:
    ok: bool
    code: str
    message: str
    balle_odom: tuple[float, float, float] | None = None
    balle_base: tuple[float, float, float] | None = None
    etapes: tuple[dict, ...] = ()


def monde_vers_base(point_odom: tuple[float, float, float],
                    pose_base: tuple[float, float, float]) -> tuple[float, float, float]:
    """Convertit un point (x, y, z) du repère `odom` vers `base_link` (z relatif à base_link)."""
    bx, by, byaw = pose_base
    dx, dy = point_odom[0] - bx, point_odom[1] - by
    c, s = math.cos(byaw), math.sin(byaw)
    return (c * dx + s * dy, -s * dx + c * dy, point_odom[2] - BASE_Z_M)


def calculer_mediane(mesures: list[tuple[float, float, float]],
                     dispersion_max_m: float = DISPERSION_MAX_M
                     ) -> tuple[tuple[float, float, float] | None, float]:
    """Rend (médiane, dispersion_max_mesurée) ou (None, dispersion) si trop dispersé."""
    if len(mesures) < NB_MESURES:
        return None, float("inf")
    med = (
        statistics.median(p[0] for p in mesures),
        statistics.median(p[1] for p in mesures),
        statistics.median(p[2] for p in mesures),
    )
    ecart_max = max(math.dist(p, med) for p in mesures)
    if ecart_max > dispersion_max_m:
        return None, ecart_max
    return med, ecart_max


def pose_observation(balle_xy: tuple[float, float],
                     robot_xy: tuple[float, float],
                     distance_m: float = DISTANCE_OBSERVATION_M) -> tuple[float, float, float]:
    """Pose (x, y, yaw) située à `distance_m` devant la balle, orientée vers elle."""
    dx = balle_xy[0] - robot_xy[0]
    dy = balle_xy[1] - robot_xy[1]
    norme = math.hypot(dx, dy)
    if norme < 1e-6:
        return (balle_xy[0] - distance_m, balle_xy[1], 0.0)
    ux, uy = dx / norme, dy / norme
    return (balle_xy[0] - distance_m * ux, balle_xy[1] - distance_m * uy, math.atan2(uy, ux))


def normaliser_angle(rad: float) -> float:
    return math.atan2(math.sin(rad), math.cos(rad))


def executer_approche(
    *,
    naviguer,
    mesurer_balle,
    tourner,
    avancer,
    pose_base_odom,
    odom_valide,
    annule,
    maintenant,
    balle_initiale_map: tuple[float, float] | None = None,
    largeur_balle_m: float = 0.04,
    support_z_sol_m: float = 0.12,
    cible_x_m: float = CIBLE_X_M,
) -> ResultatApproche:
    """Enchaîne les cinq temps de l'approche.

    Callbacks attendus :
      - `naviguer(x, y, yaw) -> (ok, code, msg)` (Nav2 `navigate_to`)
      - `mesurer_balle(n) -> (list[(x, y, z)], t_mesure)` (10 positions dans `odom`)
      - `tourner(angle_rad) -> (ok, code, msg)` (`rotate`)
      - `avancer(dx_m, vitesse_mps) -> (ok, code, msg)` (`move_relative`)
      - `pose_base_odom() -> (x, y, yaw) | None`
      - `odom_valide() -> bool`
      - `annule() -> bool`
      - `maintenant() -> float`
    """
    journal: list[dict] = []

    def _verifier_etat(t_mesure: float | None = None) -> ResultatApproche | None:
        if annule():
            return ResultatApproche(False, "CANCELED", "approche annulée", etapes=tuple(journal))
        if not odom_valide():
            return ResultatApproche(False, "ODOM_LOST", "odométrie perdue pendant l'approche",
                                    etapes=tuple(journal))
        if t_mesure is not None and (maintenant() - t_mesure) > AGE_MAX_APPROCHE_S:
            return ResultatApproche(False, "POSITION_PERIMEE",
                                    f"position mémorisée > {AGE_MAX_APPROCHE_S:.0f} s",
                                    etapes=tuple(journal))
        return None

    # 1. Aller avec Nav2 à 1,30 m devant la balle, face à elle (si pose initiale fournie)
    if balle_initiale_map is not None:
        if (err := _verifier_etat()) is not None:
            return err
        pose0 = pose_base_odom()
        if pose0 is None:
            return ResultatApproche(False, "ODOM_LOST", "pose initiale indisponible")
        but = pose_observation(balle_initiale_map, (pose0[0], pose0[1]))
        ok, code, msg = naviguer(*but)
        journal.append({"etape": "nav_observation", "but": [round(v, 3) for v in but],
                        "ok": ok, "code": code, "message": msg})
        if not ok:
            return ResultatApproche(False, code or "NAV_FAILED", msg, etapes=tuple(journal))

    # 2. Base immobile : prendre 10 positions de la balle et garder la médiane dans `odom`
    if (err := _verifier_etat()) is not None:
        return err
    mesures, t_mesure = mesurer_balle(NB_MESURES)
    if not mesures:
        return ResultatApproche(False, "OBJECT_NOT_FOUND", "balle non vue lors de la mesure",
                                etapes=tuple(journal))
    balle_odom, dispersion = calculer_mediane(mesures)
    journal.append({"etape": "mesure_mediane", "nb": len(mesures),
                    "dispersion_m": round(dispersion, 4) if math.isfinite(dispersion) else None,
                    "balle_odom": [round(v, 4) for v in balle_odom] if balle_odom else None})
    if balle_odom is None:
        return ResultatApproche(False, "MESURES_DISPERSEES",
                                f"mesures insuffisantes ou dispersées ({dispersion:.4f} m)",
                                etapes=tuple(journal))

    # 3. Tourner vers la balle avec `rotate`, puis relire la pose
    if (err := _verifier_etat(t_mesure)) is not None:
        return err
    pose = pose_base_odom()
    if pose is None:
        return ResultatApproche(False, "ODOM_LOST", "pose base indisponible avant rotation",
                                balle_odom=balle_odom, etapes=tuple(journal))
    cap_cible = math.atan2(balle_odom[1] - pose[1], balle_odom[0] - pose[0])
    d_yaw = normaliser_angle(cap_cible - pose[2])
    if abs(d_yaw) > SEUIL_ROTATION_RAD:
        ok, code, msg = tourner(d_yaw)
        journal.append({"etape": "rotate_1", "angle_rad": round(d_yaw, 4),
                        "ok": ok, "code": code, "message": msg})
        if not ok:
            return ResultatApproche(False, code or "ROTATE_FAILED", msg,
                                    balle_odom=balle_odom, etapes=tuple(journal))
    pose = pose_base_odom()
    if pose is None:
        return ResultatApproche(False, "ODOM_LOST", "pose base indisponible après rotation",
                                balle_odom=balle_odom, etapes=tuple(journal))

    # 4. Avancer avec `move_relative` en deux fois, la seconde à 0,10 m/s au plus
    for passe in (1, 2):
        if (err := _verifier_etat(t_mesure)) is not None:
            return ResultatApproche(False, err.code, err.message,
                                    balle_odom=balle_odom, etapes=tuple(journal))
        pose = pose_base_odom()
        if pose is None:
            return ResultatApproche(False, "ODOM_LOST", "pose base indisponible avant avance",
                                    balle_odom=balle_odom, etapes=tuple(journal))
        # Réalignement fin si nécessaire avant l'avance
        cap_cible = math.atan2(balle_odom[1] - pose[1], balle_odom[0] - pose[0])
        d_yaw = normaliser_angle(cap_cible - pose[2])
        if abs(d_yaw) > SEUIL_ROTATION_RAD:
            ok, code, msg = tourner(d_yaw)
            journal.append({"etape": f"rotate_ajust_{passe}", "angle_rad": round(d_yaw, 4),
                            "ok": ok, "code": code, "message": msg})
            if not ok:
                return ResultatApproche(False, code or "ROTATE_FAILED", msg,
                                        balle_odom=balle_odom, etapes=tuple(journal))
            pose = pose_base_odom()
            if pose is None:
                return ResultatApproche(False, "ODOM_LOST", "pose base indisponible",
                                        balle_odom=balle_odom, etapes=tuple(journal))

        rel = monde_vers_base(balle_odom, pose)
        restant = rel[0] - cible_x_m
        if restant <= 0.01:
            break
        if passe == 1:
            # Première avance : couvre ~75 % de la distance restante (laisse ~0,15-0,25 m pour la finale)
            pas = max(0.0, restant - 0.18) if restant > 0.22 else restant * 0.6
            vitesse = 0.15
        else:
            pas = restant
            vitesse = VITESSE_FINALE_MPS
        if pas > 0.01:
            ok, code, msg = avancer(pas, vitesse)
            journal.append({"etape": f"move_{passe}", "dx_m": round(pas, 4),
                            "vitesse_mps": vitesse, "ok": ok, "code": code, "message": msg})
            if not ok:
                return ResultatApproche(False, code or "MOVE_FAILED", msg,
                                        balle_odom=balle_odom, etapes=tuple(journal))

    # 5. Vérifier par TF : balle à x = 0,33 ± 0,03 m, |y| ≤ 0,03 m, et `saisie.planifier()` accepte
    if (err := _verifier_etat(t_mesure)) is not None:
        return ResultatApproche(False, err.code, err.message,
                                balle_odom=balle_odom, etapes=tuple(journal))
    pose = pose_base_odom()
    if pose is None:
        return ResultatApproche(False, "ODOM_LOST", "pose base indisponible à l'arrivée",
                                balle_odom=balle_odom, etapes=tuple(journal))
    balle_base = monde_vers_base(balle_odom, pose)
    if (abs(balle_base[0] - cible_x_m) > TOLERANCE_X_M
            or abs(balle_base[1]) > TOLERANCE_Y_M):
        return ResultatApproche(
            False, "APPROCHE_HORS_ZONE",
            f"balle en base_link ({balle_base[0]:.3f}, {balle_base[1]:.3f}) hors cible "
            f"({cible_x_m:.2f}±{TOLERANCE_X_M:.2f}, ±{TOLERANCE_Y_M:.2f})",
            balle_odom=balle_odom, balle_base=balle_base, etapes=tuple(journal))

    plan, motif = saisie.planifier(balle_base, largeur_balle_m, support_z_sol_m - BASE_Z_M)
    if plan is None:
        return ResultatApproche(False, motif or "HORS_ATTEINTE",
                                f"saisie.planifier() refuse le point : {motif}",
                                balle_odom=balle_odom, balle_base=balle_base,
                                etapes=tuple(journal))
    return ResultatApproche(True, "", "approche conforme",
                            balle_odom=balle_odom, balle_base=balle_base, etapes=tuple(journal))
