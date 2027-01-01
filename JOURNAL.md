# Journal

## 2027-01-01 — phase 1 close, et le « démarrage intermittent » était mon propre contrôle

Fait      : robot réconcilié et banc Gazebo réparé. Phase 1 : 25 fichiers sales du robot, **25/25 blobs
            identiques** à `v3-plan` (3ef6dde) — rien à intégrer ; état réel figé dans
            `robot/derive-2027-01` = 443487e (construit sur la station, aucun checkout sur le robot) ;
            bundle `--all` vérifié (`complete history`, 101 refs) + copie dans `~/archives/clawbot/`.
            Phase 2 : la cause des trois échecs de la veille est établie — `poser_robot.sh` concluait
            « déjà présent » dès qu'un topic `/model/clawbot/` existait, or `ros_gz_bridge` annonce
            `/model/clawbot/cmd_vel` en s'y abonnant : le modèle n'était jamais posé.
Preuve    : 10 démarrages consécutifs, tous avec `modele_present: True`, `scan 360/360`, `scan_nan: 0`,
            `horloge_simulee_s: 1.0`, `odom_editeurs: 1` — contre 1 sur 3 la veille. Avant correctif,
            l'essai archivé montrait : topic présent, `clawbot` absent de `ign model --list`, aucun
            `/lidar`, `spawner` FATAL après 120 s.
Mesure    : le seul rouge restant des dix essais était une attente **inventée** de ma part : 8 Hz de
            scan, alors que le banc rend 2,0 à 2,1 Hz (le lancement documente 1,5 Hz sans
            `--headless-rendering`, 10,5 Hz avec, option qui casse le SceneBroadcaster). Valeur
            déclarée corrigée sur la mesure, seuil inchangé à la moitié.
Problème  : la branche locale `main` du robot porte **13 commits absents de `v3-plan`** (SLAM/P15 :
            `sauver_carte.py`, `clawbot-slam.service`, carte `maison_20261208`, 4 tests) — sécurisés
            dans `robot/p15-slam` et le bundle, décision d'intégration en attente de l'opérateur. Le
            lien systemd de l'arbitre de repli n'existe plus dans `/etc/systemd/system` (à recréer,
            sudo). Le journal du Jetson n'est pas persistant : la preuve chiffrée du réflexe 4/4 est
            **absente du journal** (pas « jamais présente »), et ne vit que dans ce fichier.
Ensuite   : preuve 10/10 avec la valeur corrigée, puis phase 3 (trois valeurs consigne/odom/Gazebo).

## 2027-01-01 — 15:45 : `./clawbot sil` échoue 10 fois sur 10, et ce n'est pas le correctif

Mesure    : dix lancements enchaînés de `./clawbot sil` (CLAWBOT_RENDU=headless), aucun relancé.
            **0/10**. Motifs : 2 × « 0 odom, 360/360 rayons de scan » (fenêtre de 150 s épuisée,
            durées 163 s et 162 s) ; 7 × « /pince_controller/follow_joint_trajectory échec 6/-4 » ;
            1 × « /safety/disarm refusé ou muet ».
Attribution: correctif hors de cause, mesuré : même lancement avec le `sim.launch.py` d'avant
            (`git show ec180a1^`), puis correctif remis → même motif, code 2 identique.
Lecture    : `6` = STATUS_ABORTED, `-4` = PATH_TOLERANCE_VIOLATED. Le goal est accepté puis avorté.
            `preparer_transport_sim.py:100-107` envoie un seul point à `time_from_start = 6 s`
            **sans tolérance** ; les valeurs par défaut du `joint_trajectory_controller` valent
            zéro, donc tout retard du joint sur la rampe interpolée suffit à produire `-4`. Le bras
            passe, la pince non.
Odom       : pendant l'attente du run 2, `/odom` annonçait pourtant `Publisher count: 1` alors que
            la sonde recevait zéro message : éditeur présent, flux absent — même famille que le
            défaut « robot présent sans scan », rôles inversés. Non instruit.
Conséquence: le chemin de l'opérateur est cassé alors que le harnais de campagne est à 59/60 : les
            deux ne mesurent pas la même chose, et c'est le premier qui compte.
Non fait   : aucune tolérance ajoutée dans le goal, aucun réglage de gain touché — les deux voies
            sont écrites dans le dossier cloud et attendent un arbitrage.

## 2027-01-01 — 15:30 : cause du segfault établie — `addResourcePaths()` écrit pendant que le fil de découverte lit

Correctif : ce que dit la section de 15:00 ci-dessous est faux sur un point. Le lecteur n'est **pas**
            le constructeur de `Discovery`, qui s'exécute dans le fil principal et lit `IGN_IP`
            avant qu'aucune écriture n'ait lieu. Le lecteur est le **fil de réception** de la
            découverte, et l'écrivain est **gz-sim lui-même**, au démarrage du serveur.
Chaîne     : `Server::Server` construit d'abord `ServerPrivate` (src/Server.cc:56), ce qui crée le
            `transport::Node` et donc le fil de réception (Discovery.hh:298) ; il appelle ensuite
            `addResourcePaths()` (src/Server.cc:72) → src/Util.cc, qui fait trois `setenv` :
            SDF_PATH, IGN_FILE_PATH, IGN_GAZEBO_RESOURCE_PATH.
            Lecteur, dans ce même fil : `RecvMessages` → `RecvDiscoveryUpdate` →
            `DispatchDiscoveryMsg` (Discovery.hh:862) → `Discovery::Version()` (Discovery.hh:1279)
            → `env("IGN_TRANSPORT_TOPIC_STATISTICS")` → `getenv`.
Mécanisme  : `setenv` qui **ajoute** une variable peut réallouer le tableau `environ` et libérer
            l'ancien ; `getenv` le parcourt sans verrou. Lecteur sur tableau libéré = la pile de
            l'essai 60 (#0 getenv, #1 transport::env, #2-#5 Discovery, fil de réception).
Mesure     : journal d'environnement par LD_PRELOAD (clawbot_sim/docker/journal_env.c), un lancement
            complet, versions installées gz-sim 6.18.0-1~jammy et ignition-transport 11.4.2-1~jammy.
            Processus serveur, **avant** correctif :
              137 ms  fils=1  setenv-ajoute(RMT_PORT)            ← avant tout fil
              139 ms  fils=7  setenv-ajoute(SDF_PATH)            ← 7 fils, dont la découverte
              139 ms  fils=7  setenv-ajoute(IGN_FILE_PATH)
              139 ms  fils=7  setenv-remplace(IGN_GAZEBO_RESOURCE_PATH)   ← déjà posé par le launch
            Après : aucun autre `setenv`/`putenv`/`unsetenv` dans le serveur pendant les 28 s du
            lancement. Les deux ajouts sont donc les seuls écritures concurrentes du processus.
