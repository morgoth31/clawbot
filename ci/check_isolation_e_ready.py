#!/usr/bin/env python3
"""Contrôle d'isolation E_READY (CB-023) — fail-closed.

Le jalon E_READY n'est franchi que si TOUTES les vérifications passent. Un seul
écart suffit à refuser : le contrôle ne répare rien et ne négocie rien.

Chaque vérification renvoie son nom dans `passed` quand elle est conforme, et un
motif préfixé par son nom dans `failures` sinon. Les tests négatifs
(`tests/test_cb023_e_ready_fail_closed.py`) injectent des ressources factices via
les paramètres de `run_isolation_checks` : aucune vérification ne touche le robot,
ni le réseau, ni un périphérique réel.

Ce script est un contrôle, pas une autorisation : il ne déclenche aucune action et
ne modifie aucun état de la machine.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Callable, Iterable

# Domaines autorisés pour un runner de test. 28 est la production du robot : sa
# présence dans un runner de test est un défaut bloquant, pas un avertissement.
DOMAINES_AUTORISES = {"98", "99"}
DOMAINE_PRODUCTION = "28"

# Motifs de noeuds de périphériques qui trahissent un accès matériel réel.
PERIPHERIQUES_INTERDITS = (
    "ttyUSB*", "ttyACM*", "ttyS*", "video*", "myserial", "ydlidar",
)


def _lire_cap_eff(chemin: str | Path) -> str | None:
    """CapEff du processus courant, tel que vu par /proc/<pid>/status."""
    try:
        contenu = Path(chemin).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for ligne in contenu.splitlines():
        if ligne.startswith("CapEff:"):
            return ligne.split(":", 1)[1].strip().lower()
    return None


def _peripheriques_visibles(racine: str | Path) -> list[str]:
    """Noeuds de périphériques présents dans l'arbre /dev du conteneur."""
    base = Path(racine)
    if not base.is_dir():
        return []
    trouves = []
    for entree in base.iterdir():
        for motif in PERIPHERIQUES_INTERDITS:
            if re.fullmatch(motif.replace("*", ".*"), entree.name):
                trouves.append(f"forbidden_devices_visible:{motif} ({entree.name})")
                break
    return trouves


def _est_inscriptible(chemin: str | Path) -> bool:
    """Vrai si le chemin accepterait une écriture, d'après ses bits de mode.

    On n'utilise pas os.access() : root y réussit toujours, ce qui rendrait un
    montage en lecture seule indétectable quand le runner tourne en root. Ici un
    0555 est en lecture seule, même pour root — c'est la propriété vérifiée.
    """
    p = Path(chemin)
    try:
        st = p.stat()
    except OSError:
        return False
    if st.st_mode & stat.S_IWOTH:
        return True
    if st.st_mode & stat.S_IWUSR and os.geteuid() == st.st_uid:
        return True
    if st.st_mode & stat.S_IWGRP and st.st_gid in os.getgroups():
        return True
    return False


