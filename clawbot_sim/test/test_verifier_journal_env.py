"""Critère de l'étape 1 : aucun ajout de variable après la naissance des fils."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))

from verifier_journal_env import evenements, pid_serveur, verdict  # noqa: E402

AVANT = """\
0 pid=32 tid=32 fils=1 demarrage
137 pid=32 tid=32 fils=1 setenv-ajoute(RMT_PORT) existait=0 valeur="1500"
139 pid=32 tid=32 fils=7 setenv-ajoute(SDF_PATH) existait=0 valeur=""
139 pid=32 tid=32 fils=7 setenv-ajoute(IGN_FILE_PATH) existait=0 valeur=""
139 pid=32 tid=32 fils=7 setenv-remplace(IGN_GAZEBO_RESOURCE_PATH) existait=1 valeur=""
"""

APRES = """\
0 pid=41 tid=41 fils=1 demarrage
140 pid=41 tid=41 fils=1 setenv-ajoute(RMT_PORT) existait=0 valeur="1500"
146 pid=41 tid=41 fils=7 setenv-remplace(SDF_PATH) existait=1 valeur=""
146 pid=41 tid=41 fils=7 setenv-remplace(IGN_FILE_PATH) existait=1 valeur=""
146 pid=41 tid=41 fils=7 setenv-remplace(IGN_GAZEBO_RESOURCE_PATH) existait=1 valeur=""
"""


def test_avant_correctif_est_refuse():
    evts = evenements(AVANT)
    ok, message, details = verdict(evts, pid_serveur(evts, AVANT))
    assert not ok, message
    assert len(details) == 2                      # SDF_PATH et IGN_FILE_PATH


def test_apres_correctif_est_accepte():
    evts = evenements(APRES)
    ok, message, details = verdict(evts, pid_serveur(evts, APRES))
    assert ok, message
    assert [e["variable"] for e in details] == ["RMT_PORT"]


def test_un_ajout_avant_les_fils_ne_penalise_pas():
    texte = "0 pid=7 tid=7 fils=1 setenv-ajoute(SDF_PATH) existait=0 valeur=\"\"\n"
    evts = evenements(texte)
    ok, _, details = verdict(evts, pid_serveur(evts, texte))
    assert ok and [e["variable"] for e in details] == ["SDF_PATH"]   # signalé, pas pénalisé


def test_le_serveur_est_le_processus_qui_ecrit_rmt_port():
    """Le lanceur ROS ecrit aussi SDF_PATH (pour son enfant) : le serveur gz-sim, lui, ecrit
    RMT_PORT. Sans cette distinction, le controle portait sur le lanceur et pas sur le serveur."""
    texte = (
        '148 pid=601 tid=601 fils=1 setenv-ajoute(SDF_PATH) existait=0 valeur=""\n'
        '148 pid=605 tid=605 fils=1 setenv-ajoute(RMT_PORT) existait=0 valeur="1500"\n'
        '154 pid=605 tid=605 fils=7 setenv-remplace(SDF_PATH) existait=1 valeur=""\n')
    assert pid_serveur(evenements(texte)) == 605


def test_un_ajout_dans_un_autre_processus_est_refuse():
    """Le critere porte sur tout le journal : un ajout dans un processus non detecte est le danger."""
    texte = (
        '0 pid=601 tid=601 fils=1 demarrage\n'
        '5 pid=601 tid=601 fils=1 setenv-ajoute(SDF_PATH) existait=0 valeur=""\n'
        '9 pid=605 tid=605 fils=7 setenv-ajoute(IGN_FILE_PATH) existait=0 valeur=""\n')
    evts = evenements(texte)
    ok, message, details = verdict(evts, pid_serveur(evts))
    assert not ok, message
    assert len(details) == 1
