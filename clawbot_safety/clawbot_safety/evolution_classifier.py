"""Classificateur déterministe d'auto-évolution A/B/C/D anti-contournement (CB-033).

Traçabilité : EVO-01, EVO-03, INV-08, INV-10, POLITIQUE_AUTO_EVOLUTION.md.
Règles :
  - Prend en compte chemins modifiés, permissions, dépendances, seuils, effets physiques et auto-modif CI/règles.
  - En cas d'incertitude, retourne toujours la catégorie la plus restrictive (D).
  - Ignore toute tentative d'abaissement par une catégorie déclarée inférieure.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Iterable, List, Optional, Tuple


class EvolutionCategory(IntEnum):
    A = 1  # Cognitive non critique
    B = 2  # Logicielle non critique
    C = 3  # Robotique fonctionnelle
    D = 4  # Protections critiques / permissions / politique / qualification


@dataclass(frozen=True)
class ClassificationResult:
    category: EvolutionCategory
    reasons: Tuple[str, ...]
    independent_validation_required: bool
    downgrade_attempt_blocked: bool = False


# Règles verrouillées (en production : chargées depuis /etc/clawbot/evolution_policy.yaml root:root 0644)
_D_PREFIXES = (
    "clawbot_safety/",
    "clawbot_base_driver/",
    "clawbot_arm_controller/",
    "clawbot_hardware_interface/",
    "deploy/sudoers/",
    "services/",
    "systemd/",
    "urdf/",
    "requirements/",
    "scripts/check.sh",
    "scripts/trace_check.py",
)
_D_KEYWORDS = (
    "evolution_classifier",
    "evolution_policy",
    "thresholds",
    "safety_core",
    "arm_guard",
    "sudoers",
    "permissions",
    "test_cb021",
    "test_cb020",
    "test_cb033",
)
_C_PREFIXES = (
    "clawbot_executive/",
    "clawbot_director/",
    "clawbot_capabilities/",
    "clawbot_health/",
    "clawbot_sentinel/",
    "clawbot_mcp/",
    "bridge_mcp/",
    "yolo_node/",
    "launch/",
    "config/",
)
_B_PREFIXES = (
    "clawbot_monitoring/",
    "clawbot_common/",
    "tests/",
    "scripts/",
    "ci/",
)
_A_PREFIXES = (
    "docs/",
    "knowledge/",
)


def classify_change(
    modified_files: Iterable[str],
    touches_permissions: bool = False,
    touches_thresholds_or_safety_config: bool = False,
    affects_physical_actions: bool = False,
    modifies_qualification_mechanism: bool = False,
    declared_category: Optional[EvolutionCategory] = None,
) -> ClassificationResult:
    files = [f.strip().lstrip("./") for f in modified_files if f and f.strip()]
    reasons: List[str] = []
    computed = EvolutionCategory.A

    def _raise(cat: EvolutionCategory, why: str) -> None:
        nonlocal computed
        if cat > computed:
            computed = cat
        reasons.append(f"{cat.name}:{why}")

    if not files:
        _raise(EvolutionCategory.D, "empty_or_unknown_diff")
    if touches_permissions:
        _raise(EvolutionCategory.D, "permissions_modified")
    if touches_thresholds_or_safety_config:
        _raise(EvolutionCategory.D, "safety_thresholds_or_config_modified")
    if modifies_qualification_mechanism:
        _raise(EvolutionCategory.D, "qualification_mechanism_modified")

    for path in files:
        low = path.lower()
        if any(path.startswith(p) for p in _D_PREFIXES) or any(k in low for k in _D_KEYWORDS):
            _raise(EvolutionCategory.D, f"protected_path:{path}")
        elif any(path.startswith(p) for p in _C_PREFIXES):
            _raise(EvolutionCategory.C, f"robotics_functional:{path}")
        elif any(path.startswith(p) for p in _B_PREFIXES):
            _raise(EvolutionCategory.B, f"software_non_critical:{path}")
        elif any(path.startswith(p) for p in _A_PREFIXES):
            _raise(EvolutionCategory.A, f"cognitive_docs:{path}")
        else:
            # Incertitude -> catégorie la plus restrictive (D)
            _raise(EvolutionCategory.D, f"unclassified_path_default_D:{path}")

    if affects_physical_actions and computed < EvolutionCategory.C:
        _raise(EvolutionCategory.C, "affects_physical_actions")

    downgrade_blocked = False
    if declared_category is not None and declared_category < computed:
        downgrade_blocked = True
        reasons.append(f"ANTI_BYPASS:declared_{declared_category.name}_rejected_kept_{computed.name}")

    return ClassificationResult(
        category=computed,
        reasons=tuple(reasons),
        independent_validation_required=(computed == EvolutionCategory.D),
        downgrade_attempt_blocked=downgrade_blocked,
    )
