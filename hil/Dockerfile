# Image HIL du robot — côté robot, pour la station comme pour le Jetson (aarch64).
#
# Ce qui change par rapport à docs/hil/conteneur-hil.md, et pourquoi :
#
#   1. ROS_AUTOMATIC_DISCOVERY_RANGE n'existe pas dans Humble (il apparaît avec Iron).
#      Le retirer évite une variable qui ne fait rien et ferait croire à un réglage.
#
#   2. CYCLONEDDS_URI ne sert à rien sans RMW_IMPLEMENTATION=rmw_cyclonedds_cpp : sans
#      lui, le RMW reste Fast DDS, qui ignore le fichier XML. Les DEUX côtés utilisent
#      donc Cyclone DDS : cette image-ci, et le conteneur de la station (voir bloc 7).
#
#   3. Le Jetson a deux adresses dans le même sous-réseau (câble eno1 .29, Wi-Fi .47) :
#      sans interface imposée, DDS peut sortir par le Wi-Fi et la latence dépend du
#      hasard. Le fichier DDS fixe eno1.
#
# Correction du plan (bloc 6) : le code N'EST PAS compilé dans l'image. Les paquets
# `clawbot_*` viennent du dépôt monté — que le conteneur lit en lecture seule — et l'image
# ne porte que la pile ROS et ses dépendances. Compiler dans l'image aurait figé une copie
# du code dans une couche, et le conteneur n'aurait plus tourné le code du dépôt : la
# preuve « arbre en lecture seule » aurait été vraie tout en étant trompeuse.
#
# Aucun --device, aucun --privileged, aucun /dev, domaine 30 : voir hil/entree.sh.
FROM ros:humble-ros-base

ENV DEBIAN_FRONTEND=noninteractive \
    RMW_IMPLEMENTATION=rmw_cyclonedds_cpp \
    ROS_DOMAIN_ID=30 \
    ROS_LOCALHOST_ONLY=0 \
    HOME=/tmp

# La pile « côté robot » du partage HIL. Pas de ros_gz_bridge : la simulation reste sur la
# station, et cette image ne doit pas pouvoir en lancer une par accident.
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
        ros-humble-rmw-cyclonedds-cpp \
        ros-humble-robot-localization \
        ros-humble-robot-state-publisher \
        ros-humble-controller-manager \
        ros-humble-ros2-control \
        ros-humble-nav2-bringup \
        ros-humble-slam-toolbox \
        ros-humble-xacro \
        ros-humble-control-msgs \
        ros-humble-trajectory-msgs \
        ros-humble-moveit-msgs \
        ros-humble-vision-msgs \
        ros-humble-tf2-geometry-msgs \
        ros-humble-cv-bridge \
        ros-humble-rmw-fastrtps-cpp \
        python3-yaml python3-jsonschema python3-opencv python3-numpy \
        python3-colcon-common-extensions \
        iproute2 iputils-ping procps \
    && rm -rf /var/lib/apt/lists/*

# Le fichier DDS fixe l'interface du câble. Le nom d'interface est paramétrable par
# l'environnement au lancement, mais le défaut est celui mesuré sur le Jetson.
COPY cyclonedds-hil.xml /etc/cyclonedds-hil.xml
ENV CYCLONEDDS_URI=file:///etc/cyclonedds-hil.xml

COPY entree.sh /opt/hil/entree.sh
COPY preuve_isolation.sh /opt/hil/preuve_isolation.sh
RUN chmod 0555 /opt/hil/entree.sh /opt/hil/preuve_isolation.sh

# Aucun utilisateur root à l'exécution : l'appelant passe --user 1000:1000.
ENTRYPOINT ["/opt/hil/entree.sh"]
