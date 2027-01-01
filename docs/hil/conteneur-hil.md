# Conteneur HIL sur le Jetson — inventaire et définition

État au 2027-01-01, 21 h 12 (Europe/Paris), **lecture seule** : aucune commande de cette page
n'a été exécutée sur le robot, à l'exception des lectures qui ont produit les valeurs
ci-dessous.

## 1. Inventaire mesuré du Jetson (`jetson@192.168.1.47`)

| Grandeur | Valeur mesurée | Source |
|---|---|---|
| Carte | L4T R36.4.7 (JetPack 6.2), noyau `5.15.148-tegra` | `/etc/nv_tegra_release`, `uname -r` |
| Docker | 29.3.0, `overlay2`, cgroup **v2** | `docker version`, `docker info` |
| Runtimes | `runc`, **`nvidia`** présent dans la liste `docker info` | `docker info --format` |
| Réseau filaire | `eno1` **up, 1000 Mb/s**, `192.168.1.29/24` | `ip -brief addr`, `/sys/class/net/*/speed` |
| Réseau sans fil | `wlP1p1s0` up, `192.168.1.47/24` | idem |
| Disque | 147 G, **103 G utilisés, 38 G libres (74 %)** | `df -h /` |
| Charge | 1,53 / 1,63 / 1,72 (8 cœurs) | `uptime` |
| Mémoire | 15 Gi au total, 3,8 Gi utilisés, **10 Gi disponibles** | `free -h` |
| Températures | 52,3 / 49,2 / 47,6 / 47,1 °C | `/sys/devices/virtual/thermal/*/temp` |
| Groupes de `jetson` | dans `docker`, `dialout`, `video`, `input` | `id` |
| Images Docker présentes | `searxng/searxng:latest`, `yahboomtechnology/ros-foxy-orbslam2:1.0.0` (10,9 G) | `docker images` |

### Paquets ROS présents et manquants

| Paquet | État | Conséquence |
|---|---|---|
| `robot_localization` | **présent** (`/opt/ros/humble`) | l'EKF du contrat peut tourner dans le conteneur HIL |
| `nav2_bringup`, `slam_toolbox`, `controller_manager`, `ros2_control` | présents | S1, exécutif et bras disposent de tout |
| `robot_state_publisher` | présent | l'arbre TF est complet |
| `explore_lite` | **absent** | l'exploration reste sur la station, ce qui est le partage prévu |
| `ros_gz_bridge` | **absent** | confirme que Gazebo et ses ponts vivent sur la station |

### Périphériques réels à ne pas atteindre

    /dev/ttyTHS1, /dev/ttyTHS2   root:dialout, 0660   (console série de la carte)
    /dev/ttyUSB0                 root:dialout, 0666   (MCU : base et servos)
    /dev/ttyUSB1                 root:dialout, 0777   (LiDAR)

`/dev/ttyUSB1` est en `0777` : **le mode du fichier n'offre aucune protection**. Seule
l'absence du nœud de périphérique dans le conteneur empêche de l'ouvrir.

## 2. Définition du conteneur

    docker run --rm -d --name clawbot-hil \
        --network host \
        --user 1000:1000 \
        -e ROS_DOMAIN_ID=30 \
        -e ROS_LOCALHOST_ONLY=0 \
        -e ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET \
        -e CYCLONEDDS_URI=file:///etc/cyclonedds-hil.xml \
        -e HOME=/tmp \
        -v /home/jetson/clawbot:/ws:ro \
        -v /home/jetson/hil/cyclonedds-hil.xml:/etc/cyclonedds-hil.xml:ro \
        -w /ws \
        --entrypoint /ws/hil/entree.sh \
        clawbot/hil:humble-2027-01-01

Ce qui **n'y est pas**, et c'est le point :

