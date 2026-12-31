"""Trois états, jamais deux : vert, rouge, indéterminé.

Un capteur muet et un monde sans obstacle ne sont pas la même chose : `vide.sdf` ne rend que 36
retours sur 360 et c'est normal, il n'a qu'un mur. Un rayon `inf` n'est pas une panne. Une capture
incomplète ne prouve rien : elle est indéterminée, jamais verte.
"""
from clawbot_sim.sonde_demarrage import juger, VERT, ROUGE, INDETERMINE


def releve(**kw):
    base = {"odom_messages": 5, "scan_messages": 10, "scan_valeurs": 360, "scan_nan": 0,
            "scan_frequence_hz": 9.0, "retours_valides": 360, "retours_total": 360,
            "topics_modele": True, "horloge_simulee_s": 1.0}
    base.update(kw)
    return base


def test_piece_sain_est_vert():
    assert juger(releve(), "piece") == (VERT, "")


def test_capture_incomplete_est_indeterminee():
    r = releve()
    del r["scan_frequence_hz"]
    statut, motif = juger(r, "piece")
    assert statut == INDETERMINE and "scan_frequence_hz" in motif


def test_monde_non_declare_est_indetermine():
    statut, motif = juger(releve(), "monde_inconnu")
    assert statut == INDETERMINE and "profil" in motif


def test_sans_odometrie_est_rouge():
    statut, motif = juger(releve(odom_messages=0), "piece")
    assert statut == ROUGE and "odometrie" in motif


def test_scan_muet_est_rouge():
    statut, motif = juger(releve(scan_messages=0), "piece")
    assert statut == ROUGE and "scan" in motif


def test_scan_a_359_valeurs_est_rouge():
    statut, motif = juger(releve(scan_valeurs=359), "piece")
    assert statut == ROUGE and "359" in motif


def test_scan_avec_nan_est_rouge():
    statut, motif = juger(releve(scan_nan=4), "piece")
    assert statut == ROUGE and "NaN" in motif


def test_vide_avec_36_retours_est_vert():
    # Un rayon sans obstacle n'est pas une panne : signature normale d'un monde vide.
    assert juger(releve(retours_valides=36, retours_total=360), "vide") == (VERT, "")


def test_piece_avec_36_retours_est_rouge():
    statut, motif = juger(releve(retours_valides=36), "piece")
    assert statut == ROUGE and "36" in motif


def test_horloge_figee_est_rouge():
    statut, motif = juger(releve(horloge_simulee_s=0.0), "piece")
    assert statut == ROUGE and "horloge" in motif


def test_modele_absent_est_rouge():
    statut, motif = juger(releve(topics_modele=False), "piece")
    assert statut == ROUGE and "modele" in motif
