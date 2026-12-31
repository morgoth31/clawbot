"""Jugement d'un démarrage de simulation : trois états, jamais deux.

Deux contrôles séparés, décidés par l'opérateur le 2027-01-01 :

  - santé du capteur : `/scan` est publié, il porte 360 valeurs, aucune n'est NaN, et sa fréquence
    atteint celle du profil ;
  - conformité du monde : le nombre de retours observé correspond à ce qui est **déclaré** pour ce
    monde, avec sa tolérance.

Un rayon sans obstacle (`inf`) n'est pas une panne : 36 retours sur 360 est la signature normale de
`vide.sdf`, qui ne contient qu'un mur. Confondre les deux faisait passer un monde vide pour une panne
de rendu.

Une capture incomplète est indéterminée — jamais verte : elle ne prouve rien, et un essai indéterminé
compte comme un échec dans une campagne.
"""
from __future__ import annotations

VERT = "vert"
ROUGE = "rouge"
INDETERMINE = "indetermine"

# Déclaré, jamais déduit du run qu'on juge.
#   piece : 360/360 mesuré le 2026-12-31 (monde fermé, six murs).
#   vide  : 36/360 mesuré une seule fois le 2026-12-31 — valeur provisoire, à confirmer par la
#           campagne de référence (tâche 2.8 du plan).
PROFILS_MONDE = {
    "piece": {"retours": 360, "tolerance": 0, "frequence_hz": 8.0},
    "vide": {"retours": 36, "tolerance": 10, "frequence_hz": 8.0},
}

CHAMPS_REQUIS = ("odom_messages", "scan_messages", "scan_valeurs", "scan_nan",
                 "scan_frequence_hz", "retours_valides", "retours_total",
                 "topics_modele", "horloge_simulee_s")


def juger(releve: dict, monde: str) -> tuple[str, str]:
    """Rend (statut, motif). Le motif n'est vide que si le statut est VERT."""
    manquants = [champ for champ in CHAMPS_REQUIS if champ not in releve]
    if manquants:
        return INDETERMINE, f"capture incomplete : {', '.join(manquants)}"

    profil = PROFILS_MONDE.get(monde)
    if profil is None:
        return INDETERMINE, f"aucun profil declare pour le monde {monde}"

    if releve["horloge_simulee_s"] <= 0.0:
        return ROUGE, "horloge simulee figee (/stats immobile)"
    if not releve["topics_modele"]:
        return ROUGE, "modele absent du monde (aucun topic /model/clawbot/)"
    if releve["odom_messages"] <= 0:
        return ROUGE, "aucune odometrie sur /odom pendant la fenetre"

    # Contrôle 1 : le capteur fonctionne.
    if releve["scan_messages"] <= 0:
        return ROUGE, "aucun scan publie"
    if releve["scan_valeurs"] != 360:
        return ROUGE, f"scan a {releve['scan_valeurs']} valeurs au lieu de 360"
    if releve["scan_nan"] != 0:
        return ROUGE, f"scan avec {releve['scan_nan']} valeurs NaN"
    if releve["scan_frequence_hz"] < profil["frequence_hz"] / 2.0:
        return ROUGE, (f"scan a {releve['scan_frequence_hz']:.1f} Hz, "
                       f"attendu ~{profil['frequence_hz']:.1f} Hz")

    # Contrôle 2 : le monde est bien celui qu'on croit.
    ecart = abs(releve["retours_valides"] - profil["retours"])
    if ecart > profil["tolerance"]:
        return ROUGE, (f"{releve['retours_valides']} retours dans {monde}, "
                       f"attendu {profil['retours']} +-{profil['tolerance']}")

    return VERT, ""
