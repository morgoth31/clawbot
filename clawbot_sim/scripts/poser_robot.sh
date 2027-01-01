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

controleurs_visibles() {
    # « Publisher count: 0 » est le cas du pont seul ; un modèle chargé en publie au moins un.
    ros2 topic info /joint_states 2>/dev/null | grep -qE "Publisher count: *[1-9]"
}

horodate "début : monde=$MONDE nom=$NOM tentatives=$TENTATIVES délai=${DELAI_TENTATIVE}s échéance=${ECHEANCE}s"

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
    horodate "essai $essai : create (délai ${DELAI_TENTATIVE}s)"
    timeout "$DELAI_TENTATIVE" ros2 run ros_gz_sim create -world "$MONDE" -file "$FICHIER" \
        -name "$NOM" -x 0 -y 0 -z 0.01 >/dev/null 2>&1 || horodate "essai $essai : create sans réponse"
    sleep 1
    if modele_visible; then
        horodate "modèle $NOM posé dans le monde $MONDE (essai $essai, liste des modèles)"
        exit 0
    fi
    if controleurs_visibles; then
        horodate "modèle $NOM posé dans le monde $MONDE (essai $essai, /joint_states publiés)"
        exit 0
    fi
    horodate "essai $essai : modèle absent et aucun /joint_states"
done

horodate "échec : le modèle $NOM n'est pas dans le monde $MONDE après $TENTATIVES essais"
ign model --list 2>&1 | head -5 >&2 || true
ros2 topic info /joint_states 2>&1 | head -3 >&2 || true
exit 1