- aucun `--device` ;
- aucun `--privileged` ;
- aucun montage de `/dev`, ni de `/dev/ttyUSB*`, ni de `/dev/ttyTHS*` ;
- aucun montage de `/var/run/docker.sock` ;
- l'arbre du dépôt est monté **en lecture seule** : le conteneur ne peut pas modifier le code
  qu'il exécute ni les définitions d'unités.

`--network host` est nécessaire pour que DDS traverse le câble Ethernet ; il donne accès à la
pile réseau de l'hôte, **pas** aux périphériques. Le domaine 30 le sépare des processus du
domaine 28, qui continuent de tourner.

### Le fichier DDS, pour fixer l'interface

    <?xml version="1.0" encoding="UTF-8"?>
    <CycloneDDS xmlns="https://cdds.io/config">
      <Domain id="30">
        <General><Interfaces><NetworkInterface name="eno1"/></Interfaces></General>
        <Discovery>
          <ParticipantIndex>auto</ParticipantIndex>
          <MaxAutoParticipantIndex>32</MaxAutoParticipantIndex>
          <Peers><Peer address="192.168.1.x"/></Peers>
        </Discovery>
      </Domain>
    </CycloneDDS>

`192.168.1.x` est l'adresse de la station sur le câble : sans elle, deux machines d'un même
sous-réseau ne se trouvent pas de façon déterministe, et la latence dépend du hasard de la
découverte. Ce point est vérifié en C7, avec la mesure de latence, de gigue et de pertes.

## 3. Preuve d'isolation — à exécuter **dans** le conteneur, avant tout scénario

    # 1. aucun périphérique série, caméra ou manette
    test ! -e /dev/ttyUSB0 && test ! -e /dev/ttyUSB1 \
      && test ! -e /dev/ttyTHS1 && test ! -e /dev/ttyTHS2 \
      && echo "OK aucun peripherique serie"
    test ! -e /dev/video0 && echo "OK aucune camera"
    test ! -e /dev/input/js0 && echo "OK aucune manette"

    # 2. écrire dans l'arbre doit échouer
    ( echo x > /ws/.preuve-ecriture ) 2>/dev/null && echo "ECHEC arbre inscriptible" \
      || echo "OK arbre en lecture seule"

    # 3. le graphe du domaine 30 ne contient aucun nœud du domaine 28
    ros2 node list | grep -E "safety_arbitrator|reflex_translation|base_driver" \
      && echo "ECHEC fuite inter-domaines" || echo "OK domaine 30 isole"

    # 4. le domaine 28, lui, voit bien ses nœuds (vu de l'hôte, pas du conteneur)
    ROS_DOMAIN_ID=28 ros2 node list | head

La quatrième ligne se lance sur l'hôte, pas dans le conteneur : c'est le témoin qui prouve
que l'absence observée en 3 n'est pas due à un DDS muet.

## 4. Ce qui manque encore avant de lancer

1. **L'image** `clawbot/hil:humble-2027-01-01` n'existe pas : le Jetson n'a que `searxng` et
   une image Foxy. Il faut la construire sur place (base `ros:humble-ros-base` + 
   `robot_localization`, `nav2_bringup`, `slam_toolbox`, `clawbot_*`), soit environ 1,5 Go.
   Décision à prendre : construire sur le Jetson, ou exporter l'image depuis la station pour
   `linux/arm64`.
2. **Le partage exact** : Gazebo et les ponts sur la station (domaine 30, sous-réseau), S1,
   état de sûreté, exécutif, EKF et bras sur le Jetson. Les deux hôtes doivent voir le même
   domaine, avec `ROS_LOCALHOST_ONLY=0` des deux côtés — la station est aujourd'hui en
   `ROS_LOCALHOST_ONLY=1`, ce qui la rend invisible par construction.
3. **`./clawbot hil`** doit désigner ce conteneur, et l'ancien mode `materiel_factice`
   s'appeler `factice` (point 10 de la consigne). Non fait.

Rien de cette section n'a été exécuté : **arrêt demandé avant lancement.**