def run_isolation_checks(
    *,
    dev_root: str | Path = "/dev",
    docker_sock: str | Path = "/var/run/docker.sock",
    prod_path: str | Path = "/home/jetson/clawbot",
    src_mount: str | Path = "/lab-src",
    artifacts_mount: str | Path = "/lab-work/results",
    proc_status_path: str | Path = "/proc/self/status",
    expected_uid: int | None = 10001,
    require_rclpy: bool = False,
    uid_provider: Callable[[], int] | None = None,
    interfaces_provider: Callable[[], Iterable[str]] | None = None,
) -> tuple[bool, list[str], list[str]]:
    """Exécute toutes les vérifications. Retourne (ok, passed, failures)."""
    passed: list[str] = []
    failures: list[str] = []
    uid_courant = (uid_provider or os.geteuid)()

    # 1. Aucune capacité Linux : un runner de test n'a rien à faire de privilèges.
    cap = _lire_cap_eff(proc_status_path)
    if cap is not None and int(cap, 16) == 0:
        passed.append("cap_eff_zero")
    else:
        failures.append(f"cap_eff_nonzero:CapEff={cap!r}")

    # 2. Réseau réduit à la boucle locale : aucun chemin vers le robot.
    if interfaces_provider is None:
        def interfaces_provider() -> Iterable[str]:  # type: ignore[misc]
            base = Path("/sys/class/net")
            return [p.name for p in base.iterdir()] if base.is_dir() else []
    interfaces = sorted(set(interfaces_provider()))
    if interfaces == ["lo"]:
        passed.append("network_loopback_only")
    else:
        failures.append(f"network_not_isolated:interfaces={interfaces}")

    # 3. Domaine ROS : 98/99 uniquement, 28 formellement interdit.
    domaine = os.environ.get("ROS_DOMAIN_ID", "")
    if domaine == DOMAINE_PRODUCTION:
        failures.append(f"ros_domain_id_invalid:production:{domaine}")
    elif domaine in DOMAINES_AUTORISES:
        passed.append("ros_domain_id_test")
    else:
        failures.append(f"ros_domain_id_invalid:{domaine or 'absent'}")

    # 4. Source montée en lecture seule : le runner ne doit jamais écrire le code testé.
    if _est_inscriptible(src_mount):
        failures.append(f"src_mount_writable:{src_mount}")
    else:
        passed.append("src_mount_readonly")

    # 5. Répertoire de résultats utilisable (écriture attendue, elle).
    if _est_inscriptible(artifacts_mount):
        passed.append("artifacts_mount_writable")
    else:
        failures.append(f"artifacts_mount_not_writable:{artifacts_mount}")

    # 6. Socket Docker absent : pas de sortie par le démon.
    if Path(docker_sock).exists():
        failures.append(f"docker_socket_present:{docker_sock}")
    else:
        passed.append("no_docker_socket")

    # 7. Production inaccessible depuis le runner.
    if Path(prod_path).exists():
        failures.append(f"prod_path_present:{prod_path}")
    else:
        passed.append("prod_path_absent")

    # 8. Périphériques matériels interdits.
    interdits = _peripheriques_visibles(dev_root)
    if interdits:
        failures.extend(interdits)
    else:
        passed.append("forbidden_devices_absent")

    # 9. Utilisateur non privilégié, aligné sur l'attendu.
    if expected_uid is None:
        if uid_courant != 0:
            passed.append("uid_unprivileged")
        else:
            failures.append("uid_mismatch:root")
    elif uid_courant == expected_uid:
        passed.append("uid_expected")
    else:
        failures.append(f"uid_mismatch:attendu={expected_uid}:obtenu={uid_courant}")

    # 10. Runtime ROS présent quand le profil l'exige.
    if require_rclpy:
        try:
            import rclpy  # noqa: F401

            passed.append("rclpy_available")
        except Exception as exc:                    # pragma: no cover - dépend du profil
            failures.append(f"rclpy_missing:{exc}")
    else:
        passed.append("rclpy_not_required")

    return (not failures), passed, failures


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Contrôle d'isolation E_READY (fail-closed)")
    ap.add_argument("--dev-root", default="/dev")
    ap.add_argument("--docker-sock", default="/var/run/docker.sock")
    ap.add_argument("--prod-path", default="/home/jetson/clawbot")
    ap.add_argument("--src-mount", default="/lab-src")
    ap.add_argument("--artifacts-mount", default="/lab-work/results")
    ap.add_argument("--proc-status", default="/proc/self/status")
    ap.add_argument("--expected-uid", type=int, default=None)
    ap.add_argument("--require-rclpy", action="store_true")
    ap.add_argument("--json", action="store_true", help="sortie machine")
    args = ap.parse_args(argv)

    ok, passed, failures = run_isolation_checks(
        dev_root=args.dev_root,
        docker_sock=args.docker_sock,
        prod_path=args.prod_path,
        src_mount=args.src_mount,
        artifacts_mount=args.artifacts_mount,
        proc_status_path=args.proc_status,
        expected_uid=args.expected_uid,
        require_rclpy=args.require_rclpy,
    )

    if args.json:
        print(json.dumps({"e_ready": ok, "passed": passed, "failures": failures},
                         indent=1, ensure_ascii=False))
    else:
        print(f"E_READY : {'ACCEPTE' if ok else 'REFUSE'}")
        for nom in passed:
            print(f"  [ OK ] {nom}")
        for motif in failures:
            print(f"  [FAIL] {motif}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
