"""Angles de servo équivalents, dérivés des articulations MESURÉES dans Gazebo.

Ce sont des degrés simulés, pas une calibration ni une lecture du MCU.
Aucun état mémorisé : un échantillon incomplet ne peut pas devenir une pose valide.
"""
from __future__ import annotations

import math
from pathlib import Path

import yaml

from clawbot_arm_controller.servo_mapping import specs_from_parameters


def charger_specs(chemin):
    params = yaml.safe_load(Path(chemin).read_text(encoding="utf-8"))[
        "arm_trajectory_server"]["ros__parameters"]
    specs = []
    for prefixe in ("arm", "grip"):
        specs.extend(specs_from_parameters(
            params[f"{prefixe}_joints"], params[f"{prefixe}_servo_ids"],
            params[f"{prefixe}_zero_deg"], params[f"{prefixe}_scale_deg_per_rad"],
            params[f"{prefixe}_min_deg"], params[f"{prefixe}_max_deg"]))
    specs.sort(key=lambda s: s.servo_id)
    if [s.servo_id for s in specs] != list(range(1, 7)):
        raise ValueError("configuration attendue : six servos distincts, IDs 1 à 6")
    if len({s.joint for s in specs}) != 6:
        raise ValueError("noms articulaires dupliqués")
    for spec in specs:
        if not all(math.isfinite(v) for v in (
                spec.zero_deg, spec.scale_deg_per_rad, spec.min_deg, spec.max_deg)):
            raise ValueError(f"mapping non fini : {spec.joint}")
    return specs


def angles_depuis_joints(noms, positions, specs):
    """Six angles, ou six -1 si l'échantillon ne constitue pas un état complet.

    Ne pas appeler to_servo_deg : il borne les commandes, alors qu'une mesure
    hors plage doit être signalée. Tolérance numérique de 0,001 degré uniquement.
    """
    invalide = [-1] * 6
    if len(specs) != 6:
        return invalide
    if len(noms) != len(positions) or len(set(noms)) != len(noms):
        return invalide
    valeurs = dict(zip(noms, positions))
    angles = []
    for spec in specs:
        if spec.joint not in valeurs:
            return invalide
        q = valeurs[spec.joint]
        if not math.isfinite(q):
            return invalide
        angle = spec.zero_deg + spec.scale_deg_per_rad * q
        if (not math.isfinite(angle)
                or angle < spec.min_deg - 0.001
                or angle > spec.max_deg + 0.001):
            return invalide
        angles.append(int(round(min(spec.max_deg, max(spec.min_deg, angle)))))
    return angles
