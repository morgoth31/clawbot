# Retour arrière du Jetson — procédure écrite, non exécutée

Rédigée le 2027-01-01 après la bascule de l'arbre de travail du robot. **Rien de cette procédure
n'a été exécuté.** Elle est prête pour l'opérateur, au cas où le redémarrage des services avec le
code de `9f6bc79` se passerait mal.

## Ce qui a été fait, et quand

    ../../      19:27  arbre changé : 4bed855 (HEAD détaché) -> feat/carto-prehension
                19:27  6 entrées non suivies déplacées hors de l'arbre
                19:29  commit.env écrit : CLAWBOT_COMMIT=9f6bc79
                19:29  colcon build échoué (ROS non sourcé, ament_package introuvable)
                19:31  colcon build réussi : 22 paquets, 0 échec

Aucun service n'a été redémarré, aucun `daemon-reload`, aucun reboot. Les processus en cours
tournent donc toujours le binaire de `4bed855`.

## Les trois points de retour

| Point de retour | Où | Ce qu'il contient |
|---|---|---|
| Tag | `archive-v2/jetson/deploye-avant-2027-01-01` sur `github` (`morgoth31/clawbot`) | l'objet de tag `574f64b` pointe `4bed85540387b2591840c57de01f084f5b89ddd7`. Vérifié par `git ls-remote` |
| Branche locale de la station | `sauv-4bed855` dans `/home/omar/ws-sim` | le même commit, plus `robot/derive-2027-01` qui le contient aussi |
| Sauvegarde sur le robot | `/home/jetson/sauve-20270101-1927/` | `HEAD.txt` (`4bed855…`), `capabilities-modifie.diff` (23 lignes), `arbre-non-suivi.tgz` (32 entrées), `arbre/` avec les six entrées déjà extraites |

Le contenu de `arbre/`, tel qu'il a été sorti de l'arbre :

    s1_reflexes/                      192 Ko, la copie non suivie du paquet
    geometrie_base.py                 12 Ko
    reflexe_parametres_reel.py         8 Ko
    verifier_reflexe_reel.py           8 Ko   (136 lignes, plus ancien que le dépôt : 166)
    reflexe_reel.yaml                  4 Ko
    clawbot-reflexes.service           4 Ko   (sans EnvironmentFile, plus ancien que /etc)

## La procédure

À exécuter par l'opérateur, dans cet ordre. Les temps sont ceux mesurés le 2027-01-01.

**1. Arrêter les services qui lisent l'arbre.** Sans cela, un binaire est remplacé sous un processus
en cours.

    sudo systemctl stop clawbot-director clawbot-mission-executive clawbot-skill-server \
                      clawbot-reflexes clawbot-slam clawbot-ekf clawbot-description \
                      clawbot-lidar clawbot-wrist-camera clawbot-sentinel \
                      clawbot-health-monitor clawbot-capability-manager clawbot-docs \
                      clawbot-joy-teleop

Et le pilote matériel, qui lit lui aussi `install/` et que l'arrêt ci-dessus oubliait :

    SUDO_ASKPASS="$__hermes_sudo_dir/a" sudo "${__hermes_sudo_o[@]}" systemctl stop ros2-driver-node

**2. Rendre l'arbre à `4bed855`.**

    cd /home/jetson/clawbot
    git fetch --tags origin
    git checkout -B sauv-4bed855 archive-v2/jetson/deploye-avant-2027-01-01

Le `checkout` ramène les quatre fichiers que `4bed855` porte à la racine et que `9f6bc79` n'a pas
(`2026-12-08-fiche-rechargement-carte.md`, les deux « prompts P15 à P24 », `bilan_robot_2026-12-08.zip`).

**3. Remettre les entrées non suivies.** Elles sont dans `arbre/`, déjà extraites ; le `tar` ne sert
que si `arbre/` a disparu.

    b=/home/jetson/sauve-20270101-1927
    cp -a "$b/arbre/s1_reflexes"                 .
    cp -a "$b/arbre/geometrie_base.py"           clawbot_sim/clawbot_sim/
    cp -a "$b/arbre/reflexe_reel.yaml"           config/
    cp -a "$b/arbre/reflexe_parametres_reel.py"  scripts/
    cp -a "$b/arbre/verifier_reflexe_reel.py"    scripts/
    cp -a "$b/arbre/clawbot-reflexes.service"    services/

