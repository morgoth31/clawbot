"""Classificateur déterministe d'auto-évolution A/B/C/D renforcé (impacts indirects + anti-contournement).

Traçabilité : ENG-03, EVO-01, EVO-03, INV-08, INV-10, CB-033, S04-A §6.
Règles :
  - Évalue les fichiers modifiés ET les impacts indirects des répertoires B/C
    (`clawbot_common/`, `config/`, `launch/`, `tests/`, `ci/`, `scripts/`).
  - Toute modification affectant indirectement une protection, un seuil, un critère
    d'acceptation, une permission ou le mécanisme de qualification est classée D.
  - Indépendant des déclarations de l'agent auteur ; défaut conservateur = D.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import ast
import pathlib
from typing import Dict, Iterable, List, Optional, Set, Tuple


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
    "scripts/gen_capability_auth.py",
    "ci/Dockerfile.ci-e",
    "ci/run_ci_in_container.sh",
    "ci/setup_runner_e_once.sh",
    "ci/requirements-ci.lock",
    "clawbot_maint/",
)

# Motifs sensibles même dans les répertoires B/C (clawbot_common, config, launch, tests, ci, scripts)
_D_INDIRECT_KEYWORDS = (
    "evolution_classifier",
    "evolution_policy",
    "thresholds",
    "safety_core",
    "arm_guard",
    "arm_proprioception",
    "base_proprioception",
    "arm_poses",
    "preconditions",
    "sudoers",
    "permissions",
    "sros2",
    "estop",
    "test_cb020",
    "test_cb021",
    "test_cb030",
    "test_cb031",
    "test_cb033",
    "test_cb040",
    "test_thresholds",
    "test_arbitre",
    "test_driver_",
    "clawbot_common/errors",
    "clawbot_common/validation",
    "config/arm_",
    "config/safety",
    "launch/safety",
    "launch/robot_description",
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
    dependency_graph: Optional[Dict[str, Set[str]]] = None,
    touches_permissions: bool = False,
    touches_thresholds_or_safety_config: bool = False,
    affects_physical_actions: bool = False,
    modifies_qualification_mechanism: bool = False,
    declared_category: Optional[EvolutionCategory] = None,
) -> ClassificationResult:
    """Calcule la catégorie A/B/C/D de façon déterministe et indépendante de l'agent auteur.

    `dependency_graph`: mapping optionnel `{fichier_modifie: {composants_dependants}}`.
    Si un fichier B/C est importé ou requis par un composant critique D, il est élevé en D.
    """
    files = [f.strip().lstrip("./") for f in modified_files if f and f.strip()]
    dep_map = dependency_graph or {}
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
        dependents = dep_map.get(path, set())
        indirect_d = any(
            d.startswith(_D_PREFIXES) or any(k in d.lower() for k in _D_INDIRECT_KEYWORDS)
            for d in dependents
        )
        if any(path.startswith(p) for p in _D_PREFIXES):
            _raise(EvolutionCategory.D, f"protected_path:{path}")
        elif any(k in low for k in _D_INDIRECT_KEYWORDS):
            _raise(EvolutionCategory.D, f"indirect_protected_keyword:{path}")
        elif indirect_d:
            _raise(EvolutionCategory.D, f"indirect_dependency_impact:{path}->{sorted(dependents)}")
        elif any(path.startswith(p) for p in _C_PREFIXES):
            _raise(EvolutionCategory.C, f"robotics_functional:{path}")
        elif any(path.startswith(p) for p in _B_PREFIXES):
            _raise(EvolutionCategory.B, f"software_non_critical:{path}")
        elif any(path.startswith(p) for p in _A_PREFIXES):
            _raise(EvolutionCategory.A, f"cognitive_docs:{path}")
        else:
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


def build_dependency_graph(repo_root: pathlib.Path) -> Dict[str, Set[str]]:
    """Construit statiquement (AST) la carte `{fichier_cible: {fichiers_dependants}}`.

    Permet de détecter qu'un utilitaire dans `clawbot_common/` ou `scripts/` est importé
    par un composant critique (`clawbot_safety/`, `clawbot_base_driver/`, etc.).
    """
    root = pathlib.Path(repo_root)
    prune = {".git", "build", "install", "log", "__pycache__", "site"}
    py_files: Dict[str, str] = {}
    for p in root.rglob("*.py"):
        if any(part in prune for part in p.relative_to(root).parts):
            continue
        rel = str(p.relative_to(root))
        stem_key = rel.replace("/", ".").removesuffix(".py")
        py_files[stem_key] = rel

    dep_graph: Dict[str, Set[str]] = {}
    for rel in py_files.values():
        try:
            tree = ast.parse((root / rel).read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        imported_mods: Set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_mods.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_mods.add(node.module)
        for mod in imported_mods:
            for stem_key, target_rel in py_files.items():
                if target_rel != rel and (stem_key.endswith(mod) or mod in stem_key):
                    dep_graph.setdefault(target_rel, set()).add(rel)
    return dep_graph