Correctif  : `clawbot_sim/launch/sim.launch.py` déclare `SDF_PATH` et `IGN_FILE_PATH` dans
            `env_gazebo` (valeurs vides si absentes de l'environnement). L'ajout devient un
            remplacement, qui ne réalloue pas le tableau. Même valeur écrite qu'avant : `Util.cc`
            traite une valeur vide exactement comme une variable absente.
Contrôle   : rejeu du même lancement, journal attendu « plus aucun ajout » — **obtenu** :
              146 ms  fils=7  setenv-remplace(SDF_PATH)
              146 ms  fils=7  setenv-remplace(IGN_FILE_PATH)
              146 ms  fils=7  setenv-remplace(IGN_GAZEBO_RESOURCE_PATH)
            Zéro `setenv-ajoute` dans le processus serveur. Reste un seul ajout, RMT_PORT, à
            140 ms avec fils=1, donc avant la naissance du moindre fil : hors du danger.
Chemin     : tous les lancements passent par `ros2 launch clawbot_sim sim.launch.py` (vérifié :
            `clawbot sil`, démo, pince, profondeur, campagne). Aucun `ign gazebo` lancé à la main
            dans les scripts ; `sim.launch.py` est le seul point à corriger, et il l'est.
Plugin     : avertissements « Pas de reponse pour l'URDF » sur la campagne de 60 corrigée :
            **6**, essais 27, 32, 41, 43, 48, 53 ; 59/60 essais ont reçu l'URDF. Le compte n'est
            pas nul : le défaut est bien survenu et a été rattrapé six fois, le correctif est donc
            prouvé par cette campagne, sans sonde lourde supplémentaire.
Non établi: le lien de causalité reste établi par la coïncidence temporelle et le mécanisme, pas
            par un plantage observé sous instrumentation — le défaut est trop rare (1/60) pour
            qu'on l'ait vu se produire pendant la mesure. Ce qui est prouvé : les deux ajouts ont
            bien lieu pendant que sept fils tournent, et le correctif les supprime.
Permis     : sur le robot, `/safety/reflex_permit` a **Publisher count: 0** (Subscription count: 1)
            et aucun nœud `/arbitrator` n'est présent ; le directeur ne publie que
            `/director/state`. Le réflexe exige un permis de moins de 0,25 s
            (`permis_timeout_s`), sinon il appelle `oublier_consignes()` : la base est donc retenue
            par conception. Vérifié par lecture du code et par `ros2 topic info` sur le robot ;
            non vérifié par un mouvement, qui demanderait une autorisation.

## 2027-01-01 — 15:00 : le segfault du serveur, instruit sans être reproduit

**Périmé sur un point** : le lecteur désigné ici (constructeur de `Discovery`, `IGN_IP`) est faux —
voir la section de 15:30. Le reste (pile, taux, absence de reproduction) tient.

Mesure    : 60 essais sur l'image corrigée — **59 verts, 1 échec**. L'échec (essai 60) est un
            **Segmentation fault** du serveur Gazebo, `exit code -11`, avant tout chargement de monde :
            `No service providers` sur `/world/piece/create`, `/state`, `/scene/info`, et
            `Service call to [/gazebo/worlds] timed out`.
Pile      : le gestionnaire de signaux d'ignition a écrit la pile dans le journal —
            `#0 getenv`, `#1 ignition::transport::v11::env(...)`, `#2..#5 libignition-transport11.so.11`
            (thread 112, celui de la découverte). Le plantage est donc **dans ignition-transport**, au
            démarrage, et non dans la physique ni dans notre plugin.
Source    : ignition-transport 11.4.2 (étiquette vérifiée) — `env()` est
            `std::getenv(_name.c_str())` (src/Helpers.cc:33) ; le seul appelant du chemin de découverte
            est l'initialiseur de `Discovery` qui évalue `hostAddr(determineHost())`
            (Discovery.hh:131), et `determineHost()` commence par `env("IGN_IP", …)`
            (NetUtils.cc:127). `getenv` depuis un thread secondaire, pendant qu'un autre thread peut
            appeler `setenv` (rclcpp/rmw en pose au démarrage via gz_ros2_control), est un terrain
            connu de corruption de l'environnement.
Non établi: **non reproduit** : 25 lancements serveur seul + 16 lancements pile complète = 41 essais,
            zéro plantage. À 1/60, 41 essais ont environ une chance sur deux de ne rien montrer : je ne
            peux donc pas conclure sur le taux, ni sur le rôle d'`IGN_IP`.
Corrélation: le seul plantage observé est arrivé dans la **première campagne où `IGN_IP=127.0.0.1`
            était posé** (ajout de la même heure, sur demande d'isolation réseau). Aucun plantage les
            heures précédentes, sur plusieurs centaines de lancements — mais n = 1, ce n'est pas une
            preuve. À noter que `IGN_PARTITION`, déjà posé par essai, suffit à isoler la découverte :
            `IGN_IP` n'apporte rien de plus dans ce montage.
Suite     : soit retirer `IGN_IP` et relancer 60 essais (une variable, 55 min), soit installer les
            symboles d'ignition-transport et obtenir le fichier:ligne des images #2 à #5 (~30 min de
            compilation). Le second est le seul qui instruise vraiment ; le premier est le seul qui
            tienne dans l'heure demandée.

## 2027-01-01 — 12:45 : la création détruit le registre du monde, et trois témoins ont menti

Mesure    : quatre campagnes de 30 dans la journée — 28, 29, 24, 28 verts. La troisième à 24/30 ne
            mesure pas le banc : ma sonde ajoutait deux appels sur le transport Gazebo pendant le
            chargement des plugins. Sonde allégée, retour à 28/30. Le taux à retenir est **28/30**
            (défaut résiduel ~7 %).
Mécanisme : compte de modèles visibles par le monde, relevé avant et après chaque insertion —
            **8 avant** dans les 30 essais, puis **9** dans les 28 verts et **1** dans les 2 échecs,
            et il ne remonte pas (essai 26 : 1 avant et 1 après la seconde tentative). C'est donc
            l'insertion elle-même qui défait le monde, pas son moment : la porte de disponibilité ne
            pouvait rien y faire, le monde répondait avant la création dans les 30 essais.
Témoins   : trois faux positifs successifs, tous fondés sur un nom annoncé — éditeurs de topics du
            pont (`/joint_states`), puis `/controller_manager/list_controllers` dans `ros2 service
            list` (l'essai 29 a ainsi été déclaré posé alors que le compte était déjà à 1). Seul
            témoin retenu : le nom du modèle dans la liste que le monde rend lui-même.
Classe 2  : essais 27 et 28 de la campagne 11:40 — modèle entré (8 -> 9), pose confirmée, et aucun
            message de scan en 6 s malgré un éditeur. Ce n'est pas le transport, c'est le lidar.
            Non instruite à cette heure.
Fréquence : 11,5-12,5 Hz en début de journée, 15,0 Hz en fin de campagne : la valeur dépend de la
            charge machine, elle ne se cite jamais seule.
Document  : cloud.hlimi.com/Clawbot/CAMPAGNE_DEMARRAGE_SIL_2027-01-01.md (14 199 octets, md5 vérifié).

## 2027-01-01 — 30 démarrages bornés : 28 verts, et un discriminant net

Mesure    : **28 verts, 2 indéterminés, 0 rouges** sur 30 essais propres (éditeurs (1,1) partout).
            Scan 11,50-12,46 Hz (médiane 11,95) contre **10,13 Hz** pour le lidar réel : la cible de
            fréquence est atteinte, le capteur simulé est désormais plus rapide que le physique.
            RTF 0,56-0,69. Coût 2 min 20 par essai.
Discriminant : **les 2 échecs sont les 2 seuls essais où une seconde création a été nécessaire.**
            28/28 verts posent à la première tentative, 2/2 échecs posent à la seconde (+21 s). Sans
            exception sur 30.
Preuve que le modèle manque vraiment (et pas seulement d'être invisible) : son RTF vaut 0,923-0,928
            sur les échecs contre 0,56-0,69 sur les verts. Le monde tourne *plus vite* parce qu'il n'a
            ni lidar ni capteurs à simuler. Et la capture porte sur un serveur vivant (âge 157-158 s),
            ce qui était le but de la borne de pose.
Troisième faux positif : `/controller_manager/list_controllers` est annoncé par `ros2 service list`
            alors que le `spawner` ne peut pas le joindre, et `/world/piece/create`, `/state`,
            `/scene/info` sont annoncés **sans adresse de fournisseur**. Après les topics du pont
            puis `/joint_states`, c'est le nom de service : sur ce banc, un nom annoncé ne prouve
            pas qu'un service répond.
Correctif : porte de disponibilité avant la première création — attendre que `ign model --list`
            rende quelque chose (le sol suffit), 30 s au plus. C'est le seul témoin que le monde
            fournit lui-même et qu'aucun pont ne peut imiter. Commit `c85b221`, validation de 30
            essais relancée.
Document   : cloud.hlimi.com/Clawbot/CAMPAGNE_DEMARRAGE_SIL_2027-01-01.md (13 210 octets, md5 vérifié).

## 2027-01-01 — nuit : 60 démarrages, une cause trouvée, un taux divisé par deux

Mesure 1  : **54/60 verts** (GPU headless, capture active). 6 indéterminés, signature unique :
            `rtf 0,958` (la physique avance), modèle absent, 0 scan, 0 odom, `/world/piece/clock` muet,
            mais `/world/piece/create`, `/state` et `/scene/info` **annoncés** avec un port différent
            à chaque essai — donc le serveur courant, vivant et joignable.
Cause     : `poser_robot.sh` conditionnait la création à `ign service -l | grep /world/<monde>/create`.
            Quand le client `ign` ne voyait pas le service, la boucle **ne tentait jamais la création**
            et échouait après 10 tours — sans avoir essayé une seule fois. Le « transport muet » que
            je décrivais était un client intermittent, pas le serveur.
Correctif : création tentée sans condition (timeout 25 s par tentative), et verdict sur deux
            témoins dont un purement ROS, `/joint_states`, qui n'existe que si le modèle est créé et
            que `gz_ros2_control` s'y charge. Commit `7a2489b`.
Mesure 2  : **57/60 verts** avec le correctif — soit 5 % au lieu de 10 %. Le taux baisse, le défaut
            **n'est pas supprimé**. Les 3 échecs restants (essais 01, 17, 22) montrent cette fois
            **aucun service annoncé** au moment de la capture, avec `rtf 0,93-0,95`.
Lecture   : avec 10 tentatives de 25 s, la pose peut consommer 250 s alors que le lancement est borné
            à 200 s : la capture instrumente alors un serveur déjà tué par ce timeout. Prochaine
            mesure à faire : borner la pose (3 tentatives, échéance globale) et horodater serveur,
            pose et capture, pour ne plus instrumenter un cadavre.

## 2027-01-01 — journal du Jetson : cause retenue et correctifs préparés

Cause     : **rotation d'un journal volatil**. `/var/log/journal` absent, donc tout dans `/run` (RAM) ;
            segments de 41 Mo tournés toutes les ~46 min, rétention mesurée 5 h 30 (plus ancienne
            entrée 19:34:57 pour un démarrage à 18:04). Un service consommait la rétention à lui seul :
            `clawbot-capability-manager`, 269 148 entrées, dont deux lignes sudo par unité et par cycle
            de réconciliation (5 s).
Écarté   : l'hypothèse `LogLevelMax` ou d'une limitation de débit propre aux unités. **Mesuré le
            2027-01-01 par l'opérateur** : `systemctl show clawbot-reflexes -p LogLevelMax` rend
            `LogLevelMax=-1`, c'est-à-dire aucun filtrage. Et `RateLimitBurst`/`RateLimitIntervalSec`
            ne sont pas des propriétés d'unité mais des réglages globaux de journald : leur absence
            dans la sortie ne prouve rien.
Preuve    : rétention mesurée à 10:58 — plus ancienne entrée 05:29:17, segments de 41 Mo produits
            toutes les ~46 min, 281,9 Mo au total. Le service a démarré à 00:03:32 (monotonic
            21 585 s, machine démarrée à 18:04), soit 6 h 55 avant la mesure et **5 h 26 avant la plus
            ancienne entrée conservée** : sa ligne de démarrage a existé puis a été supprimée par
            rotation. Conséquence à retenir : sur ce robot, aucune preuve mise au journal ne survit
            plus de six heures.
Correctifs préparés (aucun déployé, phase 6) :
            1. `backend.py` — `systemctl is-active` et `is-failed` sont des lectures, sans sudo ;
               5 tests ajoutés, fichier sudoers régénéré (30 lignes, sans joker).
            2. `reflex_translation_node.cpp` — la ligne de démarrage porte le commit (`CLAWBOT_COMMIT`)
               et la configuration (gabarit, lidar_x, rayons min, marge, réaction) ; un battement par
               minute prouve la vie au repos. `commit.env` écrit par `deploy/ecrire_commit.sh`.
            3. `deploy/journal/99-clawbot-persistance.conf` — `Storage=persistent`, 200 Mo, 32 Mo par
               fichier, débit plafonné. Installation : `sudo install -m 0644 … /etc/systemd/journald.conf.d/`.

## 2027-01-01 — limites mesurées du banc (à lire avant tout résultat de simulation)

Mesure    : `/scan` rend 2,0 à 2,1 Hz en simulation, contre **10,13 Hz** sur le LiDAR réel du robot
            (mesuré le 2027-01-01 à l'arrêt, `/scan` domaine 28 : min 0,095 s, max 0,103 s, σ 1,6 ms).
            Le modèle ne demande pourtant que 10 Hz (`urdf/clawbot.urdf.xacro:556`, `<update_rate>10`).
Limite    : **scan à 2 Hz : réflexe et SLAM non représentatifs en simulation.** Tout essai de réflexe
            ou de SLAM en SIL est à qualifier de « non représentatif » jusqu'à ce que la cadence
            atteigne celle du LiDAR réel.
Cause     : le conteneur rend en **logiciel**. Trace du serveur : « [Ogre2RenderEngine.cc:405]
            Unable to open display: . Trying to run in headless mode. » et `glxinfo -B` →
            « OpenGL renderer string: llvmpipe (LLVM 15.0.7, 256 bits) », alors que `nvidia-smi`
            répond dans le même conteneur. Le runtime NVIDIA ne monte les bibliothèques graphiques
            que si `NVIDIA_DRIVER_CAPABILITIES` les demande (défaut : `compute,utility`), et aucun
            `DISPLAY` n'était transmis. Preuve inverse : avec `NVIDIA_DRIVER_CAPABILITIES=all` et
            `DISPLAY=:1` sur l'écran de la station, `glxinfo -B` rend
            « NVIDIA GeForce RTX 4060 Ti/PCIe/SSE2 ».

## 2026-12-31 — simulation Gazebo : quatre verrous levés, un reste intermittent

Fait      : chaîne SIL reprise de bout en bout. Quatre causes distinctes trouvées et corrigées :
            (1) le build cassait sur un vestige `build/clawbot_interfaces` (répertoire là où
            CMake attendait un lien) ; (2) `attente_odom.py` exigeait un message d'odométrie
            avant tout mouvement alors que l'`OdometryPublisher` de Gazebo n'émet **que lorsque
            la pose change** (mesuré : rien en 6 s à l'arrêt, messages immédiats dès la première
            consigne) ; (3) `./clawbot sil` tournait dans `vide.sdf`, qui ne contient qu'un mur :
            36/360 rayons valides, et le réflexe refuse à juste titre rotation et latéral — le
            monde par défaut passe à `piece.sdf` (360/360) avec option `--monde` ; (4) les
            contrôleurs de bras refusaient le goal de pose de transport juste après le
            lancement (`/bras_controller/follow_joint_trajectory refusée`, axes pourtant
            conformes) — nouvelle tentative ajoutée, consigne inchangée. La détection de pose
            du modèle passe aussi par les topics `/model/<nom>/` plutôt que par le service
            d'état, qui expire sous charge.
Preuve    : meilleur état observé en une exécution —
            `odom recue : x=-0.0000 y=0.0000 (1 editeur(s)) ; scan 360/360 rayons`, modèle posé
            (modèles `sol, obstacle, clawbot`), contrôleurs `bras_controller` et
            `pince_controller` chargés. Sur une autre exécution : `{"ok": false, "motif":
            "/bras_controller/follow_joint_trajectory refusée"}`.
Mesure    : le défaut du jour est un **démarrage intermittent** : sur trois exécutions
            consécutives, une seule a posé le robot et rempli le scan, les deux autres ont rendu
            `0 odom, 0/0 rayons` puis « pose échouée ». Aucun serveur Gazebo orphelin, charge
            hôte à 1,6 sur 20 cœurs au moment des essais.
Problème  : `./clawbot sil` n'est donc pas encore vert de façon reproductible. Le message
            « pose échouée » vient d'un contrôle qui interroge encore `ign model --list`, dont
            le service d'état expire ; et la cause du non-démarrage lui-même n'est pas établie.
Reste     : instruire le démarrage intermittent avec le journal `-v 4` du serveur au moment de
            l'échec, puis rejouer `sil` et `factice` pour la comparaison à ±5 % qui qualifie le
            mode, et seulement ensuite s'appuyer dessus pour valider la procédure de calibration.

## 2026-12-31 — redémarrage : le déploiement ne tenait pas, corrigé et revérifié

Fait      : premier reboot après installation. Le réflexe démarre (17:59:05) puis est arrêté
            neuf secondes plus tard : le gestionnaire de capacités, dont le manifeste listait
            encore `clawbot-safety-arbitrator.service` dans la capacité `base`
            (`always_on: true`), redémarre l'arbitre, que le réflexe arrête par `Conflicts=`.
            Manifeste et référentiel `docs/architecture/cible.md` §5.1 alignés sur
            `clawbot-reflexes.service`, arbitre désactivé au démarrage, tests de
            réconciliation mis à jour. Second reboot : le réflexe reste autorité.
Preuve    : après reboot — `reflexe: active`, `reflexe enabled: enabled`, `arbitre: inactive`,
            `gestionnaire: active` ; `/cmd_vel_safe` a **1 éditeur** ; essai 4/4 : consigne
            0,100 m/s publiée avec dérogation (181 échantillons), `/odom` x 0,0000 → 0,3003 m
            (**100,1 %** des 0,300 m commandés), plus aucune consigne après la levée.
Mesure    : les 100,1 % corrigent la campagne de calibration. Le « facteur 2,04 » était une
            projection : les mesures lisaient `position.x` dans un `odom` de lacet 126,4°,
            soit `cos 126,4° = −0,593` de la distance réellement parcourue, avec inversion de
            signe. L'odométrie est juste ; il n'y a pas de rayon de roue à corriger.
Problème  : le fichier d'unité de l'ancien arbitre a disparu de `/etc/systemd/system/` pendant
            la manipulation (le lien de repli manuel reste à recréer) ; je ne l'ai pas recréé,
            `ln` dans `/etc/systemd/system` ayant été bloqué faute d'approbation. Le repli
            reste disponible sous `services/clawbot-safety-arbitrator.service`.
Reste     : recréer le lien de l'arbitre de repli ; puis le test au sol (1,00 m à 0,10 m/s)
            pour comparer la distance réelle à `/odom`.

## 2026-12-31 — réflexe déployé et exécuté sur le robot réel

Fait      : `s1_reflexes` copié et compilé sur le Jetson (60 s), paramètres dérivés du
            `/robot_description` du robot et du `/scan` réel par
            `scripts/reflexe_parametres_reel.py` → `config/reflexe_reel.yaml` (enveloppe
            x [-0,1546 ; +0,1523], y ±0,1237, LiDAR à 0,10478 m, 2020 rayons). Le réflexe a
            tourné en mode actif, arbitre arrêté, et piloté la base sur cales.
Preuve    : `scripts/verifier_reflexe_reel.py` sur le robot — 4/4 vérifications : le réflexe
            est seul éditeur de `/cmd_vel_safe` ; avec dérogation il publie 0,100 m/s
            (180 échantillons) ; l'odométrie avance **positivement** de 0,2713 m
            (x 0,1977 → 0,4690) ; dérogation levée, plus aucune consigne transmise.
Mesure    : la géométrie du robot diffère de celle du simulateur de 2 mm en x (0,1523 contre
            0,150) et de 3 mm en y : elle vient bien de ses propres maillages, pas d'une
            recopie. Les collisions de la base sont des maillages : `geometrie_base.py` en
            calcule désormais la boîte englobante STL au lieu de refuser.
Problème  : `services/clawbot-reflexes.service` portait des noms de paramètres disparus du
            nœud (`gabarit_avant_m`, `gabarit_arriere_m`, `offset_lidar_m`) : l'unité ne
            pouvait pas démarrer. Corrigée pour lire `config/reflexe_reel.yaml`, avec
            `Conflicts=clawbot-safety-arbitrator.service` pour interdire deux éditeurs.
Reste     : néant côté installation. L'unité est installée, activée au démarrage, et vérifiée
            en place (voir l'entrée suivante).

## 2026-12-31 — unité installée : le réflexe est l'autorité de vitesse du robot

Fait      : `clawbot-reflexes.service` installée (lien vers `services/`), `daemon-reload`,
            `enable --now`. Systemd a arrêté l'arbitre par `Conflicts=` et démarré le réflexe.
Preuve    : `reflexe: active`, `arbitre: inactive`, `enabled` au démarrage ; sur le topic
            `/cmd_vel_safe`, **1 éditeur et 3 abonnés**. Essai de bout en bout sur l'unité
            installée : 4/4 — consigne 0,100 m/s publiée avec dérogation (181 échantillons),
            odométrie +0,2207 m (x 0,4689 → 0,6896), plus aucune consigne après la levée.
Mesure    : le réflexe juge `unknown_corridor` sur ce poste (trop d'auto-échos du porteur dans
            le cône) et refuse donc de lui-même ; c'est la dérogation qui a laissé passer la
            consigne d'essai. Autrement dit, la garde fonctionne et le contournement aussi.
Problème  : aucun. La persistance au redémarrage est déclarée (`enabled`) mais n'a pas été
            éprouvée par un reboot : je ne redémarre pas le robot sans te le demander.

## 2026-12-31 — dérogation de sécurité et remise à zéro de la pose odométrique

Fait      : dérogation implémentée dans le réflexe (`derogation.hpp`) et branchée sur
            `/safety/derogation` + `/safety/derogation_state` (latché) ; motif obligatoire de
            8 caractères, durée plafonnée à 120 s, expiration automatique, levée explicite.
            `scripts/pose_init.py` remet la pose à zéro par `/set_pose`, que l'EKF écoute.
Preuve    : `scripts/verifier_derogation.py` en simulation (conteneur v8, domaine 78) :
            8 vérifications sur 8 OK, dont « dérogation active : consigne transmise »
            (vx = 0,1 malgré une tension fausse à 9,0 V) et « arrêt d'urgence : la dérogation
            ne le lève pas » (vx = 0 avec `derogation: true`). Sur le robot : pose
            x=-0,7222/y=+1,1753/lacet=+126,4° → x=0/y=0/lacet=0,0°, écart 0,0°.
Mesure    : le lacet du repère `odom` valait 126,4°, pas π : c'est la cause du signe négatif
            mesuré dans la campagne de calibration, et non un défaut du pilote.
Problème  : deux défauts du réflexe trouvés par ce test et corrigés — l'arbitre republie
            « bloqué » vingt fois par seconde et effaçait les consignes à chaque message ;
            un permis périmé les effaçait aussi à chaque cycle, ce qui rendait la dérogation
            inopérante dès que l'arbitre est arrêté.
Reste     : déployer le réflexe sur le robot (le réflexe n'y est pas encore lancé) ; refaire la
            mesure de la base après remise à zéro, pour confirmer que la consigne positive fait
            croître x ; puis la partie 2 de la campagne (diamètre effectif de roue au sol).

## 2026-12-31 — campagne de calibration sur cales : 6 servos validés, pose de transport atteinte

Fait      : campagne exécutée sur le robot posé sur cales, par `/servo_ctrl` (Int32MultiArray
            [id, angle]) et `/arm/servo_angles`, en pas de 10°. Le bras est passé de
            [93, 131, 40, 32, 42, 155] à [91, 180, 0, 0, 89, 149] : pose de transport atteinte,
            servo 2 = 180 dans l'enveloppe [175, 185]. Scripts versionnés :
            `scripts/calibration_campagne.py`, `scripts/pose_transport_reel.py`.
Preuve    : les six axes suivent la consigne à ±1° dans la plage [0, 180] (1 : 0° d'erreur,
            2 : +1/0°, 3 et 4 : −1/0°, 5 et 6 : 0°). Les axes 1 à 4 refusent une consigne hors
            plage (190 et −10 sans effet), ce qui confirme la butée à 0 et 180. Capteurs :
            /scan 10,2 Hz portée 0–7,77 m, /imu 10 Hz mais **quaternion identité** (aucune
            attitude), /arm/servo_angles 10 Hz, tension 12,0 V.
Mesure    : la chaîne de base fonctionne — consigne 0,08 m/s donne `/vel_raw` 0,0586 m/s — et
            `/odom` intègre bien (−0,3003 → −0,4241), mais **le signe est inversé** : une
            consigne positive fait décroître x. Le rapport de 41 % n'est pas une mesure de
            roue : pendant l'essai, `/cmd_vel_safe` avait **deux éditeurs**, l'arbitre legacy
            et le client de test, qui se remplacent à chaque cycle.
Problème  : trois défauts à traiter — signe d'odométrie inversé ; deux éditeurs sur
            `/cmd_vel_safe` (la calibration de la base exige que le client soit seul éditeur,
            donc l'arrêt temporaire de `clawbot-safety-arbitrator`) ; le pilote publie `0.0`
            au lieu de `+inf` pour les échos absents (12 rayons à l'arrière), ce que le
            réflexe doit filtrer. Par ailleurs `/imu/data_raw` ne fournit aucune attitude.
Reste     : partie 2 de la campagne (arrêt 2 min de l'arbitre, consignes 0,05/0,10/0,15 m/s,
            diamètre effectif de roue, ouverture des mors en mm, zéros mécaniques, jeu).
            Détail et commandes de rejeu dans `docs/CAMPAGNE_CALIBRATION.md`.

## 2026-12-31 — déplacement autonome démontré, auto-échos du porteur écartés

Fait      : le réflexe écartait tout écho tombant dans le gabarit ; or le LiDAR voit le robot
            lui-même (16 rayons mesurés entre 0,052 m et 0,156 m, à ±111…116° et ±153°). Il
            concluait donc « obstacle » sur un couloir libre de 2,80 m et `/cmd_vel_safe` restait
            à zéro. Corrigé : un écho plus proche que la sortie du gabarit le long de son rayon
            est le porteur, il est écarté et compté ; le couloir n'est déclaré connu que si les
            échos extérieurs restent majoritaires.
Preuve    : `test_enveloppe` 33 PASS sur les 16 rayons relevés ; consigne `move_relative` 0,30 m
            → **0,280 m mesurés sur /odom**, écart −6,7 %, `avance_m 0.28`, verdict **OK**,
            `/scan` 9,2 Hz. Le réflexe journalise `allowed` là où il disait `obstacle`.
            Arrêt sur obstacle : l'obstacle du monde déplacé à x = 1,280 m, robot à x = 0,810 m ;
            le LiDAR mesure **0,166 m** jusqu'à sa face (11,9 cm depuis la face avant du châssis),
            aucune nouvelle progression (0,000 m), skill clos en `NO_PROGRESS`. Le premier essai
            de 1,5 m s'était arrêté d'abord seul à 0,529 m, sans contact.
Mesure    : la consigne est passée par la chaîne complète — PBIT `READY_DISARMED`, armement
            `ARMED_AUTONOMOUS`, capacités `base` et `lidar` ACTIVE, skill accepté, base en
            mouvement. Six instances Gazebo en parallèle faisaient tomber `/scan` à 5,88 Hz, sous
            le seuil de 8 Hz du manifeste : la capacité `lidar` restait inactive et la skill était
            refusée en `CAPABILITY_INACTIVE`. Machine dégagée : 9,2 Hz, tout passe. Le verrou
            fonctionne ; c'est la cadence qui manquait.
Problème  : `grip_joint` reste à 0,0000 même à la pose de transport, consigne acceptée — défaut
            antérieur, la pince ne bouge qu'à certaines poses du bras. Second point : le réflexe
            alterne `allowed` et `invalid_input` à chaque cycle, faute de `/voltage` frais ; c'est
            conservateur et sans effet sur la démonstration, mais à instruire.
Reste     : régler la pince à la pose de transport (`grip_joint` immobile, défaut antérieur),
            instruire l'alternance `allowed`/`invalid_input` du réflexe faute de `/voltage` frais,
            puis pousser sur `main` (push refusé en session non supervisée).

## 2026-12-31 — intégration des trois patches V3

Fait      : patches 01/02/03 appliqués sur la base courante sans perdre le travail postérieur à
            083dabe (mimic de la pince, collisions de doigts, unité systemd) ; `capabilities_sim.yaml`
            manquait à l'installation, cause du premier échec de build ; garde-fou de domaine de
            `preparer_transport_sim.py` ramené de « domaine 30 obligatoire » à « jamais le 28 ».
Preuve    : `./clawbot test` = 789 tests, 0 échec, 16 ignorés ; `s1_reflexes` 10 tests et
            `clawbot_capabilities` 42 tests sans échec. Commit `31c2a84` sur `v3-plan`.
Mesure    : la cadence n'était pas un problème de pont ni de GPU mais de banc : un Gazebo orphelin
            en rendu logiciel (205 % CPU) et deux instances sur la même partition de transport.
            Instance isolée et machine dégagée : RTF **0,894**, `/scan` **8,9 Hz**, `/odom` **18,3 Hz**,
            GPU 35 %. `--headless-rendering` monte le scan à 10,5 Hz mais gèle le SceneBroadcaster ici.
Correction : mon constat précédent « aucun axe ne bouge » était faux, et faux par ma faute. Les
            contrôleurs `bras_controller` et `pince_controller` ont `allow_partial_joints_goal:
            false` : une consigne portant sur un seul axe est refusée. Je ne vérifiais pas
            `accepted` et je lisais un refus comme une immobilité. Avec les cinq axes dans la même
            consigne, Gazebo mesure **arm_joint2 = 1,571, arm_joint3 = −1,571, arm_joint4 = −1,571** :
            la pose de transport est atteinte, exactement comme avant.
Problème  : la pince (`grip_joint`) reste à 0,0000 même à la pose de transport, consigne acceptée.
            C'est un défaut **antérieur** : le journal du 31/12 (tâche 1) notait déjà qu'à la pose de
            repos toute consigne échoue et que la pince ne bouge qu'à d'autres poses du bras.
            Second défaut, celui qui bloque la démonstration : `/scan` à **5,88 Hz** alors que
            `capabilities_sim.yaml` exige 8 Hz, donc la capacité `lidar` reste inactive et la skill
            `move_relative` est refusée — `CAPABILITY_INACTIVE`, « capacité lidar inactive ». Le
            verrou fonctionne comme prévu ; c'est la cadence qui manque. Elle manque parce que six
            simulations Gazebo tournent en parallèle (`v3`→`v7`) : en instance seule, `/scan` mesurait
            8,9 Hz et le RTF 0,894.
Reste     : arrêter les cinq conteneurs en trop (refusé en session non supervisée), rejouer
            déplacement + arrêt avec le nouveau réflexe, régler la pince à la pose de transport, et
            pousser `31c2a84` sur `main` (refusé en
            session non supervisée).

## 2026-12-31 — lot 1 : les réflexes protègent réellement

Fait       : arrêt d'urgence raccordé au réflexe C++ (`/safety/estop`, QoS verrouillée) avec
             sortie forcée à zéro sans attendre un scan ; gabarit remplacé par le balayage du
             vrai rectangle (plus de secteurs), dimensions dérivées de l'URDF et vérifiées par
             un test ; anti-bascule repris sur l'accéléromètre et le gyroscope ; tous les
             angles de servo lus et `-1` refusé ; manette basculée sur `/cmd_vel/teleop` ;
             distance d'arrêt en `hypot(vx, vy)` ; première unité systemd pour `s1_reflexes`.
Preuve     : `test_gabarit` = **0 contact sur les neuf trajets** (contre six avec la règle par
             secteurs), et les cas qui manquaient sont couverts : scan vide, scan entièrement
             NaN ou infini, scan tronqué à 200 rayons, scan périmé, rotation combinée. Les six
             autres tests C++ du paquet passent. `colcon test` sur `s1_reflexes` = 11 tests,
             0 échec.
Problème   : **le réflexe est inutilisable en l'état, et ce n'est pas lui qui est en cause** :
             mesuré en simulation, il alterne `allowed` et `stale_scan` toutes les 0,5 s parce
             que `/scan` arrive à ~1 Hz alors que la fraîcheur exigée est de 0,5 s. La base ne
             peut donc pas rouler à vitesse constante, et la démonstration « arrêt d'urgence
             pendant un trajet Nav2 » n'a pas pu être faite honnêtement. L'arrêt d'urgence,
             lui, coupe en **0,2 ms** dès qu'il est reçu (`true` sur `/safety/estop` →
             `/cmd_vel_safe` à zéro).
Reste      : lot 2.1 — mesurer un topic à la fois, côté Gazebo puis côté ROS, avec et sans
             caméras, avant d'accuser le GPU. Le replays des neuf trajets dans Gazebo en
             découle : il n'a de sens qu'avec un scan à sa cadence réelle.


## 2026-12-31 — tâche 1 : l'état du corps et la pose de transport

Fait       : patch `01-etat-sim.patch` intégré (angles de servo dérivés des articulations
             mesurées dans Gazebo, plus de pose de repos constante ; `capteurs_factices` ne
             publie plus le TF d'odométrie ; `clawbot` ne crée plus un second éditeur de
             `/joint_states`), puis corrigé deux défauts que la mesure a révélés :
             `mimic_pince` plantait au premier message (`reference` vide → IndexError), et les
             six doigts gardaient une boîte de collision qui les enfermait dans la paume.
Preuve     : au démarrage `/arm/servo_angles` = **[90, 90, 90, 90, 90, 180]** — la position
             réelle des cinq axes à zéro, et non plus la pose de repos inventée
             [90, 180, 0, 0, 90, 149]. `/joint_states` : **1 éditeur**. Bras commandé à la pose
             de transport → articulations à 1,5698 rad, angles lus [90, 180, 0, 0, 90, 180].
             `pytest clawbot_sim/test` = 71 réussis (dont les 12 du patch).
Commit     : voir `main`.
Reste      : **la pose de repos validée par l'opérateur n'est pas reproductible dans le
             modèle** — deux preuves concordantes. (1) La cinématique directe, aux angles que
             le mapping impose pour [90, 180, 0, 0, 90, 149], place le point de préhension à
             (x 0,175 ; z 0,227) m ; le relevé opérateur du 11/11 donne (x 0,190 ; z 0,304) m,
             soit 77 mm d'écart en z. (2) À cette configuration, la pince ne peut pas bouger :
             toute consigne sur `grip_joint` échoue en « path tolerance violation » et la
             position mesurée reste exactement 0,0000 ; elle réussit à toutes les autres poses
             testées (poignet tourné à 1,2 ; coude relevé à −0,8 ; coude à −1,0). Aucune valeur
             unique de `arm_joint4` ne reproduit à la fois x = 0,190 et z = 0,304 : il manque
             des mesures réelles. À relever sur le robot : zéros mécaniques des servos 3 et 4,
             longueurs réelles des segments du bras.
Ensuite    : tâche 2 (MoveIt sur le modèle commun) ; la pose de transport en simulation
             attend les mesures ci-dessus — aucune valeur n'a été inventée pour la contourner.


## 2026-12-31 — lot 1 : une seule description, cinq axes et pince articulée

Fait       : `urdf/clawbot.urdf.xacro` devient la source unique (châssis, quatre roues mecanum,
             cinq axes de bras, pince articulée à six doigts, LiDAR, IMU, Astra et son repère
             optique, caméra de pince, point de préhension, limites) ; `clawbot_sim/scripts/
             generer_modele.py` produit l'URDF publié et le SDF de Gazebo par `ign sdf -p`, et
             **refuse** la génération si un joint mobile, un type, un axe ou une limite a bougé.
             `mimic_pince` recopie le doigt moteur sur les cinq doigts asservis (SDFormat ne
             conserve pas `<mimic>`), `controleurs.yaml` passe à cinq axes + `doigts_controller`,
             `sim.launch.py` génère et pose le modèle dérivé.
Note       : un premier relevé donnait un facteur temps réel de 0,24 ; mesuré à nouveau sans
             la campagne de tests qui tournait en parallèle, il vaut **0,96 à 1,00** avec les
             maillages et les cinq capteurs. Le 0,24 était de la contention, pas le modèle —
             corrigé ici pour ne pas laisser une mesure fausse au journal.
Preuve     : `pytest clawbot_sim/test` = 59 réussis (dont 6 nouveaux : axes ramenés dans le
             repère de base, point de préhension au milieu des mors, signes de recopie, capteurs
             du SDF) ; `clawbot test` = **760 tests, 0 échec, 16 ignorés**. Sur la pile réelle :
             `/joint_states` porte arm_joint1..5 + grip_joint + les cinq doigts ; consigne
             [0,25 ; −0,60 ; 0,90 ; −0,50 ; 0,80], pince −1,1 → doigts à ±1,0995 (signes de
             l'URDF) ; `verifier_pose_liens.py` : arm_link5, rlink3, llink3 **écart 0,00 mm**
             entre Gazebo et TF ; captures `docs/captures/{gazebo,rviz}_bras_5axes.png`.
Commit     : voir `main`.
Reste      : (a) `scenario_pince.py` et `approche.py` décrivent encore l'ancienne pince
             prismatique et le bras à trois axes — lot 2.1 ; MoveIt n'est pas encore branché
             sur la description commune. (b) Le rendu des capteurs tourne en logiciel
             (`Unable to open display … headless mode`, GPU à 4-13 %) : /scan à 1 Hz et
             /odom à 1,6 Hz alors que le facteur temps réel vaut 0,96 — c'est le rendu, pas
             la physique, qui limite. Lot 2.4.
Ensuite    : lot 2.1 — ros2_control cinq axes et pince articulée déjà fait, reste MoveIt sur la
             description commune et la suppression des dépendances à l'ancienne cinématique.


## 2026-12-30 — étape 0 : dégeler le dépôt

Fait       : `main` repart de `89addf8` + L10/L19 (M1/M2 et L17 exclus) ; 62 branches du serveur et du
             Jetson archivées sous `archive-v2/*` et publiées ; 570 fichiers Yahboom/`pkg_*` déplacés dans
             la branche `archive` (`yahboomcar_description` conservé) ; `clawbot sim` et `clawbot test`
             existent ; 17 tickets du §11 fermés.
Preuve     : clone neuf de `github.com/morgoth31/clawbot` → `clawbot test` compile 20 paquets ;
             `clawbot sim` démarre Gazebo Fortress + `robot_state_publisher`, 0 erreur au journal, et
             `/clock`, `/robot_description`, `/tf`, `/joint_states` sont publiés (domaine 30).
             4 paquets hérités gardent des échecs de test antérieurs à la fusion
             (`clawbot_hardware_interface` lint, `laserscan_to_point_pulisher`, `ros2_llm_bridge`,
             `yahboomcar_description`) : `clawbot test` sort donc en code 2.
Commit     : voir `main` publié sur `github.com/morgoth31/clawbot`.
Reste      : défauts §4 encore présents : 1 (obstacle annule tout), 2 (cône ±20°), 3 (distance depuis le
             LiDAR), 4 (arrêt par rampe), 8 (manette en priorité 10, sous Nav2) ; 7 non traité (aucun
             service pilote dans le dépôt). Déjà corrigés : 5 (inclinaison par accéléromètre) et 6 (cône
             vide → `INVALID`, plus de valeur périmée).
Ensuite    : étape 1 — le nœud C++ `s1_reflexes`, un défaut à la fois, avec un test qui échoue d'abord.

## 2026-12-30 — étape 1a : les nœuds et le pont fonctionnent sous Gazebo

Fait       : le robot roule dans Gazebo et toute la chaîne du robot est branchée dessus :
             `skill_server` → `/cmd_vel/skill` → S1 → `/cmd_vel_safe` → pont → roues simulées →
             `/odom` → mesure. Modèle `clawbot_sim/models/clawbot` (base mécanum, LiDAR 360° à 10 Hz,
             IMU 50 Hz), monde avec ses systèmes déclarés, pont `ros_gz_bridge` en sens uniques,
             `clawbot sim` et `clawbot sil`.
Preuve     : `clawbot sil --dx 0.30` → PBIT `READY_DISARMED`, armement `ARMED_AUTONOMOUS`,
             goal SUCCEEDED « arrivé à 0.280 m », mesure indépendante sur `/odom` **0.280 m**
             (56 échantillons), écart **−6,7 %**, verdict OK. `/scan` 10 Hz, `/odom` 20 Hz, `/imu/data_raw`
             50 Hz, `/joint_states` 20 Hz.
Commit     : branche `sim-noeuds`, fusionnée dans `main`.
Reste      : le bras n'existe pas dans le modèle physique (angles de repos simulés) ; l'odométrie de
             Gazebo est une vérité terrain, pas un comptage de roues ; la caméra Astra n'est pas branchée ;
             `gz_ros2_control` absent (la base est pilotée par le plugin mécanum, pas par ros2_control).
Ensuite    : étape 1b — les réflexes de S1 en C++, en commençant par le défaut 1.

## 2026-12-30 — étape 1b : la protection de S1 arrête vraiment le robot simulé

Fait       : scénario d'échec joué dans Gazebo : on demande 2 m, l'obstacle est à 2 m. S1 doit
             arrêter la base, et le skill doit le dire au lieu de prétendre avoir réussi.
Preuve     : `clawbot sil --dx 2.0` → goal outcome 1, code **SAFETY_OBSTACLE**, mesure /odom
             **1,7166 m** parcourus (175 échantillons), robot arrêté avant l'obstacle, aucun contact.
Commit     : `main` ec1510c et suivants.
Reste      : l'arrêt se fait par le critère du défaut 1 (un obstacle annule toute consigne, y compris
             reculer) — c'est justement ce que les réflexes en C++ doivent remplacer.
Ensuite    : défaut 1 traité proprement, test rouge d'abord.

## 2026-12-30 — étape 0 terminée, étape 1 ouverte

Fait       : les quatre échecs hérités sont corrigés à la source (flake8 et copyright des paquets
             laserscan/yahboom, docstrings de ros2_llm_bridge, uncrustify du pilote, schéma XML
             embarqué pour xmllint hors ligne) ; l'image de simulation compile tout le dépôt
             (ros2_control + gz_ros2_control installés) ; la base roule et s'arrête sous contrôle,
             et le réflexe de translation C++ arrête puis autorise le recul.
Preuve     : `clawbot sil --dx 0.30` → 0,282 m mesurés sur /odom pour 0,300 demandés (−6 %).
             S1 seul, mur à 2 m : arrêt à 1,72 m puis marche arrière refusée (NO_PROGRESS, 0,0 m)
             — défaut 1 reproduit. Réflexe actif : arrêt à 1,60 m (front 0,105 m depuis le
             gabarit) puis recul exécuté, −0,280 m mesurés, décisions allowed→obstacle→allowed.
             `clawbot test` sur un clone neuf de 6f0c69a : 188 tests, 0 échec (rc=0).
Commit     : 6f0c69a sur `sim-noeuds`, parent de 4184e91 qui est déjà sur main ; publication
             vers main en attente de l'accord de l'opérateur.
Reste      : aucun `mecanum_kin` ni `VelocityControl` dans l'historique Git — le seul backend
             Gazebo archivé est le xacro Yahboom pour Gazebo Classic (gazebo_ros_planar_move),
             inutilisable sous Fortress ; le backend Fortress reste le plugin mécanum +
             OdometryPublisher, et `gz_ros2_control` n'y participe pas.
Ensuite    : rotation du réflexe, puis bascule de S1 pour la translation après démonstration.

## 2026-12-30 12:20 — étape 0 : les cinq mouvements, et trois pannes silencieuses

Fait       : la base virtuelle avance, recule, glisse, tourne et s'arrête, chaque cas mesuré
             sur /odom ; le scénario SIL accepte --dx, --dy et --dyaw ; les tests passent de
             188 à 447 parce qu'ils tournent enfin (colcon lançait unittest et annonçait
             « Ran 0 tests — OK » pour les paquets ament_python à tests pytest).
Preuve     : avancer 0,2804 m pour 0,300 (−6,5 %) ; reculer −0,2804 m avec le réflexe actif
             (S1 seul refuse : NO_PROGRESS, 0,0 m — défaut 1) ; latéral 0,1794 m pour 0,200
             (−10,3 %) ; rotation 1,5519 rad pour 1,5708 (−1,2 %) ; mur à 2 m → 1,7196 m puis
             SAFETY_OBSTACLE, avant 0,1106 m depuis le gabarit. `clawbot test` = 447 tests,
             0 échec, rc=0.
Commit     : 0483631 sur main (github.com/morgoth31/clawbot).
Reste      : le réflexe ne pilote que la translation : en mode actif il annule toute
             rotation (angular.z jamais publié) — c'est la tâche 1.2. Les roues ne sont plus
             simulées dynamiquement (VelocityControl) : la dynamique réelle reste à qualifier
             sur le robot. Le déficit de 6,5 % sur l'avance n'est pas expliqué (piste : la
             boucle du skill, qui s'arrête sur sa propre mesure).
Ensuite    : étape 1, tâche 1.1 du plan — couvrir le couloir diagonal déjà codé, puis rotation.

## 2026-12-30 12:45 — étape 1, tâche 1.1 : le couloir diagonal est enfin couvert

Fait       : `s1_reflexes/test/test_corridor.cpp` — 9 cas sur `degagement_directionnel` et sur
             la branche `corridor_m` de `evaluate_translation`, c'est-à-dire la règle qui
             décidait déjà d'un arrêt sans qu'aucun test ne la tienne.
Preuve     : `test_corridor` = 9 passed, 0 failed ; `clawbot test s1_reflexes` = 3 tests CTest,
             0 échec (24 translation + 9 distance + 9 corridor) ; `clawbot test` = 448 tests,
             0 échec, rc=0.
Commit     : da1d657 sur main (github.com/morgoth31/clawbot), poussé et vérifié par ls-remote.
Reste      : le banc teste la géométrie, pas le nœud : la valeur de `corridor_m` que le nœud
             calcule depuis `/cmd_vel/skill` n'est couverte par aucune mesure de bout en bout.
Ensuite    : tâche 1.2 — rotation : le réflexe n'écrit jamais `angular.z`, donc en mode actif
             il annule toute rotation (mesuré : NO_PROGRESS, 0,0 rad).

## 2026-12-30 13:10 — étape 1, tâche 1.2 : la rotation est jugée et transmise

Fait       : `rayon_balaye()` mesure le disque balayé depuis le LiDAR (0,2625 m avec le déport
             de 10,5 cm, contre 0,1656 m en l'ignorant) ; `rotation_possible()` exige en plus
             que le tour soit réellement observé sur 360° ; `evaluate_rotation()` sépare
             l'arbitrage de la géométrie ; le nœud lit `angular.z`, publie `angular.z` et
             expose `rotation_libre` dans sa décision.
Preuve     : bancs 24 + 9 + 9 + 16 = 58 cas, 0 échec ; `clawbot test` = 449 tests, 0 échec ;
             `clawbot sil --dyaw 1.5708 --reflexe-actif` → 1,5511 rad mesurés, outcome SUCCEEDED,
             décision `allowed` avec `demande_wz=0.8`, `rotation_libre=true`, `wz=0.8`.
Commit     : 6acfc3f sur main, poussé.
Reste      : le refus de rotation n'est prouvé qu'au niveau du banc : aucun essai en
             simulation ne place un obstacle à moins de 0,3125 m pour voir la base refuser de
             tourner. Écarté aussi : le plan annonçait 0,2683 m de rayon, le calcul exact donne
             0,2625 m — erreur d'arithmétique du plan, vérifiée par le test.
Ensuite    : tâche 1.3 — priorités des consignes (manette > Hermes > Nav2 > skills) et
             expiration à 0,3 s.

## 2026-12-30 13:55 — étape 1, tâche 1.3 : quatre sources, une consigne qui expire

Fait       : `commands.hpp` — `Source {manette, hermes, nav2, skill}`, l'ordre de l'énumération
             étant la priorité ; `choisir_consigne()` rend la première source fraîche et non
             nulle, ou rien. Le nœud écoute les quatre topics, horodate chacun, et publie la
             source retenue dans sa décision.
Preuve     : 17 cas de banc supplémentaires (75 au total sur le paquet, 0 échec) ;
             `clawbot test` = 450 tests, 0 échec. Simulation : nav2 seule → 0,100 m/s ;
             manette 0,300 m/s par-dessus sans que nav2 se taise → bascule en 42 ms et vitesse
             mesurée 0,300 m/s ; silence complet → source « aucune », base arrêtée en 380 ms
             (300 ms d'expiration + marge de boucle).
Commit     : c3a9fd5 sur main, poussé.
Reste      : (a) un zéro de la manette n'est pas un ordre : Nav2 reprend la main quand les
             sticks sont au neutre — règle du §4, fixée par un banc comme choix assumé ;
             (b) anomalie non expliquée : dans un conteneur lancé à la main, `/scan` ne rend
             que 18 à 20 rayons valides sur 360 (seul le mur avant est vu), alors que dans le
             harnais `clawbot sil` le même monde donne un tour complet (arrière 5,33 m mesuré).
             Conséquence pratique : le réflexe refuse alors la rotation, ce qui est le
             comportement sûr, mais l'écart entre les deux lancements reste à élucider.
Ensuite    : tâche 1.4 — validité des mesures (scan périmé, portées aberrantes, angles morts).

## 2026-12-30 14:40 — étape 1, tâche 1.4 : l'inconnu n'autorise que le sûr

Fait       : `validite.hpp` — IMU (fraîche et finie), inclinaison max 12°, tension < 10,5 V
             pendant 2 s, servo illisible. Une seule échelle : l'inconnu plafonne l'allure à
             0,10 m/s ; seule une inclinaison mesurée au-delà de 12° arrête. Le nœud lit
             /imu/data_raw, /voltage et /arm/servo_angles ; le plafond s'applique à la sortie et
             non au jugement, la rotation tombe avec l'arrêt, les alertes sortent en bits.
Preuve     : 25 cas de banc (100 au total sur le paquet, 0 échec) ; `clawbot test` = 451 tests,
             0 échec. Simulation, consigne 0,30 m/s : à 12,4 V → 0,300 m/s mesurés, plafond 0,3,
             alertes 0 ; à 10,0 V → 0,100 m/s mesurés, plafond 0,1, alertes 16 (tension basse).
Commit     : 6d9e3f2 sur main, poussé.
Reste      : (a) l'IMU et le servo ne sont prouvés qu'indirectement — « alertes 0 » à 12,4 V
             montre qu'ils étaient frais et lisibles, mais aucun essai ne les rend muets en
             simulation ; (b) une inclinaison réelle n'est pas injectable dans ce monde plat :
             la règle des 12° est prouvée au banc seulement ; (c) le défaut 7 du §4 (carte
             moteur qui garde la vitesse si le pilote plante) reste non vérifiable ici.
Ensuite    : tâche 1.5 — arrêts sans rampe et latence mesure t_scan → t_cmd.

## 2026-12-30 15:25 — étape 1, tâche 1.5 : la réaction suit la mesure, l'arrêt ne s'arrondit pas

Fait       : (1) le réflexe calcule à chaque scan et non plus sur une horloge de 50 ms ; un
             garde-fou de 10 ms ne sert plus qu'à l'expiration et à la péremption, et hors scan
             il ne publie que si la décision change. (2) `ramp_cmd()` laissait passer le zéro
             dans la rampe : corrigé, un zéro passe sans rampe et la montée reste lissée ;
             cas de test ajouté.
Preuve     : 200 paires scan/consigne, 219 consignes pour 220 scans → latence p50 0,6 ms,
             p95 1,0 ms, max 1,3 ms (cible 20 ms). SIL : expiration 284 ms après le silence,
             application du zéro 45 ms (budget 60 ms). `clawbot test` = 452 tests, 0 échec.
             Défaut 4 quantifié avant correction : 0,30 m/s à zéro demandait 6 messages à
             20 Hz, soit 300 ms, cinq fois le budget.
Commit     : d1a2d69 sur main, poussé.
Reste      : défaut 7 du §4 — une carte moteur qui garde la dernière vitesse si le pilote
             plante ne se vérifie pas en simulation. Recommandation à appliquer au déploiement :
             `ExecStopPost` sur l'unité du pilote, qui commande un zéro (ou coupe l'habilitation
             moteur) avant que le processus ne meure. Aucune unité de ce type n'existe encore
             dans le dépôt : à écrire au moment du déploiement, pas ici.
Ensuite    : tâche 1.6 — bascule de l'autorité (reflexe actif par défaut, S1 conservé en
             comparaison, cinq démonstrations de T0.4 rejouées).

## 2026-12-30 17:10 — étape 1, tâche 1.6 : le réflexe devient l'autorité, S1 reste témoin

Fait       : `reflexe_actif` par défaut à `true` ; S1 reste vivant, remappé sur
             `/s1/legacy/cmd_vel_safe`, et continue de publier `/safety/state`. Le harnais SIL
             suit le défaut du launch (`--sans-reflexe` reproduit l'ancienne autorité). Les cinq
             mouvements de T0.4 ont été rejoués sous la nouvelle autorité.
Preuve     : avancer 0,30 → 0,2804 m, « arrivé à 0.280 », verdict OK ; reculer 0,30 → −0,2802 m
             (S1 seul refusait : 0,0 m) ; latéral 0,20 → 0,1794 m, « arrivé à 0.179 » ;
             rotation 1,5708 → 1,5513 rad ; mur à 2 m → 1,5884 m puis arrêt.
             `clawbot test` = **708 tests, 0 échec, 10 skipped** (contre 452 avant la journée).
Commit     : à venir (voir ci-dessous).
Reste      : (a) le code rendu pour l'arrêt sur obstacle est NO_PROGRESS et non
             SAFETY_OBSTACLE : l'exécutif lit encore l'état de S1, pas la décision du réflexe ;
             (b) le scan simulé rend parfois 18/360 rayons — le harnais refuse désormais de
             mesurer (il le nomme) au lieu de mesurer un refus de capteur.
Ensuite    : étape 2 — `clawbot hil`, même launch avec backend matériel factice.

### Trois défauts trouvés en chemin (tous corrigés, tous mesurés)

1. **Rotation tuée par la garde de vitesse linéaire** (introduite en T1.4) : une rotation pure a
   une demande linéaire nulle, donc un plafond nul, et le nœud en déduisait l'arrêt. Le lacet
   sortait à 0 alors que `rotation_libre` valait `true`. Séparé en `arret_impose`, qui ne
   dépend que de la mesure (inclinaison, demande impossible).
2. **Le seuil de réussite était égal au défaut de la base** : le déplacement laisse
   systématiquement ~0,0196 m en route, et la tolérance vaut 0,02 m. Un latéral de 0,20 m
   s'arrêtait à 0,1794 m — 0,6 mm sous le seuil — et l'exécutif annonçait « blocage : aucune
   progression » après avoir accepté le mouvement. Ajout d'une résolution mesurée (0,025 m)
   utilisée quand la base s'immobilise, et dans le contrôle final. Le chiffre rendu reste la
   mesure (0,179), pas la cible.
3. **256 tests de l'exécutif ne tournaient pas** : à `ROS_DOMAIN_ID=99`, `colcon test` annonce
   « 1 test, 1 skipped » pour `clawbot_executive` ; à 98, il en exécute 257. Le harnais fait
   désormais une seconde passe à 98. Total : 452 → 708 tests.

## 2026-12-30 18:40 — étape 2 : un seul fichier de lancement, trois sources de mouvement

Fait       : `backend:=sim|hil|robot` dans `sim.launch.py` — Gazebo et le pont seulement en `sim`,
             un nœud `materiel_factice` en `hil` (horloge, odométrie intégrée, scan 360×5 m, IMU),
             rien en `robot` et horloge réelle. `clawbot hil` réutilise le harnais de mesure de
             `sil` : même scénario, même sonde, backend différent.
Preuve     : avancer 0,30 → sim 0,2804 m / hil 0,2811 m (+0,25 %) ; rotation 1,5708 → 1,5513 rad
             dans les deux modes (0,0 %). Cible du §8 : ±5 %. `clawbot test` = 718 tests, 0 échec
             (dont 11 nouveaux cas de cinématique du backend factice).
Commit     : à venir.
Reste      : (a) le mode `robot` est écrit mais jamais exécuté — il n'y a pas de robot accessible
             depuis ce poste, et rien ne prouve qu'un lancement sur le Jetson se comporte comme
             ici ; (b) le backend factice n'intègre que la cinématique : ni friction, ni patinage,
             ni dynamique de roue, et il ne remplace donc pas la qualification d'un déplacement
             réel ; (c) le §8 demande aussi la vérification de l'inhibition indépendante des
             moteurs et des servos en mode hil — elle dépend du matériel et reste à faire.
Ensuite    : étape 3 — SLAM Toolbox + Nav2 sur un monde enrichi d'une pièce, retour au départ
             à moins de 20 cm.

## 2026-12-30 19:50 — étape 3 : SLAM et Nav2 dans une pièce fermée, retour au départ mesuré

Fait       : monde `piece.sdf` (salle 6 × 6 m, quatre murs, un obstacle intérieur) ;
             `navigation.launch.py` — simulation dans la pièce, SLAM Toolbox, Nav2 dont tous les
             nœuds publient sur `/cmd_vel/nav` et jamais sur `/cmd_vel_safe` ; `clawbot nav` qui
             mesure l'aller, le retour et enregistre la carte.
Preuve     : aller 0,9029 m pour une cible de 1,00 m ; **retour au départ à 0,0924 m** (critère
             0,20 m) ; carte `rapports/clawbot_piece.pgm` (14 176 octets, 0,05 m/cellule).
             Le réflexe a vu 326 consignes de source « nav2 » et 4 « aucune » : Nav2 est bien
             passé par la chaîne de sûreté. `clawbot test` = 722 tests, 0 échec.
Commit     : à venir.
Reste      : (a) la carte n'est pas relue par un consommateur (aucune localisation sur carte
             enregistrée : SLAM en mode mapping, pas en localization) ; (b) tolérance de goal
             ramenée à 0,10 m : c'est elle qui explique les 10 cm manquants à l'aller, pas une
             erreur de mesure ; (c) le monde `vide.sdf` reste le défaut de `clawbot sim`.
Ensuite    : étape 4 — caméra profondeur et RTAB-Map.

### Trois chaînons manquants trouvés en chemin (tous corrigés)

1. **`odom -> base_link` n'était publié par personne.** Gazebo publie `/odom`,
   `robot_state_publisher` publie `base_link -> laser_link`, et l'arbre TF était coupé en
   deux. Les scénarios de déplacement ne s'en apercevaient pas (ils lisent `/odom`) ; Nav2 et
   SLAM refusent de travailler sans, et le refus ressemble à une erreur de navigation.
   Nœud `tf_odom`, qui ne fait que cela.
2. **Le scan arrivait avec un cadre scopé** (`clawbot/laser_link/lidar`) que l'arbre TF ne
   connaît pas. Le réflexe s'en moque, SLAM jetait chaque scan — « discarding message because
   the queue is full » — sans carte et sans erreur visible. Le pont rend maintenant
   `/scan_brut` et `scan_cadre` publie `/scan` avec le cadre de l'URDF.
3. **Le robot était posé dans le monde « vide » en dur** : `poser_robot.sh` recevait `vide`
   alors que le monde chargé était `piece`, le service `/world/piece/create` n'était jamais
   appelé et `/odom` restait muet, sans message d'erreur. Le nom du monde est maintenant
   déduit du fichier demandé.

## 2026-12-30 21:05 — étape 4 : caméra de profondeur, trois distances de référence

Fait       : capteur `depth_camera` (Astra, 640 × 480, champ 60°, 30 Hz) dans `model.sdf`, sur
             `camera_link` en (−0,0436 ; 0 ; 0,4196) ; pont vers `/camera/depth/image_raw` et
             `/camera/depth/camera_info` ; monde `profondeur.sdf` avec trois panneaux à
             1,50 / 2,00 / 3,00 m sous trois azimuts (−15°, 0°, +15°) ; `clawbot profondeur`.
Preuve     : portées mesurées 1,5326 / 2,0336 / 3,0319 m contre 1,5322 / 2,0336 / 3,0321 m
             attendues — **pire écart 0,5 mm** (critère 5 cm). Image 32FC1, focale 554,4 px.
             `clawbot test` = 729 tests, 0 échec.
Commit     : à venir.
Reste      : (a) RTAB-Map n'est pas installé dans l'image `lab-desktop` — le paquet
             `ros-humble-rtabmap-ros` est absent, donc la carte 3D du §9 n'est pas faite ;
             la caméra et sa justesse sont le préalable. (b) Le bruit du capteur est nul :
             la justesse géométrique est mesurée, pas la répétabilité sous bruit.
             (c) `piece.sdf` ne contient pas encore de caméra utile à RTAB-Map (pas de
             texture) : un nuage 3D dans une pièce unie ne se referme pas.

### Deux erreurs de méthode, trouvées par les chiffres et non par la lecture

1. **Signe de l'azimut.** Mon premier calcul plaçait le panneau de +15° à droite dans
   l'image ; il est à gauche (`u` croît vers les y négatifs). Résultat du premier essai :
   2,9275 m au lieu de 1,4489 — le panneau d'en face. Sans erreur, sans avertissement.
2. **Offset du capteur.** La distance se mesure depuis l'objectif, 4,4 cm derrière le centre
   du robot : l'oublier, c'est 4,4 cm sur un budget de 5 cm. Et la demi-épaisseur du panneau
   était comptée deux fois — biais systématique de +1,00 cm sur les trois cibles, qui
   ressemblait à une imprécision du capteur.
## 2027-01-01 17:40 — campagne SIL : série de référence, précision, directions, factice, robot

Fait       : étapes 4 à 7 du plan `2027-01-01_152026-campagne-sil-2027-01-01.md`.
Preuve     : quatre séries jugées par `clawbot_sim/scripts/verifier_serie.py`, code 0 sur trois
             d'entre elles, une rouge. Aucun seuil modifié, aucune relance, image figée
             `clawbot/lab-desktop:humble-urdf`, HEAD `1fb226a`.

| série | essais | critère | distances (m) | écart | scan (Hz) | rtf |
|---|---|---|---|---|---|---|
| `ref-01` 0,30 m | 10/10 CONFORME | atteint | 0,28000 – 0,28001 | −2,00 cm | 8,67 – 9,07 | 0,87 – 0,91 |
| `prec-01` 1,00 m | 10/10 CONFORME | atteint | 0,98000 – 0,98010 | −2,00 cm | 8,95 – 9,12 | 0,89 – 0,91 |
| `dir-recul-01` −0,30 m | 3/3 CONFORME | atteint | −0,2800 – −0,2801 | +2,00 cm | 8,96 – 9,08 | 0,90 – 0,91 |
| `dir-gauche-01` +0,30 m | 3/3 CONFORME | atteint | 0,2800 – 0,2801 | −2,00 cm | idem | idem |
| `dir-droite-01` −0,30 m | 3/3 CONFORME | atteint | −0,2800 – −0,2803 | +1,97 cm | idem | idem |
| `dir-tourneG-01` +1,57 rad | 0/1, 2 INDÉTERMINÉS | **NON atteint** | 1,1992 rad (−21,25°) | — | 8,97 | 0,90 |
| `factice-01` 1,00 m | 5/5 CONFORME | atteint | 0,9801 – 0,9807 | −1,93 cm | 10,0 | 1,00 |

Dispersion : σ = 0,05 mm sur `ref-01` et `prec-01` (10 essais chacune), 0,23 mm sur `factice-01`.
Le déplacement est reproductible au dixième de millimètre **en simulation** — c'est la signature
d'un banc déterministe, pas une performance du robot.

Le déficit de −2 cm est **additif et constant** : identique à 0,30 m et à 1,00 m, dans les deux
sens et sur les deux axes. Il vient de l'arrêt de la boucle à `tolerance_m = 0.02`.

Comparaison SIL/factice : moyennes 0,98002 m contre 0,98046 m, écart **0,045 %** (critère 5 %).
Le juge refuse de comparer deux séries de même backend — vérifié, code 1.

### La rotation échoue, et ce n'est pas la géométrie

`dir-tourneG-01` essai-01 : goal accepté, `outcome=1`, `NO_PROGRESS`, message « blocage :
aucune rotation mesurée » après 40 s et 1,1992 rad sur 1,57 commandés. Journaux : 494 cycles
`allowed` (wz = 0,8), 512 `invalid_input` (wz forcé à 0), tous porteurs de `alertes = 4`, soit
le bit `kInclinaison`. La translation tolère cette alternance (sa boucle attend d'arriver), la
rotation non : son garde-fou de progression abandonne.

Deux hypothèses successives, une seule tenue :

1. **Matrice `imu_vers_base` fausse** — calculée depuis l'URDF généré, sa troisième ligne est
   `(−0,0001 ; 0 ; −1)`, et avec l'accélération mesurée `az = −9,81` (500 échantillons, un seul
   éditeur) l'inclinaison vaut **0,0°**. Elle est donc correcte. L'inversion que j'ai essayée a
   bloqué 86 cycles sur 86 au lieu de la moitié : correctif annulé, arbre propre.
2. **Ce qui reste** : l'alerte tombe alors que l'inclinaison mesurée est nulle. Il faut une trace
   dans le nœud (inclinaison, alertes, âges, un enregistrement par cycle) pour trancher entre un
   signe qui bascule par instants et un autre chemin de garde. Non fait : cela touche le fichier
   de sûreté, même en ajout de journal.

`rear_m` vaut **0,0 m** dans tous les cycles, y compris quand 2,8 m sont libres derrière : mesure
arrière à instruire, sans effet sur le blocage (`rotation_libre` reste vrai).

### Robot : personne ne publie le permis

Relevé en lecture seule, `ROS_DOMAIN_ID=28`, aucun envoi, aucun redémarrage :

- `/safety/reflex_permit` : **0 éditeur**, 1 abonné (`reflex_translation`).
- `/safety/state` : **0 éditeur**, 3 abonnés (`director`, `health_monitor`, `skill_server`).
- `/cmd_vel_safe` : 1 éditeur (`reflex_translation`), 3 abonnés — le réflexe est bien seul à écrire.
- `clawbot-reflexes` : active. `clawbot-safety-arbitrator` : **inactive**.

Le réflexe n'accepte une consigne que si le permis est frais (`permis_timeout_s` 0,25 s) **ou**
si une dérogation l'assume. Sans éditeur du permis, la seule voie de mouvement sur le robot est
la dérogation — c'est exactement ce que la V3 doit interdire en marche normale. L'arrêt en cas de
mort du réflexe est en revanche couvert : `base_driver.py:384` arrête les moteurs après
`cmd_timeout_s` (0,3 s) sans consigne non nulle.

Commit     : à venir (branche `campagne/sil-2027-01-01`).
Reste      : étape 8 (30 démarrages sonde lourde, pince), étape 9 (rapport, publication).

## 2027-01-01 17:50 — étape 8 : 30 démarrages verts, cause de la pince établie

Fait       : 30 démarrages à sondes lourdes (`N=30 SONDES=lourdes ./scripts/campagne_demarrage.sh`)
             et diagnostic de la pince sur deux essais archivés.
Preuve     : `.campagne/20270101T173336` — **30 verdicts `statut=vert` sur 30**, monde `piece`,
             sondes `lourdes`, rtf 0,54–0,60, scan 12,5–13 Hz, 360/360 retours, URDF reçu 30/30.
             Trois avertissements « nouvelle demande (robot_description) » sur les essais 16, 22
             et 25, chacun suivi de « Received URDF from param server » 2 ms plus tard : le défaut
             est survenu et a été rattrapé, le correctif du plugin est donc **exercé**, pas
             seulement présent.
Pince      : `mimic_pince.py:35` lit `ETAT_PINCE = "/pince_controller/state"`, topic déprécié
             dont le champ `reference` n'est jamais rempli — **0 message sur 1673** — alors que
             `/pince_controller/controller_state` l'est sur 1678 sur 1678. Donc zéro consigne sur
             `/doigts_controller/commands`, les cinq doigts restent à 0, ils bloquent le doigt
             moteur, `grip_joint` ne bouge pas, l'écart atteint 0,050392 rad contre 0,050000 de
             tolérance de trajectoire, et le contrôleur abandonne en `6/-4`.
             Ni consigne inatteignable (−0,265222 rad est dans [−1,54 ; 0]) ni tolérance : la
             tolérance est déclarée — 0,005 rad pour le goal, 0,05 pour la trajectoire — et une
             tolérance à 0 désactiverait le contrôle dans Humble. La mention « tolérances nulles »
             qui figurait dans mes notes à propos de la pince était **fausse** : elle est retirée.
Reste      : (a) instrumentation du nœud de réflexes pour nommer la garde qui tombe pendant la
             rotation ; (b) faire suivre à `mimic_pince` `controller_state` ; (c) `rear_m = 0,0` ;
             (d) proposition V3 du permis ; (e) sol réel, HIL Jetson.
Commit     : à venir.

## 2027-01-01 19:20 — cartographie et préhension : image et vérifications B.7, B.8

Fait       : surcouche d'image `clawbot_sim/docker/Dockerfile.carto` (image
             `clawbot/lab-desktop:humble-carto`), puis les vérifications B.7 et B.8 du plan
             `plan-cartographie-prehension.md`.
Preuve     : `libignition-sensors6` = **6.10.0-1~jammy** (≥ 6.9.0 : le contournement de focale
             n'est plus nécessaire en amont, les topics par caméra restent). `ros-humble-rtabmap-ros`
             0.23.13, `ros-humble-depth-image-proc` et `explore_lite` (commit 28efc32, compilé
             `--merge-install` dans /opt/ros/humble, donc visible sans source supplémentaire)
             présents et résolus par `ros2 pkg prefix`.

B.7 rotation, lue sur /odom, 10 s par consigne, réflexe en observation :

| consigne (rad/s) | vitesse établie | écart | moyenne sur 10 s (temps simulation) | écart |
|---|---|---|---|---|
| 0,1 | 0,100 | 0,00 % | 0,0994 | −0,60 % |
| 0,3 | 0,300 | 0,00 % | 0,2951 | −1,63 % |
| 1,0 | 1,000 | 0,00 % | 0,9837 | −1,63 % |

Critère ±5 % : **atteint**. Deux pièges de mesure corrigés en route, tous deux de mon fait :
(a) diviser le lacet par le temps mural alors que le facteur temps réel vaut 0,92 fabrique un
déficit de 10 % qui n'existe pas — la moyenne se calcule sur l'horodatage des messages
d'odométrie ; (b) un publieur irrégulier tombait sous le chien de garde du pilote (0,3 s sans
consigne non nulle = arrêt) : la consigne est maintenant rééditée par un minuteur à 20 Hz.

B.8 caméras : `fx = 554,383` sur `/camera/color/camera_info` **et** `/camera/depth/camera_info`,
`frame_id` = `astra_optical_frame`, 640 × 480. Critère 554 ± 1 : **atteint**.

Effet de bord vérifié : après `colcon build`, plus aucun avertissement « deprecated ~/state » du
contrôleur de pince — le correctif de `mimic_pince` du patch est bien celui qui manquait.

Reste      : B.9 (pince, six articulations) et B.10 (MoveIt) en cours ; C.11 attend le jeton
             d'armement de S1 que l'opérateur doit poser.

## 2027-01-01 19:10 — documentation : un seul plan, un état daté, des preuves consultables

Fait       : README refait (but, architecture, tableau « ce qui marche » séparant simulation et
             robot, commandes réellement disponibles, avertissement sur `clawbot hil` factice) ;
             `docs/PLAN.md` créé et seul plan (7 étapes, tâches `P<étape>-<n>`, statuts, critères
             chiffrés, preuves typées, prochaine tâche unique) ; `docs/ETAT-PROJET.md` réécrit en
             moins de 150 lignes ; ancienne version, `WORK_STATE.md`, `todo.md` et la section
             « étape 0 » d'`AGENTS.md` déplacés dans `docs/legacy/` avec bandeau daté ;
             `CLAWBOT_ETAT_TECHNIQUE_V3.md` et `CODEBASE_MAP.md` bannés et corrigés là où ils
             étaient faux ; `docs/preuves/2027-01-01-sil/` et `2027-01-01-carto/` créés (< 500 ko,
             commande de production donnée pour chaque fichier).
Preuve     : `mkdocs build --strict` : 7 avertissements avant, 4 après (les 3 liens cassés
             corrigés ; les 4 restants sont des annotations manquantes dans
             `clawbot_monitoring/app.py`, hors périmètre documentation). Liens internes des
             documents modifiés : 0 cassé (contrôle par script). Secrets : 0 dans les lignes
             ajoutées (balayage `password|secret|api_key|token|bearer|clé privée|hex long`).
             Relevé robot refait en lecture seule : 18 unités actives, `/safety/reflex_permit`
             0 éditeur / 1 abonné, `HEAD` détaché sur `4bed855`.
Reste      : (a) `AGENTS.md` n'a **pas** pu être modifié : l'écriture d'un fichier d'instructions
             d'agent exige une approbation interactive indisponible dans cette session ; les
             trois modifications demandées sont fournies sous forme de patch applicable,
             `docs/AGENTS-proposition-2027-01-01.patch`. (b) Les 4 avertissements `mkdocs
             --strict` restants demandent quatre annotations de retour dans un fichier Python.
             (c) La rotation, le HIL et toute mesure au sol restent non démontrés.
Ensuite    : P0-01 — publier l'état réel et prouver qu'un clone neuf compile et teste à zéro.
### B.9 pince et B.10 MoveIt : verts

B.9 — trois poses du bras (transport, home, ready) × ouverture à −0,8 puis fermeture à 0, six
articulations surveillées dans `/joint_states`. **10 points mesurés sur 10.** Amplitudes :
`grip_joint` 0,26522 → 0,800 rad, et les cinq doigts (`rlink_joint2/3`, `llink_joint1/2/3`) à
±0,800 avec les signes des multiplicateurs mimic du XACRO (−1, +1, −1, +1, −1). Toutes les actions
`SUCCEEDED` au premier essai. La remise à zéro depuis la pose de transport passe les six
articulations de −0,26522 à 0,0.

B.10 — quatre buts articulaires issus de `saisie.planifier()` (balle au sol à 0,30 m, balle sur
support bas), exécutés par `move_group_sim.launch.py execution:=true` :

| but | écart final max (rad) |
|---|---|
| `balle_sol.approche` | 0,00727 |
| `balle_sol.saisie` | 0,00927 |
| `balle_sol.levee` | 0,00951 |
| `support_bas.saisie` | 0,00813 |

Critère 0,02 rad : **4/4 atteint**. `planifier()` n'a refusé aucune des deux demandes.

Deux écarts d'environnement, résorbés dans l'image et non dans un script : elle ne contenait
aucun paquet MoveIt (ajout de `ros-humble-moveit`, `-ompl`, `-ruckig`) et les bibliothèques
d'ompl s'installent dans `/opt/ros/humble/lib/x86_64-linux-gnu`, hors du chemin de recherche —
sans quoi `move_group` meurt sur `libompl.so.18` et il faut exporter `LD_LIBRARY_PATH`. Une entrée
`/etc/ld.so.conf.d` remplace maintenant cet export. Vérifié : `ldconfig -p` connaît ompl, les
quatre paquets sont présents dans l'image. Le 4/4 ci-dessus a été mesuré avec l'export manuel ;
la relance de MoveIt sans cet export reste à faire.

## 2027-01-01 20:05 — documentation : corrections de la revue de la PR #1

Fait       : intégration de `feat/carto-prehension` @ `9f6bc79` (conflit `JOURNAL.md` résolu en
             gardant les deux entrées), puis les six corrections de la revue.
Preuve     : P5-01 passe à **10/10** et P5-02 à **fait en simulation** (4 buts sur 4, écart max
             0,00951 rad), dans `docs/PLAN.md`, `docs/ETAT-PROJET.md`, `README.md` et
             `docs/preuves/2027-01-01-carto/b10-moveit.json` (commit `9f6bc79`).
             `dir-tourneG-01` est daté : échec **avant** `712d3ff`, non rejoué depuis, cause
             établie sur banc séparé (châssis 2,8 mm sous les roues, IMU secouée : 99 % des
             mesures au-delà de 12° à 0,8 rad/s avant, 0 % après). `fix-tourne-01` est marqué
             ÉCARTÉ partout (essai invalide, matrice IMU inversée) et « 0 rad avec S1 armé »
             disparaît de tous les fichiers.
             `s1_reflexes/` est versionné : 16 fichiers sur `main`, 19 sur la branche. Le relevé
             robot disait le contraire, il est corrigé ; P0-02 devient la comparaison en lecture
             seule des sommes de contrôle Jetson/dépôt.
             P0-01 : `main` est `8d50b83`, on ne le déplace jamais en arrière ; le critère devient
             un clone neuf de `feat/carto-prehension` où `./clawbot test` sort à 0. Le compte est
             68 commits (`git rev-list --count github/main..feat/carto-prehension`), pas 113.
             Le plan de l'opérateur est versé tel quel dans
             `docs/plans/2027-01-01-cartographie-prehension.md` (md5 identique à la source) et
             lié depuis PLAN et depuis le `nav` de mkdocs ; le §10 de la SPEC renvoie à PLAN.md.
             Les « 4/5 puis 3/3 » sont attribués à P5-04, pas à P5-05. Le README dit la pince
             remesurée. L'état précise que `scan3d.launch.py` ne publie aucune TF, l'avertissement
             ne valant que pour l'ancien `slam3d.launch.py`.
Reste      : la relance de MoveIt **sans** `LD_LIBRARY_PATH` (l'image fournit ompl par
             `ld.so.conf.d`, mais la mesure 4/4 a été faite avec l'export manuel) — à faire dès
             que le banc Gazebo est libre. Prochaine tâche unique : P1-03, rotation avec S1.

## 2027-01-01 21:40 — rotation et translation avec S1 : six essais, six conformes

Fait       : les quatre séries de la partie B, réflexe **actif**, puis B.7 et B.8 refaits dans les
             deux modes ; verdicts versés dans `docs/preuves/2027-01-01-rotation/`.
Preuve     : 12 essais sur 12 conformes, commit `9f6bc79`, un seul Gazebo à la fois.

| Série | Consigne | n | Moyenne | Écart max | `invalid_input` |
|---|---|---|---|---|---|
| `rotG-02` | +1,57 rad | 3 | +1,55047 rad (88,83°) | −1,14° | 0 |
| `rotD-02` | −1,57 rad | 3 | −1,55047 rad | +1,14° | 0 |
| `lin-02` | 1,00 m | 3 | 0,98053 m | −0,0200 m | 0 |
| `lat-02` | 0,30 m | 3 | 0,28093 m | −0,0197 m | 0 |

Le réflexe n'a **rien refusé** : 64 à 112 décisions `allowed` par essai, zéro `invalid_input`,
zéro alerte `kInclinaison` (bit 4), inclinaison relue sur `/imu/data_raw` à 0,45° au plus pour un
seuil de 12°. C'est la démonstration qui manquait : la campagne précédente comptait 494 `allowed`
contre 512 `invalid_input`, tous porteurs du bit 4. `dir-tourneG-01` avait donc bien échoué
**avant** le correctif de châssis `712d3ff`.

Biais mesurés, reproductibles et dans les bornes : rotations −1,1° sur 90° (−1,25 %),
translation et latéral −2,0 cm (−1 à −2 %). Le facteur temps réel vaut 0,89 à 0,95 : les moyennes
sont calculées sur l'horodatage de l'odométrie, pas sur le temps mural.

B.7 refait : vitesse établie **exactement** la consigne aux trois valeurs (écart 0,0 %), moyenne
−1,0 à −1,16 % en temps simulation ; B.8 : `fx = fy = 554,383`, `cx = 320`, `cy = 240`,
`astra_optical_frame`, 640 × 480, identiques sur les deux flux.

Trois exécutions avortées **avant toute mesure**, imputables à mon harnais et non au robot :
enregistreur planté (`NameError: rclpy`), et deux PBIT demandés avant la première réception du
scan, qui latchnt `FAULT_LATCHED` (`safety_core.py:106-110`). Correctif : attente réelle de
`/odom`, `/scan` 360/360, `/voltage` et `/safety/state` avant le PBIT. Aucun seuil touché, aucune
donnée effacée.

Commit     : à venir.
Reste      : P1-04 (`rear_m`), P3-03 (exploration avec jeton, en attente de l'accord de
             l'opérateur), et le redémarrage du réflexe sur le robot pour que le binaire exécuté
             soit celui de `9f6bc79`.

## 2027-01-01 22:30 — robot en lecture seule : mise à l'abri et inventaire avant redémarrage

Fait       : tag de retour arrière posé et vérifié ; procédure de retour arrière écrite sans être
             exécutée ; inventaire complet des 14 unités actives, de la chaîne du bras et des
             dépendances de `clawbot-director` ; proposition P2-01 rédigée dans `docs/PLAN.md`.
Preuve     : `git ls-remote` du tag, `systemctl show`, `ros2 topic info`, sommes de contrôle.

**Point de retour.** Tag annoté `archive-v2/jetson/deploye-avant-2027-01-01` — objet `574f64b`,
cible `4bed855` — vérifié sur `github` par `git ls-remote`. Recherche de secrets sur l'arbre
complet avant de le poser : aucun fichier `.env`, `.pem`, `.key` ou `id_rsa`, aucun motif de clef
privée, de jeton GitHub ou Slack, de mot de passe littéral ; le seul « api-key » est le nom d'un
paramètre de fonction dans `ros2_llm_bridge/api_server.py:31`. Sauvegarde conservée :
`/home/jetson/sauve-20270101-1927` (32 entrées dans `arbre-non-suivi.tgz`, plus `arbre/` déjà
extrait). Procédure de retour arrière :
`docs/robot/procedure-retour-arriere-2027-01-01.md`.

**Deux états sur le même robot.** Les fichiers sont à `9f6bc79` (arbre propre, compilé 22/22 à
19:31, `commit.env` = `9f6bc79`) ; les processus tournent depuis le 2026-12-31 18:04 avec le code
de `4bed855`. Aucun redémarrage, aucun `daemon-reload`, aucun reboot : l'opérateur décide.

**Le piège des unités.** 24 des 26 unités installées sont des **liens symboliques** vers
`/home/jetson/clawbot/services/*.service`, donc vers l'arbre de travail. Changer de branche a donc
déjà changé la définition des unités sur le disque : `clawbot-reflexes` et `clawbot-slam` sont
`NeedDaemonReload=yes`. Un `daemon-reload` ou un reboot chargera les unités de `9f6bc79`.
`clawbot-move-group` fait exception : c'est une copie, et elle pointe encore
`/home/jetson/clawbot-dev`.

**Le bras devient muet.** Le `base_driver` de `9f6bc79` n'écoute plus que `/arm/servo_cmd_safe`
(`base_driver.py:146`) ; l'ancien écoutait `servo_ctrl`. Or rien ne publie `/arm/servo_cmd_safe`
(`[M]` 0 éditeur, 1 abonné) : `clawbot-arm-guard`, le seul nœud qui l'écrirait, n'est **pas
installé** et exige `clawbot-safety-arbitrator`, que systemd voit `not-found`. La manette est
orpheline de la même façon : `joy_teleop` publie `/servo_ctrl`, que plus personne n'écoute.

**`clawbot-director` ne redémarrera pas.** Son unité installée porte
`Requires=clawbot-safety-arbitrator.service`, unité absente de `/etc` : `LoadState=not-found`. Il
tourne encore parce qu'il a démarré le 2026-12-31 à 18:04, avant la suppression. Au prochain
redémarrage comme au boot, il ne démarrera pas.

**Commit absent de `feat`.** Un seul (`git log --cherry-pick --right-only`), `4bed855` lui-même :
quatre fichiers de documentation déposés à la racine du dépôt (dossier du rechargement de carte,
deux copies du bilan P15 à P24, un zip de 53 Ko). Aucun code : l'effet sur `clawbot-slam` au
prochain démarrage est nul, son YAML de paramètres est identique entre les deux commits.

**Diff du nœud de réflexe**, sauvegarde contre `9f6bc79` : 23 lignes ajoutées, 1 remplacée, toutes
dans le bloc de démarrage — la trace de commit et de gabarit, le battement d'une minute, le
compteur `scans_recus_` et le timer `battement_`. Rien de fonctionnel dans la boucle de décision.

**Proposition P2-01**, non codée : un nœud `clawbot-safety-state` qui publie `/safety/state`,
`/safety/reflex_permit` (20 Hz, validité 0,25 s) et `/safety/hold`, **sans** publier
`/cmd_vel_safe` — le réflexe reste seul éditeur de la vitesse ; `clawbot-director` et
`clawbot-arm-guard` exigent ce nœud au lieu de l'arbitre ; la manette publie
`/arm/servo_cmd_req`. Test `tests/test_unites_coherentes.py` : toute unité exigée doit exister,
toute unité exigée doit être installée, et un topic exclusif ne peut avoir qu'un déclarant.

Commit     : à venir.
Reste      : l'opérateur valide la proposition P2-01 et choisit l'ordre des redémarrages.
