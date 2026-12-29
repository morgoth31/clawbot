"""Validation du résultat d'action ROS, sans dépendance ROS (DEC-LAB-10).

Le statut transport et l'issue métier sont deux preuves distinctes. Le code 0
par défaut d'un message ne constitue jamais une réussite à lui seul.
"""
from __future__ import annotations

import json
from math import isfinite

from .mission import Issue

# action_msgs/msg/GoalStatus.STATUS_SUCCEEDED. Vérifier la parité ROS en TEST.
STATUS_SUCCEEDED = 4


def _nombre(val):
    try:
        return type(val) in (int, float) and isfinite(val)
    except (OverflowError, TypeError):
        return False


def interpreter_resultat(status: int, result, skill: str) -> Issue:
    """Ne transforme jamais un état transport non réussi en succès métier."""
    if result is None:
        return Issue(False, "UNHANDLED_EXCEPTION", "résultat d'action absent")
    try:
        payload = json.loads(result.result_json or "{}")
        if not isinstance(payload, dict):
            raise ValueError("result_json doit être un objet")
    except (ValueError, TypeError, AttributeError):
        return Issue(False, "UNHANDLED_EXCEPTION", "résultat d'action invalide")
    outcome = getattr(result, "outcome", None)
    code = getattr(result, "error_code", "") or ""
    message = getattr(result, "message", "") or ""
    if type(outcome) is not int or outcome not in (0, 1, 2, 3):
        return Issue(False, "UNHANDLED_EXCEPTION", "issue d'action inconnue")
    if status != STATUS_SUCCEEDED or outcome != 0:
        return Issue(False, code or "UNHANDLED_EXCEPTION",
                     message or f"statut action {status}, outcome {outcome}", payload)
    if code:
        return Issue(False, "UNHANDLED_EXCEPTION", "succès avec code d'erreur", payload)
    # Validation structurelle seulement ; les mesures doivent être vérifiées par
    # le skill. Ne pas inventer une preuve à partir d'un message absent.
    if skill in ("move_relative", "rotate"):
        cle = "avance_m" if skill == "move_relative" else "angle_rad"
        if not _nombre(payload.get(cle)):
            return Issue(False, "EFFECT_NOT_VERIFIED", f"preuve {cle} absente/invalide")
    return Issue(True, result=payload)
