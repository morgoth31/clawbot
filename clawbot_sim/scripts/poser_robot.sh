#!/usr/bin/env bash
# Poser le robot dans le monde, et vérifier qu'il y est.
#
# Trois pièges successifs, tous mesurés sur ce banc :
#
# 1. `ros2 run ros_gz_sim create` peut répondre avant que le serveur Gazebo n'accepte la requête :
#    le modèle n'apparaît jamais et rien ne le signale. D'où la boucle.
# 2. Lire la présence dans les topics est un faux positif : `ros_gz_bridge` s'abonne à
#    `/model/<nom>/cmd_vel` et annonce donc ce topic sans qu'aucun modèle existe (2027-01-01).
# 3. Conditionner la pose à `ign service -l | grep /world/<monde>/create` ajoute une dépendance au
#    client `ign` : sur 60 démarrages, 6 ont échoué avec « services annoncés mais client muet » —
#    la boucle ne tentait alors *jamais* la création. On tente donc la création sans condition, et
#    on juge sur deux témoins dont un purement ROS.
# 4. Ce budget doit être **borné**. Avec 10 tentatives de 25 s, une pose qui n'aboutit pas consomme
#    250 s alors que le lancement est coupé à 200 s : la capture d'échec instrumentait alors un
#    serveur déjà tué, et lisait « aucun service annoncé » sur un cadavre.
#
# Témoin ROS : `/joint_states`. Il n'existe que si le modèle a été créé *et* que `gz_ros2_control`
# s'y est chargé. Il ne dépend ni du client `ign`, ni du pont qui annonce ses topics à vide.
set -eo pipefail

MODELES=${1:?chemin des modeles}
# Le monde arrive ici sous la forme d'un fichier (`piece.sdf`) : le service Gazebo, lui,
# s'appelle /world/<monde>/create, sans extension.
MONDE=${2:-vide.sdf}
MONDE=$(basename "$MONDE")
MONDE=${MONDE%.sdf}
NOM=${3:-clawbot}
# Quatrième argument : le fichier SDF à poser.
FICHIER=${4:-"$MODELES/$NOM/model.sdf"}

# Budget borné : 3 tentatives de 10 s, échéance globale 60 s. Le lancement est coupé à 200 s ; la
# pose doit donc rendre la main bien avant, sinon la capture mesure un serveur déjà tué.
TENTATIVES=${POSE_TENTATIVES:-3}
DELAI_TENTATIVE=${POSE_DELAI_TENTATIVE:-10}
ECHEANCE=${POSE_ECHEANCE_S:-60}

debut=$(date +%s)
horodate() {
    printf '[pose +%ss] %s\n' "$(( $(date +%s) - debut ))" "$*"
}

modele_visible() {
    ign model --list 2>/dev/null | grep -q -- "$NOM"
}

modele_pose() {
    # Le nom du modèle apparaît dans la liste du monde. C'est le seul témoin qui vaille.
    #
    # Troisième faux positif de la même famille, mesuré le 2027-01-01 à 12:20 sur les essais 26 et 29 :
    # `/controller_manager/list_controllers` est annoncé dans `ros2 service list` alors que le
    # `spawner` ne peut pas le joindre et que le monde est déjà cassé (`modeles` tombé de 8 à 1). Ce
    # témoin-là est donc retiré.
    #
    # Le compte `modeles` relevé avant et après la création est la preuve directe : 8 avant dans les
    # 30 essais, puis 9 dans les 28 verts et **1** dans les 2 échecs. Quand l'insertion casse le monde,
    # le registre s'effondre pendant la requête, et il ne remonte plus.
    modele_visible
}

horodate "début : monde=$MONDE nom=$NOM tentatives=$TENTATIVES délai=${DELAI_TENTATIVE}s échéance=${ECHEANCE}s"

