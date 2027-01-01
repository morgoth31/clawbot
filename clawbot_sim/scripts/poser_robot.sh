#!/usr/bin/env bash
# Poser le robot dans le monde, et vérifier qu'il y est.
#
# `ros2 run ros_gz_sim create` peut répondre avant que le serveur Gazebo accepte la requête :
# le modèle n'apparaît alors jamais, et rien ne le signale. Le pont, lui, a déjà créé ses
# éditeurs ROS, donc `/odom` existe sans jamais publier — un « topic présent, zéro message ».
# D'où cette boucle : attendre le service, poser, puis relire la liste des modèles.
set -eo pipefail

MODELES=${1:?chemin des modèles}
# Le monde arrive ici sous la forme d'un fichier (`piece.sdf`) : le service Gazebo, lui,
# s'appelle /world/<monde>/create, sans extension. Passer « vide » en dur faisait poser le
# robot dans un monde absent dès qu'on changeait de monde — sans erreur, et sans /odom.
MONDE=${2:-vide.sdf}
MONDE=$(basename "$MONDE")
MONDE=${MONDE%.sdf}
NOM=${3:-clawbot}
# Quatrième argument : le fichier SDF à poser. Par défaut, l'ancien modèle écrit à la main.
# Le lancement passe désormais le SDF *généré* depuis le XACRO commun.
FICHIER=${4:-"$MODELES/$NOM/model.sdf"}

for essai in 1 2 3 4 5 6 7 8 9 10; do
    # La présence se vérifie dans la liste des modèles. Vérifier `/model/<nom>/` dans les topics
    # était un faux positif : `ros_gz_bridge` s'abonne à `/model/clawbot/cmd_vel`, annonce donc ce
    # topic, et cette version concluait « déjà présent » sans jamais poser le modèle — mesuré le
    # 2027-01-01 : topic présent, modèle absent, aucun `/lidar`, contrôleurs jamais chargés.
    if ign model --list 2>/dev/null | grep -q -- "$NOM"; then
        echo "modèle $NOM déjà présent dans le monde $MONDE"
        exit 0
    fi
    # /world/<monde>/create est un service *Gazebo*, pas un service ROS : `ros2 service
    # list` ne le montre jamais. C'est `ign service -l` qui le voit.
    if ign service -l 2>/dev/null | grep -q "/world/$MONDE/create"; then
        ros2 run ros_gz_sim create -world "$MONDE" -file "$FICHIER" \
            -name "$NOM" -x 0 -y 0 -z 0.01 >/dev/null 2>&1 || true
        sleep 1
        if ign model --list 2>/dev/null | grep -q -- "$NOM"; then
            echo "modèle $NOM posé dans le monde $MONDE (essai $essai)"
            exit 0
        fi
    fi
    sleep 2
done

echo "échec : le modèle $NOM n'est pas dans le monde $MONDE après 10 essais" >&2
ign model --list 2>&1 | head -5 >&2 || true
exit 1
