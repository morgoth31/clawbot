"""DEC-LAB-10 — un goal ne finit jamais sur un résultat par défaut.

Constaté en LAB-03 : `jsonschema` absent de l'image de simulation faisait lever
`ImportError` depuis `valider_parametres`, appelée HORS du try/except du serveur. rclpy
abandonnait alors le goal avec un `Result()` vierge — `outcome: 0`, que la table des
issues définit comme SUCCEEDED. Le bilan annonçait donc une réussite pour une mission
qui n'avait jamais démarré.

Ces tests vérifient que la validation est autonome (aucune dépendance obligatoire) et
que ses refus sont explicites.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clawbot_executive.registre import Definition, _valider_local, valider_parametres  # noqa: E402

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["dx_m"],
    "properties": {
        "dx_m": {"type": "number", "minimum": -2.0, "maximum": 2.0},
        "max_speed_mps": {"type": "number", "exclusiveMinimum": 0, "maximum": 0.2},
    },
}


def _definition():
    return Definition(nom="essai", description="", params_schema=SCHEMA)


def test_parametres_valides_passent():
    assert valider_parametres(_definition(), {"dx_m": 0.3}) == []


def test_champ_requis_absent_est_refuse():
    """Le message diffère entre jsonschema et le validateur local : on vérifie le
    verdict (refus nommant le champ), pas la formulation."""
    erreurs = valider_parametres(_definition(), {})
    assert erreurs and any("dx_m" in e for e in erreurs)


def test_champ_inconnu_est_refuse():
    erreurs = valider_parametres(_definition(), {"dx_m": 0.1, "inconnu": 1})
    assert any("inconnu" in e for e in erreurs)


def test_bornes_sont_appliquees():
    assert valider_parametres(_definition(), {"dx_m": 5.0})
    assert valider_parametres(_definition(), {"dx_m": 0.1, "max_speed_mps": 0.0})


def test_type_booleen_n_est_pas_un_nombre():
    """True passerait `isinstance(int)` : le refus explicite évite ce piège."""
    assert valider_parametres(_definition(), {"dx_m": True})


def test_la_validation_locale_ne_depend_d_aucun_paquet():
    """Sans jsonschema, `valider_parametres` doit rendre un verdict, pas lever."""
    assert _valider_local(SCHEMA, {"dx_m": 0.2}) == []
    assert _valider_local(SCHEMA, {"dx_m": "0.2"})
    assert _valider_local(SCHEMA, {})
