"""REQ-OPS-046 — chaque paquet declare ce que sa construction cherche.

La construction propre de C02 a attrape le defaut de P14 : `ros2_llm_bridge_cpp` appelle
`find_package(clawbot_interfaces REQUIRED)` sans `<depend>clawbot_interfaces</depend>`.
La construction incrementale le masquait (install/ deja peuple), pas la construction propre.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]

# Fournis par le systeme de construction lui-meme : les declarer ne veut rien dire.
SYSTEME = {
    "ament_cmake", "ament_cmake_python", "ament_python", "ament_cmake_gtest",
    "rosidl_default_generators", "rosidl_default_runtime", "Threads", "CURL",
    "OpenCV", "Python3", "PkgConfig", "pkg_check_modules", "rclcpp_components",
}

# Nom CMake != cle rosdep : le paquet Debian s'appelle nlohmann-json3-dev et fournit
# la configuration CMake nlohmann_json. Meme logique pour CURL (libcurl).
ALIAS = {"nlohmann_json": "nlohmann-json-dev", "CURL": "libcurl4-openssl-dev"}

PAQUETS_MAISON = sorted(
    p.parent for p in RACINE.glob("*/package.xml")
    if p.parent.name.startswith(("clawbot_", "yolo_node", "ros2_llm_bridge_cpp"))
)


def _declarees(package_xml: Path) -> set[str]:
    texte = package_xml.read_text(encoding="utf-8")
    return set(re.findall(
        r"<(?:depend|build_depend|buildtool_depend|build_export_depend)>([\w-]+)<", texte))


def _cherchees(cmakelists: Path) -> set[str]:
    texte = cmakelists.read_text(encoding="utf-8")
    return set(re.findall(r"find_package\(\s*([\w-]+)", texte))


@pytest.mark.req("REQ-OPS-046")
@pytest.mark.parametrize("paquet", PAQUETS_MAISON, ids=lambda p: p.name)
def test_les_find_package_sont_declares(paquet):
    if paquet.name == "ros2_llm_bridge_cpp":
        pass
    cmakelists = paquet / "CMakeLists.txt"
    if not cmakelists.is_file():
        pytest.skip("paquet sans CMakeLists.txt (ament_python)")
    cherchées = _cherchees(cmakelists) - SYSTEME
    declarees = _declarees(paquet / "package.xml")
    manquantes = sorted(c for c in cherchées
                        if c not in declarees and ALIAS.get(c, c) not in declarees)
    assert not manquantes, (
        f"{paquet.name} : find_package({', '.join(manquantes)}) sans déclaration dans "
        "package.xml — la construction propre échoue, la construction incrémentale le masque")


@pytest.mark.req("REQ-OPS-046")
def test_le_defaut_de_p14_est_couvert():
    """Garde explicite : c'est ce paquet qui a fait échouer la construction de P14."""
    package_xml = RACINE / "ros2_llm_bridge_cpp" / "package.xml"
    assert "clawbot_interfaces" in _declarees(package_xml), (
        "ros2_llm_bridge_cpp appelle find_package(clawbot_interfaces) : sans "
        "<depend>clawbot_interfaces</depend>, colcon ne l'ordonne pas avant lui")
