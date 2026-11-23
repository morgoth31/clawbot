"""REQ-MCP-008 — la primitive de déplacement est bornée et s'arrête d'elle-même.

Ces tests portent sur la couche ROS du pont (`bridge_mcp.ros_layer`), celle qui construit la
commande réellement exécutée. `_run` est remplacé par un espion : aucun processus n'est lancé,
aucun message n'est publié sur le robot.

Le cas négatif est le cœur du test : une valeur hors bornes doit être refusée **avant tout appel
au graphe**, avec sa raison dans le message. Sans ces refus, l'outil serait une porte ouverte sur
une consigne non bornée.
"""
from __future__ import annotations

import pytest

from bridge_mcp.ros_layer import RosInvalid, RosLayer

pytestmark = pytest.mark.req("REQ-MCP-008")


@pytest.fixture
def couche(monkeypatch):
    c = RosLayer(domain_id="99")
    appels = []
    monkeypatch.setattr(c, "_run", lambda args, timeout=None: appels.append(args) or "publishing")
    c.appels = appels
    return c


def test_rafale_bornee_puis_zero(couche):
    r = couche.move_base(0.05, 0.20, 1.0)
    assert r["linear_x_m_s"] == 0.05 and r["angular_z_rad_s"] == 0.20
    rafale = [a for a in couche.appels if "topic" in a and "pub" in a and "-r" in a]
    assert len(rafale) == 1, couche.appels
    cmd = rafale[0]
    assert cmd[:2] == ["ros2", "topic"]
    assert "-r" in cmd and cmd[cmd.index("-r") + 1] == "20"
    assert "-t" in cmd and cmd[cmd.index("-t") + 1] == "20"      # 20 Hz × 1,0 s
    assert "/cmd_vel" in cmd and "geometry_msgs/msg/Twist" in cmd
    assert "x: 0.050000" in cmd[-1] and "z: 0.200000" in cmd[-1]
    # la rafale est suivie d'un zéro : l'outil ne laisse pas de consigne derrière lui
    assert any("--once" in a and "x: 0.0" in a[-1] or "x: 0.000000" in a[-1] for a in couche.appels)
    assert any("--once" in a for a in couche.appels)


@pytest.mark.parametrize("vx,wz,duree,motif", [
    (0.30, 0.0, 1.0, "linéaire"),
    (0.0, 0.90, 1.0, "angulaire"),
    (0.05, 0.0, 0.10, "durée"),
    (0.05, 0.0, 5.00, "durée"),
    (0.05, 0.0, 1.0, "latérale"),
])
def test_refus_hors_bornes(couche, vx, wz, duree, motif):
    vy = 0.05 if motif == "latérale" else 0.0
    with pytest.raises(RosInvalid) as err:
        couche.move_base(vx, wz, duree, linear_y=vy)
    assert motif in str(err.value)
    assert couche.appels == [], "un refus ne doit rien publier"


def test_vitesse_nulle_est_refusee(couche):
    """Une rafale nulle n'est pas un déplacement : elle n'a pas de sens et masquerait un bug."""
    with pytest.raises(RosInvalid):
        couche.move_base(0.0, 0.0, 1.0)
    assert couche.appels == []


# ── point d'entrée en ligne de commande (mêmes bornes, justification obligatoire) ──────────

def test_cli_refuse_sans_justification(capsys):
    from bridge_mcp import cli_move

    assert cli_move.main(["--vx", "0.04", "--dur", "1.0"]) == 2
    assert "justification" in capsys.readouterr().err


def test_cli_dry_run_ne_publie_rien_et_juge_les_bornes(capsys):
    from bridge_mcp import cli_move

    assert cli_move.main(["--vx", "0.04", "--dur", "1.0", "--justification", "essai",
                          "--dry-run"]) == 0
    assert "conformes" in capsys.readouterr().out
    assert cli_move.main(["--vx", "0.30", "--dur", "1.0", "--justification", "essai",
                          "--dry-run"]) == 3
    assert "HORS BORNES" in capsys.readouterr().out


def test_cli_refus_hors_bornes_par_le_validateur(capsys, monkeypatch):
    """Le CLI ne réimplémente pas les bornes : le refus vient de ros_layer, avec sa raison."""
    from bridge_mcp import cli_move

    assert cli_move.main(["--vx", "0.30", "--dur", "1.0", "--justification", "essai",
                          "--journal", "/tmp/jamais_ecrit.csv"]) == 3
    assert "linéaire" in capsys.readouterr().err