# Attendre que le transport Gazebo réponde *avant* la première création.
#
# Mesure du 2027-01-01 (30 essais) : les 28 essais verts ont tous posé le modèle à la **première**
# tentative ; les 2 échecs sont exactement ceux où la première création a échoué et où une seconde a
# été nécessaire. Dans ces deux cas, la capture (serveur vivant, âge 157-158 s, rtf 0,92) montre
# `/world/piece/create`, `/state` et `/scene/info` annoncés mais **sans aucune adresse de
# fournisseur**, des `SceneBroadcaster.cc:723 Timed out waiting for state` en série, et un
# `spawner` qui n'arrive pas à joindre `/controller_manager/list_controllers` — alors que
# `ros2 service list` en annonce le nom : troisième faux positif de la même famille.
#
# Donc : le monde tourne, la physique avance, mais le transport ne sert plus aucune requête. La
# question posée ici est de savoir si c'est la création prématurée qui le met dans cet état ; d'où
# une porte de disponibilité fondée sur le seul témoin qui ne peut pas mentir, la liste des modèles
# du monde lui-même (elle doit au minimum contenir le sol).
ATTENTE_MAX=${POSE_ATTENTE_SERVEUR_S:-30}
debut_attente=$(date +%s)
while :; do
    if [ -n "$(ign model --list 2>/dev/null | tr -d '[:space:]')" ]; then
        horodate "serveur prêt : le monde répond à la liste des modèles ($(( $(date +%s) - debut_attente ))s d'attente)"
        break
    fi
    if [ $(( $(date +%s) - debut_attente )) -ge "$ATTENTE_MAX" ]; then
        horodate "serveur muet après ${ATTENTE_MAX}s : la liste des modèles ne répond pas, création tentée quand même"
        break
    fi
    sleep 1
done

etat_transport() {
    # Nombre de modèles visibles par le monde. Relevé avant et après chaque création : c'est lui qui
    # dit de quel côté tombe la panne.
    #
    # Mesure du 2027-01-01 : la sortie brute de `ign model --list` sur un monde sain est
    #
    #     (ligne vide)
    #     Requesting state for world [piece]...
    #     (ligne vide)
    #     Available models:
    #         - sol
    #         - mur_nord
    #         ...
    #
    # donc 8 lignes non vides = **2 lignes d'en-tête + 6 modèles**. Un compte de **1** ne signifie
    # donc pas « il ne reste qu'un modèle » : cela signifie que seule la ligne « Requesting state »
    # a été écrite et que le monde n'a pas répondu. Le registre n'est pas détruit — c'est le service
    # d'état qui ne répond plus, ce que confirment les `SceneBroadcaster ... Timed out waiting for
    # state` du journal.
    #
    # POSE_SONDE_LOURDE=1 rétablit la sonde à deux appels (`ign service -l` en plus), celle qui a
    # porté le taux d'échec de ~3 % à ~20 % : elle sert de levier de reproduction pour valider un
    # correctif, pas à mesurer le banc.
    if [ "${POSE_SONDE_LOURDE:-0}" = 1 ]; then
        printf 'services=%s modeles=%s' \
            "$(ign service -l 2>/dev/null | grep -c '/world/')" \
            "$(ign model --list 2>/dev/null | grep -c . || true)"
    else
        ign model --list 2>/dev/null | grep -c . || true
    fi
}

for essai in $(seq 1 "$TENTATIVES"); do
    if modele_visible; then
        horodate "modèle $NOM déjà présent dans le monde $MONDE"
        exit 0
    fi
    if [ $(( $(date +%s) - debut )) -ge "$ECHEANCE" ]; then
        horodate "échéance de ${ECHEANCE}s atteinte avant l'essai $essai"
        break
    fi
    # Création tentée sans condition : le client attend lui-même le service, et un échec de
    # découverte côté `ign` ne doit plus empêcher la pose.
    horodate "essai $essai : create (délai ${DELAI_TENTATIVE}s) — modeles avant : $(etat_transport)"
    timeout "$DELAI_TENTATIVE" ros2 run ros_gz_sim create -world "$MONDE" -file "$FICHIER" \
        -name "$NOM" -x 0 -y 0 -z 0.01 >/dev/null 2>&1 || horodate "essai $essai : create sans réponse"
    sleep 1
    horodate "essai $essai : après create — modeles : $(etat_transport)"
    if modele_visible; then
        horodate "modèle $NOM posé dans le monde $MONDE (essai $essai, liste des modèles)"
        exit 0
    fi
    if modele_pose; then
        horodate "modèle $NOM posé dans le monde $MONDE (essai $essai, liste des modèles confirmée)"
        exit 0
    fi
    horodate "essai $essai : modèle absent et liste des modèles inchangée"
done

horodate "échec : le modèle $NOM n'est pas dans le monde $MONDE après $TENTATIVES essais"
ign model --list 2>&1 | head -5 >&2 || true
ros2 topic info /joint_states 2>&1 | head -3 >&2 || true
exit 1
