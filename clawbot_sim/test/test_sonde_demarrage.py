"""Trois états, jamais deux : vert, rouge, indéterminé.

Un capteur muet et un monde sans obstacle ne sont pas la même chose : `vide.sdf` ne rend que 36
retours sur 360 et c'est normal, il n'a qu'un mur. Un rayon `inf` n'est pas une panne.

L'odométrie est un cas particulier, mesuré le 2026-12-31 : l'`OdometryPublisher` de Gazebo n'émet que
lorsque la pose du modèle change. Au repos, l'éditeur existe et aucun message ne sort. Exiger un
message avant tout mouvement faisait échouer tous les démarrages sains ; on exige donc un **éditeur**,
et le scénario prouve les messages en mouvement.

Une capture incomplète est indéterminée — jamais verte : elle ne prouve rien.
"""
from clawbot_sim.sonde_demarrage import juger, PROFILS_MONDE, VERT, ROUGE, INDETERMINE


def releve(**kw):
    base = {"odom_messages": 0, "odom_editeurs": 1,
            "scan_messages": 10, "scan_editeurs": 1, "scan_valeurs": 360, "scan_nan": 0,
            "scan_frequence_hz": 9.0, "retours_valides": 360, "retours_total": 360,
            "modele_present": True, "horloge_simulee_s": 1.0}
    base.update(kw)
    return base


def test_piece_sain_est_vert():
    assert juger(releve(), "piece") == (VERT, "")


def test_odometrie_au_repos_avec_editeur_est_verte():
    # Cas réel : Gazebo ne publie l'odométrie qu'en mouvement. Un éditeur présent suffit au démarrage.
    assert juger(releve(odom_messages=0, odom_editeurs=1), "piece") == (VERT, "")
    assert juger(releve(odom_messages=7, odom_editeurs=1), "piece") == (VERT, "")


def test_capture_incomplete_est_indeterminee():
    r = releve()
    del r["scan_frequence_hz"]
    statut, motif = juger(r, "piece")
    assert statut == INDETERMINE and "scan_frequence_hz" in motif


def test_monde_non_declare_est_indetermine():
    statut, motif = juger(releve(), "monde_inconnu")
    assert statut == INDETERMINE and "profil" in motif


def test_odometrie_sans_message_ni_editeur_est_rouge():
    statut, motif = juger(releve(odom_messages=0, odom_editeurs=0), "piece")
    assert statut == ROUGE and "odometrie" in motif


def test_scan_sans_editeur_est_rouge():
    statut, motif = juger(releve(scan_messages=0, scan_editeurs=0), "piece")
    assert statut == ROUGE and "scan" in motif


def test_scan_editeur_present_sans_message_est_rouge():
    # Un LiDAR publie en continu : éditeur présent et zéro message en 6 s = chaîne cassée.
    statut, motif = juger(releve(scan_messages=0, scan_editeurs=1), "piece")
    assert statut == ROUGE and "message" in motif


def test_frequence_declaree_est_la_valeur_mesuree():
    """Dix démarrages du 2027-01-01 rendent 2,0 à 2,1 Hz. La valeur 8 Hz était inventée et faisait
    échouer dix démarrages parfaitement sains : une attente déclarée se mesure, elle ne s'estime pas."""
    assert PROFILS_MONDE["piece"]["frequence_hz"] == 2.0


def test_scan_deux_fois_plus_lent_que_declare_est_rouge():
    statut, motif = juger(releve(scan_frequence_hz=0.9), "piece")
    assert statut == ROUGE and "Hz" in motif


def test_scan_mesure_a_2_hz_est_vert():
    assert juger(releve(scan_frequence_hz=2.06), "piece") == (VERT, "")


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
    statut, motif = juger(releve(modele_present=False), "piece")
    assert statut == ROUGE and "modele" in motif


def _r(**kw):
    return releve(**kw)


def test_horloge_illisible_est_indetermine_pas_rouge():
    """Le 2027-01-01, un essai a conclu « horloge figée » alors que le monde tournait (RTF 0,958).

    Le topic d'horloge Gazebo n'avait rien rendu ; c'était une mesure manquante, pas une panne.
    Une capture incomplète ne doit jamais être rendue rouge.
    """
    releve = _r()
    releve["horloge_simulee_s"] = None
    statut, motif = juger(releve, "piece")
    assert statut == INDETERMINE
    assert "illisible" in motif


def test_horloge_a_zero_reste_rouge():
    releve = _r()
    releve["horloge_simulee_s"] = 0.0
    statut, motif = juger(releve, "piece")
    assert statut == ROUGE
    assert "figee" in motif
