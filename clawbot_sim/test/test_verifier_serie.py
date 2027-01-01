import copy
import json
import pathlib
import subprocess
import sys

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from verifier_serie import juger, pose_depuis_sortie  # noqa: E402

# Format issu du code source de gz-sim 6 (ModelCommandAPI.cc). À confirmer sur un essai réel.
POSE = """
Requesting state for world [piece]...

Model: [12]
  - Name: clawbot
  - Pose [ XYZ (m) ] [ RPY (rad) ]:
    [%f 0.000000 0.010000]
    [0.000000 -0.000000 0.000000]
"""
BON = {
    "meta": {"code_sortie": 0, "duree_s": 70, "backend": "sim", "derniere_etape": "termine"},
    "scenario": {"goal": {"accepte": True, "outcome": 0, "code": ""},
                 "mesure": {"deplacement_x_m": 0.2804, "deplacement_y_m": 0.001,
                            "rotation_rad": 0.002}},
    "mouvement": {"scan_hz": 12.4, "rtf": 0.6, "editeurs_min": 1, "editeurs_max": 1,
                  "consigne_finale_nulle": True},
    "avant": pose_depuis_sortie(POSE % 0.0), "apres": pose_depuis_sortie(POSE % 0.2804),
}


def avec(section, cle, valeur):
    e = copy.deepcopy(BON)
    e[section][cle] = valeur
    return e


def statut(essai):
    return juger("dx", (0.27, 0.33), essai)[0]


def test_pose_ignore_le_numero_du_modele():
    assert pose_depuis_sortie(POSE % 0.25)["x"] == 0.25
    assert pose_depuis_sortie("Requesting state for world [piece]...") is None


def test_statuts():
    assert statut(BON) == "CONFORME"
    assert statut(avec("mouvement", "scan_hz", 6.0)) == "NON_CONFORME"
    assert statut(avec("mouvement", "editeurs_max", 2)) == "NON_CONFORME"
    assert statut(avec("mouvement", "consigne_finale_nulle", False)) == "NON_CONFORME"
    assert statut(avec("mouvement", "scan_hz", None)) == "INDETERMINE"
    assert statut({}) == "INDETERMINE"


def ecrire(racine, serie, n, backend, x):
    for i in range(1, n + 1):
        d = racine / serie / f"essai-{i:02d}"
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps(dict(BON["meta"], backend=backend)))
        sc = copy.deepcopy(BON["scenario"])
        sc["mesure"]["deplacement_x_m"] = x
        (d / "scenario.json").write_text(json.dumps(sc))
        (d / "mouvement.json").write_text(json.dumps(BON["mouvement"]))
        if backend == "sim":
            (d / "pose_avant.txt").write_text(POSE % 0.0)
            (d / "pose_apres.txt").write_text(POSE % x)


def lancer(racine, serie, n, *plus):
    return subprocess.run([sys.executable, str(SCRIPTS / "verifier_serie.py"), str(racine / serie),
                           "--attendus", str(n), "--axe", "dx", "--consigne", "1.0",
                           "--bornes", "0.95", "1.05", *plus], capture_output=True).returncode


def test_serie_vide_ou_incomplete_jamais_verte(tmp_path):
    (tmp_path / "vide").mkdir()
    assert lancer(tmp_path, "vide", 10) == 1
    ecrire(tmp_path, "s", 9, "sim", 0.98)
    assert lancer(tmp_path, "s", 10) == 1
    assert lancer(tmp_path, "s", 9) == 0


def test_comparaison_refuse_sim_contre_sim(tmp_path):
    ecrire(tmp_path, "a", 5, "sim", 0.98)
    ecrire(tmp_path, "b", 5, "sim", 0.98)
    ecrire(tmp_path, "f", 5, "hil", 0.99)
    assert lancer(tmp_path, "a", 5, "--comparer", str(tmp_path / "b")) == 1
    assert lancer(tmp_path, "a", 5, "--comparer", str(tmp_path / "f")) == 0