`cp -a` et non `mv` : la sauvegarde doit survivre à la restauration. Un `mv` vide le filet au
moment précis où l'on s'en sert, et une seconde tentative n'a plus rien à reprendre.

Variante par l'archive : `tar xzf "$b/arbre-non-suivi.tgz" -C /home/jetson/clawbot`, qui restaure les
mêmes chemins **plus** `clawbot_capabilities/config/capabilities.yaml` dans son état modifié
(décision C04). Attention : la branche porte déjà cette décision, l'écraser est inutile et
recréerait une modification non commitée.

**4. Recompiler.** Environ deux minutes pour 22 paquets, mesure du 2027-01-01.

    source /opt/ros/humble/setup.bash
    cd /home/jetson/clawbot
    colcon build

**5. Remettre la trace de commit.**

    cd /home/jetson/clawbot && ./deploy/ecrire_commit.sh      # réécrit commit.env

Après un retour à `4bed855`, la valeur écrite est `4bed855`, et le nœud de réflexe de `4bed855`
**n'affiche pas** cette trace : elle est apparue avec `8d50b83`. La ligne de démarrage ne dira donc
rien, ce qui est le comportement d'origine.

**6. Redémarrer les services**, dans l'ordre des dépendances.

    sudo systemctl start clawbot-description clawbot-lidar clawbot-ekf
    sudo systemctl start clawbot-slam clawbot-reflexes
    sudo systemctl start clawbot-wrist-camera clawbot-sentinel clawbot-health-monitor
    sudo systemctl start clawbot-capability-manager clawbot-docs clawbot-joy-teleop
    sudo systemctl start ros2-driver-node
    sleep 5
    SUDO_ASKPASS="$__hermes_sudo_dir/a" sudo "${__hermes_sudo_o[@]}" systemctl start clawbot-skill-server clawbot-mission-executive clawbot-director

**7. Vérifier.**

    cd /home/jetson/clawbot && git log --oneline -1        # doit dire 4bed855
    git status --porcelain                                 # doit lister les 6 entrées non suivies
    systemctl is-active clawbot-reflexes clawbot-director clawbot-slam
    ros2 topic info /servo_ctrl                            # 1 éditeur : la manette
    ros2 topic info /cmd_vel_safe                          # 1 éditeur : le réflexe
    ros2 topic info /safety/state                          # 0 éditeur, comme avant la bascule

## Le directeur ne démarrera pas non plus après un retour arrière

C'est le point le plus contre-intuitif, et il faut le lire avant de décider. L'unité
`clawbot-director.service` de `4bed855` porte déjà `Requires=clawbot-safety-arbitrator.service`,
et cette unité n'existe plus dans `/etc/systemd/system`. Revenir à `4bed855` ne rend donc pas le
directeur démarrable : il retombe sur la même dépendance absente. La seule différence est qu'en
`4bed855` la dépendance morte est la même qu'avant, alors qu'en `9f6bc79` elle est doublée d'un
bras muet.

Autrement dit : **le retour arrière rend le robot identique à ce qu'il était, y compris son
défaut de démarrage du directeur.** Il ne faut pas l'attendre comme une réparation.

## Ce que cette procédure ne répare pas

Le retour arrière rend le robot exactement tel qu'il était — donc avec ses trois défauts, qui ne
datent pas de la bascule : pas d'éditeur de `/safety/state` ni de `/safety/reflex_permit`,
`clawbot-director` qui exige une unité `not-found`, et 24 unités `systemd` symlinkées dans l'arbre
de travail. Il ne faut donc pas le lire comme une remise en état, mais comme un filet.

## Ce qu'il faut décider avant de redémarrer

Les unités installées sont des **liens** vers `/home/jetson/clawbot/services/*.service`. Un
`daemon-reload`, un reboot, ou le simple redémarrage d'une unité recharge sa définition **depuis
l'arbre courant**, c'est-à-dire depuis `9f6bc79`. C'est pourquoi le choix de la branche et le choix
du redémarrage ne peuvent pas être séparés : revenir à `4bed855` **avant** de redémarrer donne
l'ancien code et les anciennes unités, cohérents ; redémarrer depuis `9f6bc79` donne le nouveau code
et les nouvelles unités, dont `clawbot-director` qui ne démarrera pas.
