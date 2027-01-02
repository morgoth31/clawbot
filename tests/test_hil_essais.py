"""L'analyse de la coupure réseau : elle doit voir une base qui continue, pas seulement l'arrêt."""
import importlib.util
from pathlib import Path

S = importlib.util.spec_from_file_location(
    "hil_essais", Path(__file__).parents[1] / "scripts/frontiere/hil_essais.py")
hil = importlib.util.module_from_spec(S)
S.loader.exec_module(hil)


def releve(arret_s, fin_s=12.0, v=0.1):
    """Base à 0,1 m/s, coupée à t=5, arrêtée `arret_s` plus tard."""
    return [(t / 20, v * min(t / 20, 5.0 + arret_s), 0.0) for t in range(int(fin_s * 20))]


def test_base_arretee_apres_la_coupure():
    r = hil.analyser_coupure(releve(0.35), [(5.35, 0.0)], 5.0, 5.05)
    assert r["conforme"] and 0.2 <= r["delai_arret_s"] <= 0.4 and r["zero_moteurs_s"] == 0.3


def test_base_qui_continue_est_refusee():
    assert not hil.analyser_coupure(releve(100.0), [], 5.0, 5.05)["conforme"]


def test_arret_trop_tardif_est_refuse():
    assert not hil.analyser_coupure(releve(3.0), [], 5.0, 5.05)["conforme"]


def test_base_deja_arretee_n_est_pas_une_preuve():
    r = hil.analyser_coupure(releve(-3.0), [], 5.0, 5.05)
    assert not r["valide"] and "rien à interrompre" in r["motif"]
