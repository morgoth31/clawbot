"""Lancement de la simulation : Gazebo Fortress, pont ROS, sûreté, exécutif.

Ce que ce fichier met en route, dans cet ordre :

  Gazebo Fortress        monde `vide`, modèle `clawbot` (base mécanum, LiDAR 360°, IMU)
  pont ros_gz_bridge     /scan /imu/data_raw /odom /joint_states /clock remontent ;
                         /cmd_vel_safe descend vers les roues, et rien d'autre
  robot_state_publisher  la description URDF, pour les repères et RViz
  arbitrator (S1)        l'arbitre de sûreté, avec sa table de priorités
  skill_server (S2)      le serveur d'actions : move_relative, rotate, wait, stop…
  capteurs_factices      tension, angles de bras, capacités — déclarés simulés
  RViz (option)          affichage, sur la station

La chaîne complète est donc celle du robot : skill_server -> /cmd_vel/skill -> S1 ->
/cmd_vel_safe -> pont -> roues simulées -> /odom -> mesure. Un « succeeded » sans
déplacement mesuré reste un échec.

Sans écran (`headless:=true`), Gazebo tourne en serveur seul : sa fenêtre Qt planterait.
Le rendu des capteurs, lui, passe par EGL et demande un GPU : lancer le conteneur avec
`--gpus all`, sinon le LiDAR ne publie rien.
"""
from __future__ import annotations

import os
import subprocess
import sys

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess, GroupAction, LogInfo,
                            RegisterEventHandler, TimerAction)
from launch.conditions import IfCondition, UnlessCondition
from launch.event_handlers import OnProcessExit
from launch.substitutions import IfElseSubstitution, LaunchConfiguration, PythonExpression
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.actions import Node
from clawbot_sim.geometrie_base import parametres_reflexe

RACINE_DEPOT = "/ws"
SORTIE_MODELE = "/tmp/clawbot_modele"
# Mesure D1 : la même session avec et sans capteurs, sans changer de code entre deux mesures.
# Le modèle est généré au chargement du fichier de lancement, donc la valeur est lue dans
# l'environnement (CLAWBOT_CAPTEURS=false) et non dans un argument de lancement, qui n'est pas
# encore résolu à cet instant.
CAPTEURS_SIM = os.environ.get("CLAWBOT_CAPTEURS", "true").lower()
def _moteurs() -> str:
    """Source de la consigne moteur, lue AVANT la resolution des arguments.

    `safe` : le pont ecoute /cmd_vel_safe, comme toujours. `mcu` : il ecoute la sortie de
    `mcu_simule` (/sim/cmd_vel_moteurs), qui coupe les moteurs apres cmd_timeout_s sans
    consigne — c'est le chemin du HIL et du banc « S1 tue en route » (bloc 5).
    """
    for argument in sys.argv:
        if argument.startswith("moteurs:="):
            return argument.split(":=", 1)[1].strip()
    return os.environ.get("CLAWBOT_MOTEURS", "safe")


MOTEURS_MCU = _moteurs() == "mcu"

RENDU_FLAGS = (["--headless-rendering"]
               if os.environ.get("CLAWBOT_HEADLESS_RENDERING", "false").lower() == "true"
               else [])


def _pose_initiale() -> str:
    """Pose initiale des articulations au chargement, lue AVANT la résolution des arguments.

    Le modèle est généré au chargement du fichier de lancement (voir CAPTEURS_SIM plus
    haut) : un `LaunchConfiguration` n'est pas encore résolu à cet instant. Deux sources,
    dans cet ordre : `pose_initiale:=valeur` sur la ligne de commande de `ros2 launch`
    (c'est ce que passe essai_sil.sh), sinon la variable d'environnement POSE_INITIALE,
    sinon `zero`. L'argument de lancement du même nom est déclaré pour l'aide et la
    cohérence ; c'est cette fonction qui alimente le générateur.
    """
    for argument in sys.argv:
        if argument.startswith("pose_initiale:="):
            return argument.split(":=", 1)[1]
    return os.environ.get("POSE_INITIALE", "zero")


def _lire(chemin: str, repli: str) -> str:
    """Lit un fichier du dépôt, avec un repli explicite pour un clone installé ailleurs."""
    for candidat in (chemin, repli):
        if candidat and os.path.exists(candidat):
            with open(candidat, "r", encoding="utf-8") as flux:
                return flux.read()
    raise FileNotFoundError(chemin)



