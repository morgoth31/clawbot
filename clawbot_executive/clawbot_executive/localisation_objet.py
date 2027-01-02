"""Logique pure de l'action `locate_object` (Étape 5).

Envoie une phrase sur `/perception/vocabulaire`, attend l'accusé sur
`/perception/vocabulaire/etat`, ignore toute détection plus ancienne que `depuis`,
et rend la position médiane dans `odom` ou un refus nommé.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

DISPERSION_MAX_M = 0.015


@dataclass(frozen=True)
class ResultatLocalisation:
    ok: bool
    code: str
    message: str
    point_odom: tuple[float, float, float] | None = None
    mesures: int = 0
    dispersion_m: float | None = None
    depuis: float | None = None


def executer_localisation(
    *,
    phrase: str,
    label: str,
    nb_mesures: int,
    timeout_s: float,
    envoyer_vocabulaire,
    lire_detections,
    attendre,
    annule,
    maintenant,
    dispersion_max_m: float = DISPERSION_MAX_M,
) -> ResultatLocalisation:
    """Exécute la localisation 3D par callbacks injectables (testable sans ROS).

    - `envoyer_vocabulaire(label, phrase, timeout_s) -> (ok, depuis_s, motif)`
    - `lire_detections(label, depuis_s) -> list[(stamp_s, (x, y, z))]`
    """
    if not phrase or not phrase.strip():
        return ResultatLocalisation(False, "INVALID_PARAMS", "phrase vide")
    if annule():
        return ResultatLocalisation(False, "CANCELED", "localisation annulée")

    ok, depuis, motif = envoyer_vocabulaire(label, phrase.strip(), min(timeout_s, 15.0))
    if not ok:
        return ResultatLocalisation(False, "VOCAB_REFUSED", motif or "vocabulaire refusé")

    echeance = maintenant() + timeout_s
    while maintenant() < echeance:
        if annule():
            return ResultatLocalisation(False, "CANCELED", "localisation annulée")
        valides = [pt for stamp, pt in lire_detections(label, depuis) if stamp > depuis]
        if len(valides) >= nb_mesures:
            ech = valides[-nb_mesures:]
            med = (
                statistics.median(p[0] for p in ech),
                statistics.median(p[1] for p in ech),
                statistics.median(p[2] for p in ech),
            )
            disp = max(math.dist(p, med) for p in ech)
            if disp > dispersion_max_m:
                return ResultatLocalisation(
                    False, "MESURES_DISPERSEES",
                    f"mesures trop dispersées ({disp * 1000:.1f} mm > {dispersion_max_m * 1000:.0f} mm)",
                    mesures=len(ech), dispersion_m=round(disp, 4), depuis=depuis)
            return ResultatLocalisation(
                True, "", f"{label} localisé dans odom",
                point_odom=med, mesures=len(ech), dispersion_m=round(disp, 4), depuis=depuis)
        attendre(0.05)

    return ResultatLocalisation(
        False, "OBJECT_NOT_FOUND",
        f"objet {label!r} ({phrase!r}) non détecté en {timeout_s:.1f} s",
        depuis=depuis)
