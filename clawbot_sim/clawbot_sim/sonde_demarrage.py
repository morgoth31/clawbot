"""Jugement d'un démarrage de simulation : trois états, jamais deux.

Deux contrôles séparés, décidés par l'opérateur le 2027-01-01 :

  - santé du capteur : `/scan` porte 360 valeurs, aucune n'est NaN, des messages arrivent à la
    fréquence du profil ;
  - conformité du monde : le nombre de retours observé correspond à ce qui est **déclaré** pour ce
    monde, avec sa tolérance.

Un rayon sans obstacle (`inf`) n'est pas une panne : 36 retours sur 360 est la signature normale de
`vide.sdf`, qui ne contient qu'un mur.

L'odométrie est jugée sur son **éditeur**, pas sur ses messages : mesuré le 2026-12-31, l'
`OdometryPublisher` de Gazebo n'émet que lorsque la pose du modèle change. Au repos l'éditeur existe
et rien ne sort. Exiger un message avant tout mouvement faisait conclure « la base ne publie pas » sur
un démarrage parfaitement sain ; le scénario, lui, prouve les messages en mouvement.

Une capture incomplète est indéterminée — jamais verte : elle ne prouve rien, et un essai indéterminé
compte comme un échec dans une campagne.
"""
from __future__ import annotations

VERT = "vert"
ROUGE = "rouge"
INDETERMINE = "indetermine"

# Déclaré, jamais déduit du run qu'on juge.
#   piece : 360/360 retours et 2,0 à 2,1 Hz sur dix démarrages le 2027-01-01 (monde fermé, six murs).
#           Le rendu des capteurs n'est pas en mode « headless-rendering » : le commentaire du
#           lancement documente 1,5 Hz dans cette configuration et 10,5 Hz avec l'option, mais cette
#           option casse le SceneBroadcaster. 2,0 Hz est donc la cadence réelle du banc, pas un
#           objectif — une valeur déclarée se mesure, elle ne s'estime pas.
#   vide  : 36/360 mesuré une seule fois le 2026-12-31 — valeur provisoire, à confirmer par une
#           campagne sur ce monde avant de s'y fier.
PROFILS_MONDE = {
    "piece": {"retours": 360, "tolerance": 0, "frequence_hz": 2.0},
    "vide": {"retours": 36, "tolerance": 10, "frequence_hz": 2.0},
}

CHAMPS_REQUIS = ("odom_messages", "odom_editeurs", "scan_messages", "scan_editeurs",
                 "scan_valeurs", "scan_nan", "scan_frequence_hz", "retours_valides",
                 "retours_total", "modele_present", "horloge_simulee_s")


def juger(releve: dict, monde: str) -> tuple[str, str]:
    """Rend (statut, motif). Le motif n'est vide que si le statut est VERT."""
    manquants = [champ for champ in CHAMPS_REQUIS if champ not in releve]
    if manquants:
        return INDETERMINE, f"capture incomplete : {', '.join(manquants)}"

    profil = PROFILS_MONDE.get(monde)
    if profil is None:
        return INDETERMINE, f"aucun profil declare pour le monde {monde}"

    if releve["horloge_simulee_s"] is None:
        # Illisible n'est pas figé. Mesuré le 2027-01-01 : le topic d'horloge Gazebo n'a rien rendu
        # pendant que `/clock` ROS avançait (facteur temps réel 0,958) — le monde tournait.
        return INDETERMINE, ("horloge Gazebo illisible (transport muet) ; "
                             "a confirmer par /clock ROS et /stats")
    if releve["horloge_simulee_s"] <= 0.0:
        return ROUGE, "horloge simulee figee (/stats immobile)"
    # La présence se lit dans la liste des modèles, jamais dans les topics : le pont
    # `ros_gz_bridge` s'abonne à `/model/clawbot/cmd_vel` et annonce donc ce topic même quand
    # le modèle n'existe pas. Mesuré le 2027-01-01 : topic présent, modèle absent du monde.
    if not releve["modele_present"]:
        return ROUGE, "modele absent du monde (liste des modeles Gazebo)"

    # Odométrie : l'éditeur suffit au démarrage (elle n'émet qu'en mouvement).
    if releve["odom_messages"] <= 0 and releve["odom_editeurs"] <= 0:
        return ROUGE, "aucune odometrie : ni message ni editeur sur /odom"

    # Contrôle 1 : le capteur fonctionne.
    if releve["scan_messages"] <= 0:
        if releve["scan_editeurs"] <= 0:
            return ROUGE, "aucun scan : ni editeur sur /scan"
        return ROUGE, "aucun message de scan en 6 s malgre un editeur"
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