# --- partage station / robot (bloc 4) -------------------------------------------------
# `cote:=tout` lance exactement ce qui était lancé avant ; `station` et `robot` se partagent
# la même liste, sans doublon (voir clawbot_sim/cotes.py et test_cotes.py).
def _si(cote):
    return IfCondition(PythonExpression(
        ["'", LaunchConfiguration("cote"), "' == 'tout' or '",
         LaunchConfiguration("cote"), "' == '", cote, "'"]))


def generate_launch_description() -> LaunchDescription:
    partage_sim = get_package_share_directory("clawbot_sim")
    manifeste_sim = os.path.join(get_package_share_directory("clawbot_capabilities"),
                                 "config", "capabilities_sim.yaml")
    registre = os.path.join(get_package_share_directory("clawbot_executive"),
                            "config", "skills.yaml")
    # Monde par défaut : vide. `monde:=piece.sdf` charge la salle fermée de l'étape 3,
    # indispensable dès qu'on cartographie (un seul mur ne fait pas une carte).
    monde = LaunchConfiguration("monde")
    modeles = os.path.join(os.path.dirname(partage_sim), "..", "..", "..",
                           "clawbot_sim", "models")
    if not os.path.isdir(modeles):
        modeles = os.path.join(RACINE_DEPOT, "clawbot_sim", "models")
    # Le fichier de l'EKF est celui du robot, pas une copie de simulation : c'est le même
    # filtre, avec les mêmes cadences et les mêmes rejets. Une copie divergerait en silence.
    chemin_ekf = os.path.join(RACINE_DEPOT, "config", "ekf.yaml")
    if not os.path.exists(chemin_ekf):
        chemin_ekf = os.path.join(os.path.dirname(partage_sim), "..", "..", "..", "..",
                                  "config", "ekf.yaml")
    chemin_ekf = os.path.abspath(chemin_ekf)

    nom_pont = "pont_mcu.yaml" if MOTEURS_MCU else "pont.yaml"
    pont = os.path.join(os.path.dirname(partage_sim), "..", "..", "..",
                        "clawbot_sim", "config", nom_pont)
    if not os.path.exists(pont):
        pont = os.path.join(RACINE_DEPOT, "clawbot_sim", "config", nom_pont)
    # Le monde est un argument : on joint le dossier d'installation et le nom demandé.
    chemin_monde = [os.path.join(partage_sim, "worlds") + os.sep, LaunchConfiguration("monde")]

    # Les plugins *système* de ROS (gz_ros2_control) vivent dans /opt/ros/<distro>/lib, que
    # Gazebo n'explore pas. Sans cette variable, le plugin n'est pas trouvé, le gestionnaire
    # de contrôleurs n'existe pas, et aucune commande de bras n'aboutit — sans autre
    # message que « couldn't find shared library » dans le journal de Gazebo.
    # Les maillages sont référencés en `package://…`, que la conversion transforme en
    # `model://yahboomcar_description/…` : Gazebo résout ce schéma dans son chemin de
    # ressources. Sans le répertoire *parent* du paquet de description, le modèle se charge
    # sans ses maillages — sans erreur.
    partage_meshes = os.path.dirname(get_package_share_directory("yahboomcar_description"))
    env_gazebo = {
        "IGN_GAZEBO_RESOURCE_PATH": partage_meshes + os.pathsep + modeles,
        "GZ_SIM_RESOURCE_PATH": partage_meshes + os.pathsep + modeles,
        "IGN_GAZEBO_SYSTEM_PLUGIN_PATH": os.path.join(
            os.environ.get("ROS_DISTRO_LIB", "/opt/ros/humble"), "lib"),
        "GZ_SIM_SYSTEM_PLUGIN_PATH": os.path.join(
            os.environ.get("ROS_DISTRO_LIB", "/opt/ros/humble"), "lib"),
        # `SDF_PATH` et `IGN_FILE_PATH` ne sont pas lus par notre code : ils sont déclarés ici
        # vides pour que le serveur les *remplace* au lieu de les *ajouter*.
        #
        # `gz-sim` les écrit lui-même au démarrage : `Server::Server` construit d'abord
        # `ServerPrivate` (donc le `transport::Node`, donc le fil de réception de la découverte),
        # puis appelle `addResourcePaths()` (src/Util.cc), qui fait trois `setenv` — SDF_PATH,
        # IGN_FILE_PATH, IGN_GAZEBO_RESOURCE_PATH. Mesuré le 2027-01-01 : ces écritures ont lieu
        # 139 ms après le démarrage du processus, alors que sept fils tournent déjà.
        #
        # Or `setenv` qui *ajoute* une variable peut réallouer le tableau `environ` et libérer
        # l'ancien, tandis que `getenv` le parcourt sans verrou depuis le fil de découverte
        # (`Discovery::Version()` lit IGN_TRANSPORT_TOPIC_STATISTICS). Un lecteur qui marche sur le
        # tableau libéré produit exactement la pile du plantage observé sur l'essai 60 :
        # #0 getenv, #1 transport::env, #2-#5 Discovery, fil de réception, exit code -11.
        # Déclarer les variables à l'avance transforme l'ajout en remplacement, ce qui ne réalloue
        # plus le tableau. Mesure d'acceptation : plus aucun `setenv-ajoute` dans le journal du
        # serveur (clawbot_sim/docker/journal_env.c, LD_PRELOAD), seulement des remplacements.
        "SDF_PATH": os.environ.get("SDF_PATH", ""),
        "IGN_FILE_PATH": os.environ.get("IGN_FILE_PATH", ""),
    }
    parametres_s1 = os.path.join(os.path.dirname(partage_sim), "..", "..", "..",
                                 "clawbot_safety", "config", "arbitrator.yaml")
    if not os.path.exists(parametres_s1):
        parametres_s1 = os.path.join(RACINE_DEPOT, "clawbot_safety", "config",
                                     "arbitrator.yaml")
    config_depot = os.path.join(RACINE_DEPOT, "config")
    poses = os.path.join(config_depot, "arm_poses.yaml")
    preconditions = os.path.join(config_depot, "preconditions.yaml")
    bail = "/tmp/clawbot_sim_bail.json"

    # Description commune : le XACRO est la seule source, le SDF de Gazebo en est dérivé par
    # le convertisseur officiel. Générer ici, avant tout, garantit que Gazebo, RViz et
    # robot_state_publisher reçoivent exactement la même géométrie.
    generateur = os.path.join(os.path.dirname(partage_sim), "..", "..", "..",
                              "clawbot_sim", "scripts", "generer_modele.py")
    if not os.path.exists(generateur):
        generateur = os.path.join(RACINE_DEPOT, "clawbot_sim", "scripts",
                                  "generer_modele.py")
    controleurs_yaml = os.path.join(os.path.dirname(partage_sim), "..", "..", "..",
                                    "clawbot_sim", "config", "controleurs.yaml")
    if not os.path.exists(controleurs_yaml):
        controleurs_yaml = os.path.join(RACINE_DEPOT, "clawbot_sim", "config",
                                        "controleurs.yaml")
    modele_sdf = os.path.join(SORTIE_MODELE, "modele.sdf")
    pose_initiale = _pose_initiale()
    if pose_initiale not in ("zero", "transport"):
        raise RuntimeError(f"pose_initiale inconnue : {pose_initiale}")
    generation = subprocess.run(
        [sys.executable, generateur, "--sortie", SORTIE_MODELE, "--backend", "sim",
         "--collisions", "primitives", "--capteurs", CAPTEURS_SIM,
         "--controleurs", controleurs_yaml, "--pose-initiale", pose_initiale]
        + (["--sans-sdf"] if "cote:=robot" in sys.argv else []),
        capture_output=True, text=True)
    if generation.returncode != 0:
        raise RuntimeError("génération de la description échouée :\n"
                           + (generation.stdout or "") + (generation.stderr or ""))
    description = _lire(os.path.join(SORTIE_MODELE, "modele.urdf"),
                        os.path.join(SORTIE_MODELE, "modele.urdf"))
    # Le bloc <ros2_control> est désormais dans le XACRO, conditionné par `backend:=sim` :
    # plus d'injection de texte dans le lancement, donc plus de risque de divergence entre
    # la description publiée et celle que le plugin lit.
    description_publiee = description
    # Le réflexe a besoin de la pose du LiDAR et de l'enveloppe : sans capteurs dans la
    # description, il n'a rien à protéger et le nœud refuserait de démarrer. On le constate
    # ici au lieu de faire échouer tout le lancement — c'est ce qui permet de mesurer une
    # session sans capteurs pour distinguer le coût du rendu de celui de la physique.
    try:
        geometrie_reflexe = parametres_reflexe(description)
        reflexe_possible = bool(geometrie_reflexe)
    except (ValueError, KeyError) as erreur:
        print(f"[sim] réflexe non lancé : {erreur}")
        geometrie_reflexe = {}
        reflexe_possible = False

    rviz = LaunchConfiguration("rviz")
    headless = LaunchConfiguration("headless")
    jeton = LaunchConfiguration("jeton_operateur")
    reflexe_actif = LaunchConfiguration("reflexe_actif")
    backend = LaunchConfiguration("backend")
    # Conditions composées : launch n'a pas de « et » entre conditions, seulement la
    # substitution Python. `headless` arrive ici en texte ("true"/"false").
    backend_sim = PythonExpression(["'", backend, "' == 'sim'"])
    gazebo_gui = PythonExpression(
        ["'", backend, "' == 'sim' and '", headless, "' == 'false'"])
    gazebo_serveur = PythonExpression(
        ["'", backend, "' == 'sim' and '", headless, "' == 'true'"])
    backend_factice = PythonExpression(["'", backend, "' == 'hil'"])
    horloge_simulee = PythonExpression(["'", backend, "' != 'robot'"])
    # `IfElseSubstitution` choisit une valeur de paramètre ; ParameterValue la type.
    sim_time = ParameterValue(IfElseSubstitution(horloge_simulee, "true", "false"),
                              value_type=bool)

    # `poser_robot` est nommé pour enchaîner le pont `/odom -> /odom_brut` APRES la pose :
    # démarré à t=0 avant `OdometryPublisher`, `ros_gz_bridge` manque sporadiquement
    # l'annonce Ignition Transport de `/odom` (`/odom_brut` muet alors qu'`ign /odom` vit).
    poser_robot = ExecuteProcess(
        cmd=["bash", os.path.join(RACINE_DEPOT, "clawbot_sim", "scripts",
                                  "poser_robot.sh"), modeles,
             LaunchConfiguration("monde"), "clawbot", modele_sdf],
        output="screen",
        condition=IfCondition(backend_sim),
    )
    pont_odom = ExecuteProcess(
        cmd=["ros2", "run", "ros_gz_bridge", "parameter_bridge",
             "/odom@nav_msgs/msg/Odometry[ignition.msgs.Odometry",
             "--ros-args", "-r", "/odom:=/odom_brut"],
        output="screen",
        condition=IfCondition(backend_sim),
    )

    return LaunchDescription([
        DeclareLaunchArgument("rviz", default_value="false",
                              description="ouvrir RViz2 (station avec écran)"),
        DeclareLaunchArgument("headless", default_value="true",
                              description="Gazebo sans interface graphique"),
        DeclareLaunchArgument(
            "odometrie", default_value="ekf",
            description="chaîne d'odométrie : ekf (contrat §3, exige robot_localization) "
                        "ou pont (mode dégradé, tf_odom recopie l'odométrie brute)"),
        DeclareLaunchArgument(
            "autorite", default_value="arbitre",
            description="qui publie /safety/state et /safety/reflex_permit : l'arbitre "
                        "historique (défaut) ou le nœud d'état de P2-01"),
        DeclareLaunchArgument("jeton_operateur", default_value="/tmp/clawbot_sim_jeton",
                              description="fichier du jeton qui autorise l'armement de S1"),
        # Tension vue par le robot simulé : c'est une grandeur de sécurité (sous 10,5 V deux
        # secondes, le réflexe plafonne à 0,10 m/s), donc elle doit être réglable pour être
        # démontrée — sans quoi on ne saurait pas si le plafond fonctionne.
        DeclareLaunchArgument("tension_v", default_value="12.4",
                              description="tension publiée par les capteurs simulés, en volts"),
        DeclareLaunchArgument(
            "reflexe_actif", default_value="true",
            description="le réflexe de translation prend /cmd_vel_safe ; S1 continue de "
                        "calculer et de publier son état, mais sur un topic de comparaison. "
                        "Vrai par défaut depuis T1.6 : les cinq mouvements de T0.4 ont été "
                        "rejoués sous les deux autorités et donnent les mêmes chiffres "
                        "(voir JOURNAL). S1 ne sera retiré qu'après revue."),

        # Trois modes, un seul fichier (§8 de la V3) : seule change la source des capteurs
        # et des moteurs. `sim` : Gazebo et le pont sur cette machine. `hil` : les mêmes
        # nœuds locaux, sans pilote matériel, alimentés par un backend factice.
        # Ce n’est PAS le HIL Jetson.
        # `robot` : aucun backend simulé, horloge réelle, pilotes réels côté robot.
        DeclareLaunchArgument("backend", default_value="sim",
                              description="sim | hil | robot"),
        DeclareLaunchArgument("monde", default_value="vide.sdf",
                              description="fichier de monde dans clawbot_sim/worlds"),
        # Pose articulaire posée au chargement par gz_ros2_control (étape 3.1) :
        # `transport` fait naître le robot dans la pose repos validée, `zero` (défaut)
        # le laisse toutes articulations à zéro. Le backend factice démarre déjà au
        # repos et ignore cet argument.
        DeclareLaunchArgument(
            "pose_initiale", default_value="zero",
            description="pose articulaire au chargement : zero | transport"),
        LogInfo(msg=["clawbot ", LaunchConfiguration("backend"),
                     " : S1 + réflexe + exécutif ; backend ",
                     IfElseSubstitution(PythonExpression(
                         ["'", LaunchConfiguration("backend"), "' == 'sim'"]),
                         "Gazebo (sim), ", "factice (hil / robot) ")]),
        DeclareLaunchArgument(
            "cote", default_value="tout",
            description="tout | station | robot — partage HIL des noeuds"),
        DeclareLaunchArgument(
            "moteurs", default_value="mcu" if MOTEURS_MCU else "safe",
            description="safe (pont sur /cmd_vel_safe) | mcu (pont sur /sim/cmd_vel_moteurs)"),

        GroupAction([
            ExecuteProcess(
                cmd=["ign", "gazebo", "-r", "-v", "2", chemin_monde],
                additional_env=env_gazebo,
                output="screen",
                condition=IfCondition(gazebo_gui),
            ),
            # `--headless-rendering` fait rendre par l'EGL device. Le commentaire d'origine affirmait que
            # le SceneBroadcaster ne répondait alors plus (state expiré, robot jamais posé) : mesuré le
            # 2027-01-01, c'était faux — l'ICD EGL NVIDIA n'était simplement pas monté, donc le rendu
            # retombait sur Mesa (logiciel). Avec l'ICD monté : 5/5 démarrages verts, 0 « Timed out
            # waiting for state », modèle posé, /scan 13,3-14,7 Hz (contre 1,9-2,1 Hz en logiciel).
            ExecuteProcess(
                cmd=["ign", "gazebo", "-s", "-r", "-v", "2"] + RENDU_FLAGS + [chemin_monde],
                additional_env=env_gazebo,
                output="screen",
                condition=IfCondition(gazebo_serveur),
            ),
    
            # Pont : une seule chose descend vers les roues, /cmd_vel_safe.
            ExecuteProcess(
                cmd=["ros2", "run", "ros_gz_bridge", "parameter_bridge", "--ros-args",
                     "-p", ["config_file:=", pont]],
                output="screen",
                # En hil, il n'y a pas de Gazebo à relier : le backend factice parle ROS
                # directement. C'est le « HIL sans pont » du §8.
                condition=IfCondition(backend_sim),
            ),
            Node(
                package="clawbot_sim",
                executable="scan_cadre",
                name="scan_cadre",
                output="screen",
                parameters=[{"use_sim_time": sim_time}],
                condition=IfCondition(backend_sim),
            ),
    
            # Perception : la balle rouge vue par la caméra couleur, située par la profondeur.
            # Elle tourne dans les trois backends (hil et robot ont aussi une caméra) ; en `sim`
            # elle trouve sa cible dans Gazebo.
            Node(
                package="clawbot_sim",
                executable="tf_odom",
                name="tf_odom",
                output="screen",
                parameters=[{"use_sim_time": sim_time, "sujet_entree": "/odom_raw",
                             "republier_odom": True}],
                condition=IfCondition(PythonExpression(
                    ["'", backend, "' == 'sim' and '", LaunchConfiguration("odometrie"),
                     "' == 'pont'"])),
            ),
    
            # Bras : la chaîne du robot, au nœud près qui tient la place du MCU. Le garde exige
            # /safety/state ; sans lui, aucune consigne n'atteint les servos.
            Node(
                package="clawbot_sim",
                executable="servos_simules",
                name="servos_simules",
                output="screen",
                parameters=[{"use_sim_time": sim_time}],
                condition=IfCondition(backend_sim),
            ),

            # Carte moteurs simulée (bloc 5, HIL) : elle tient la place du MCU, qui coupe les
            # moteurs après cmd_timeout_s sans consigne. En SIL le pont reçoit la consigne
            # directement ; en HIL, c'est ce noeud qui garantit que la base simulée s'arrête
            # si le câble tombe. Il compte en temps réel, pas en temps simulé.
            Node(
                package="clawbot_sim",
                executable="mcu_simule",
                name="mcu_simule",
                output="screen",
                parameters=[{"use_sim_time": False}],
                condition=IfCondition(backend_sim),
            ),
    
            # Backend factice : en hil, il tient la place de Gazebo — horloge, odométrie,
            # scan, IMU — et n'ouvre aucun chemin vers un moteur ou un servo.
            Node(
                package="clawbot_sim",
                executable="materiel_factice",
                name="materiel_factice",
                # `.get` : ce nœud n'est lancé qu'en backend factice, mais le dictionnaire est
                # construit au chargement du fichier ; une description sans IMU ne doit pas
                # faire échouer un lancement SIM où il ne démarre pas.
                parameters=[{"imu_vers_base": geometrie_reflexe.get("imu_vers_base", [])}],
                output="screen",
                condition=IfCondition(backend_factice),
            ),
    
            # Ce que Gazebo ne fournit pas, déclaré pour ce qu'il est : simulé.
            Node(
                package="clawbot_sim",
                executable="capteurs_factices",
                name="capteurs_factices",
                output="screen",
                parameters=[{"use_sim_time": sim_time,
                             "tension_v": LaunchConfiguration("tension_v"),
                             "mode": ParameterValue(IfElseSubstitution(
                                 backend_factice, "test", "sim"), value_type=str),
                             "mapping_bras": os.path.join(
                                 RACINE_DEPOT, "clawbot_arm_controller", "config",
                                 "arm_controller.yaml")}],
                condition=IfCondition(horloge_simulee),
            ),
    
            # Pose du robot dans le monde, et vérification qu'il y est. `create` peut répondre
            # avant que le serveur n'accepte la requête : le modèle n'apparaît alors jamais, et le
            # pont publie /odom dans le vide (topic présent, zéro message).
            TimerAction(period=4.0, actions=[poser_robot]),
            RegisterEventHandler(
                OnProcessExit(target_action=poser_robot, on_exit=[pont_odom]),
                condition=IfCondition(backend_sim),
            ),
    
            # Contrôleurs du bras et de la pince : chargés après la pose du modèle, sinon les
            # `spawner` attendent indéfiniment un gestionnaire qui n'existe pas encore.
            TimerAction(period=12.0, actions=[
                Node(
                    package="controller_manager",
                    executable="spawner",
                    arguments=["bras_controller", "pince_controller", "doigts_controller",
                               "--controller-manager", "/controller_manager",
                               # Le gestionnaire vit dans le processus de Gazebo : en rendu
                               # logiciel il lui faut plus de cinq secondes pour apparaître, et
                               # le `spawner` abandonne alors en silence (contrôleurs chargés
                               # mais inactifs, aucun mouvement du bras).
                               "--controller-manager-timeout", "120",
                               # Même raison pour la bascule elle-même : mesuré sur cet hôte
                               # (charge 5-6, rendu logiciel) « Switch controller timed out after
                               # 5.000000 seconds! » puis « Failed to activate controller :
                               # bras_controller » et le `spawner` meurt : la chaîne ne démarre
                               # pas du tout. 60 s est une attente de démarrage, pas un chien de
                               # garde : rien n'est publié et aucune sécurité n'est désarmée.
                               "--switch-timeout", "60",
                               # Et le délai d'attente de la RÉPONSE du service, distinct des deux
                               # autres : mesuré dans tests/frontiere/pince/sim.log, à 10 s le
                               # `spawner` abandonne l'appel alors que la bascule a déjà eu lieu —
                               # « Failed getting a result from ... switch_controller in 10.0
                               # (Attempt 1 of 3) », puis la reprise trouve « bras_controller is
                               # not inactive ... cannot be activated » et annule tout en STRICT.
                               # Le bras finit actif, la pince inactive : bascule partielle.
                               "--service-call-timeout", "60"],
                    output="screen",
                    condition=IfCondition(backend_sim),
                ),
            ]),
    
            # Pince articulée : SDFormat ne conserve pas <mimic>. Ce nœud recopie le doigt
            # moteur sur les cinq doigts asservis, avec les multiplicateurs lus dans la
            # description publiée. Sans lui, les mors ne se ferment pas.
            Node(
                package="clawbot_sim",
                executable="mimic_pince",
                name="mimic_pince",
                output="screen",
                parameters=[{"use_sim_time": sim_time}],
                condition=IfCondition(backend_sim),
            ),
        ], condition=_si("station")),

        GroupAction([
            Node(
                package="robot_state_publisher",
                executable="robot_state_publisher",
                output="screen",
                parameters=[{"robot_description": ParameterValue(description_publiee,
                                                                 value_type=str),
                             "use_sim_time": sim_time}],
            ),
    
            # S1 : l'arbitre. Les services d'armement ne sont ouverts qu'à l'opérateur, par un
            # jeton lu dans un fichier — même règle qu'en production.
            Node(
                package="clawbot_safety",
                executable="arbitrator",
                name="safety_arbitrator",
                condition=IfCondition(PythonExpression(
                    ["'", LaunchConfiguration("autorite"), "' == 'arbitre'"])),
                output="screen",
                parameters=[parametres_s1,
                            {"operator_token_file": jeton, "use_sim_time": sim_time}],
                # Remplacement démontré, pas suppression : S1 reste vivant, continue d'évaluer
                # ses protections et de publier /safety/state ; seule sa sortie de vitesse est
                # déviée pour que le réflexe pilote. On peut ainsi comparer les deux.
                # ⚠️ Un `if LaunchConfiguration(...)` en Python teste l'objet, pas sa valeur :
                # la condition est donc toujours vraie et S1 était remappé même en mode
                # observation — la base ne bougeait plus, sans erreur visible. IfElseSubstitution
                # est évalué au lancement, avec la valeur réelle de l'argument.
                remappings=[("/cmd_vel_safe",
                             IfElseSubstitution(reflexe_actif,
                                                "/s1/legacy/cmd_vel_safe",
                                                "/cmd_vel_safe"))],
            ),
    
            # P2-01 : le nœud d'état et de permis, sans aucune autorité de vitesse. Il remplace
            # l'arbitre pour /safety/state et /safety/reflex_permit quand `autorite:=etat`.
            Node(
                package="clawbot_safety",
                executable="authority",
                name="safety_state",
                output="screen",
                condition=IfCondition(PythonExpression(
                    ["'", LaunchConfiguration("autorite"), "' == 'etat'"])),
                parameters=[parametres_s1,
                            {"operator_token_file": jeton, "use_sim_time": sim_time,
                             # Banc : le même jeton sert à toute une série.
                             "jeton_usage_unique": False}],
            ),
    
            # S2 : le serveur d'actions.
            Node(
                package="clawbot_executive",
                executable="skill_server",
                name="skill_server",
                output="screen",
                parameters=[{
                    "use_sim_time": sim_time,
                    # Ces trois fichiers vivent à la racine du dépôt et ne sont installés par
                    # aucun paquet : les nommer évite le chemin par défaut, qui pointe dans
                    # l'arborescence d'installation et n'existe pas.
                    "arm_poses": poses,
                    "preconditions": preconditions,
                    "bail_state": bail,
                }],
            ),
    
            # Les processus sont lancés ici ; le gestionnaire observe les flux,
            # sans simuler un systemd ni démarrer des unités du robot physique.
            Node(
                package="clawbot_capabilities", executable="gestionnaire",
                name="capability_manager", output="screen",
                parameters=[{"backend": "observe", "manifest_path": manifeste_sim,
                             "autostart_always_on": False,
                             "periode_reconciliation_s": 0.5,
                             "use_sim_time": sim_time}],
                condition=IfCondition(horloge_simulee),
            ),
            Node(
                package="clawbot_executive", executable="mission_executive",
                name="mission_executive", output="screen",
                parameters=[{"registre": registre, "journal_dir": "/tmp/clawbot_sim_missions",
                             "use_sim_time": sim_time}],
                condition=IfCondition(horloge_simulee),
            ),
    
            # Réflexe de translation de S1, en observation : il lit /scan et /cmd_vel/skill et
            # publie /s1/reflex/decision. Il n'écrit pas sur /cmd_vel_safe tant que son
            # remplacement des protections de S1 n'a pas été démontré.
            Node(
                package="s1_reflexes",
                executable="reflex_translation_node",
                name="reflex_translation",
                output="screen",
                parameters=[geometrie_reflexe, {
                    "pilote": ParameterValue(reflexe_actif, value_type=bool),
                    "inf_est_absence_echo": True,
                    "use_sim_time": sim_time,
                }],
                condition=IfCondition(
                    PythonExpression(["'", str(reflexe_possible), "' == 'True'"])),
            ),
    
            # Le scan de Gazebo arrive avec un cadre scopé : on le recadre une fois, ici.
            Node(
                package="clawbot_sim",
                executable="perception_balle",
                name="perception_balle",
                output="screen",
                parameters=[{"use_sim_time": sim_time}],
            ),
    
            # L'arbre TF est celui du robot, et il n'y en a qu'un : /odom_raw + /imu/data_raw
            # entrent dans l'EKF, qui publie /odom et `odom -> base_footprint`. `tf_odom` recopiait
            # /odom en TF, ce qui doublait l'EKF dès qu'on en ajoutait un et laissait, sinon, une
            # odométrie qui n'était pas celle que le robot fusionne. Le mode `factice` le garde :
            # il n'a pas d'EKF.
            Node(
                package="robot_localization",
                executable="ekf_node",
                name="ekf_filter_node",
                output="screen",
                parameters=[chemin_ekf, {"use_sim_time": sim_time}],
                # Comme launch/ekf.launch.py : sans ce renommage, le filtre publie
                # /odometry/filtered et /odom n'existe pas.
                remappings=[("odometry/filtered", "odom")],
                condition=IfCondition(PythonExpression(
                    ["'", backend, "' == 'sim' and '", LaunchConfiguration("odometrie"),
                     "' == 'ekf'"])),
            ),
    
            # Mode dégradé, explicite : l'image de simulation ne fournit pas robot_localization.
            # Ce nœud publie /odom et `odom -> base_footprint` depuis l'odométrie brute, ce que le
            # contrat interdit. Il n'est lancé que si on le demande.
            Node(
                package="clawbot_safety",
                executable="arm_guard",
                name="arm_guard",
                output="screen",
                parameters=[{"use_sim_time": sim_time}],
                condition=IfCondition(backend_sim),
            ),
            Node(
                package="clawbot_arm_controller",
                executable="arm_trajectory_server",
                name="arm_trajectory_server",
                output="screen",
                parameters=[{"use_sim_time": sim_time},
                            {"servo_topic": "/arm/servo_cmd_req",
                             # Simulation seulement : un geste non arrivé doit échouer.
                             # Le délai est long car le serveur compte en temps réel et Gazebo peut
                             # tourner plus lentement ; l'action finit dès que la pose est atteinte.
                             "tolerance_arrivee_deg": 3.0,
                             "delai_arrivee_s": 20.0}],
                condition=IfCondition(backend_sim),
            ),
        ], condition=_si("robot")),

        GroupAction([
            TimerAction(period=4.0, actions=[
                Node(
                    package="rviz2",
                    executable="rviz2",
                    name="rviz2",
                    output="screen",
                    arguments=["-d", os.path.join(os.path.dirname(partage_sim), "..", "..",
                                                  "..", "rviz", "clawbot.rviz")],
                    parameters=[{"use_sim_time": sim_time}],
                    condition=IfCondition(rviz),
                ),
            ]),
        ], condition=_si("tout")),
    ])
