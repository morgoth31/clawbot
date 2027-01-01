import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
from mesure_mouvement import frequence, regrouper, synthese  # noqa: E402


def test_frequence():
    assert abs(frequence([i * 0.1 for i in range(11)]) - 10.0) < 1e-6
    assert frequence([1.0]) is None


def test_sans_mouvement_tout_est_inconnu():
    s = synthese([1, 2], [1, 2], [(1, 1), (2, 2)], [(1, False)], [(1, 1)], [], [])
    assert s["scan_hz"] is None and s["editeurs_max"] is None and s["rtf"] is None


def test_editeurs_comptes_pendant_le_mouvement_seulement():
    """Au démarrage, la découverte ROS n'a pas eu lieu : 0 éditeur n'est pas un défaut."""
    cmds = [(1.0, False), (2.0, True), (3.0, True), (3.1, False)]
    s = synthese([2.0, 2.1, 2.2], [2.0, 2.5], [(2.0, 0.0), (3.0, 0.5)], cmds,
                 [(0.0, 0), (2.5, 1)], [], [])
    assert (s["editeurs_min"], s["editeurs_max"]) == (1, 1)
    assert s["rtf"] == 0.5 and s["consigne_finale_nulle"] is True


def test_regrouper():
    assert regrouper(["a", "a", "b"]) == [["a", 2], ["b", 1]]
