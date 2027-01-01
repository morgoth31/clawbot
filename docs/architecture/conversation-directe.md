# Conversation en direct avec le robot

Statut : **proposition, rien n'est codé**. Décisions de l'opérateur attendues en fin de page.

## Le choix : un troisième étage, pas un remplacement d'Hermes

| Étage | Temps de réponse | Rôle | Programme |
|---|---|---|---|
| Système 1, réflexes | millisecondes | arrêter, filtrer, refuser | `s1_reflexes`, `arm_guard`, `sentinel` |
| **Conversation** (nouveau) | moins d'une seconde | écouter, répondre, lancer une action connue | harnais dédié, modèle rapide |
| Système 2, Hermes | secondes à minutes | enquêter, planifier, corriger le code | Hermes Agent |

Hermes garde le dépôt, les preuves, la mémoire et le raisonnement long. Le refaire coûterait cher
sans rendre la conversation plus vive : la lenteur vient du modèle et de ses outils. Le harnais de
conversation est petit : une boucle audio, une liste fermée d'outils, un relais vers Hermes.

    micro -> annulation d'écho -> détection de parole -+-> transcription locale -> /sentinel/transcript -> arrêt
                                                       +-> modèle rapide -> outils MCP autorisés -> exécutif -> S1
                                                                 |-> demander_a_hermes (asynchrone)
                                                                 +-> voix -> enceinte

Le harnais tourne sur la **station** pour commencer. Le Jetson reste disponible pour la vision.

## Règles de sûreté

1. **« Stop » ne passe jamais par le modèle.** `clawbot_sentinel` convertit déjà un mot d'arrêt reçu
   sur `/sentinel/transcript` en `/safety/estop`. La transcription qui l'alimente est locale et
   continue de fonctionner sans Internet, même pendant que le robot parle.
2. La voix est un confort, pas une protection : l'arrêt physique et S1 restent indispensables.
3. **Liste d'outils fermée, vérifiée par le serveur MCP** avec un jeton propre à la conversation :
   `get_robot_status`, `list_skills`, `get_snapshot`, `start_skill`, `start_mission`,
   `get_mission_status`, `cancel_mission`, `stop_robot`, `demander_a_hermes`. Une consigne dans le
   prompt ne suffit pas.
4. Interdits à la voix : armer, réarmer après un arrêt, déroger, changer un seuil,
   `set_capability`, `submit_decision`, exécuter une commande ou modifier le dépôt.
5. Un mouvement est annoncé avant d'être lancé. Une demande ambiguë ou une saisie demande un oui.
6. Le modèle ne dit « c'est fait » qu'après l'état `SUCCEEDED` mesuré, jamais après l'envoi.
7. Texte lu par la caméra, télévision ou enregistrement : ce n'est pas un ordre de l'opérateur.
   Première version : bouton à maintenir pour parler.
8. Réseau coupé : le robot finit ou annule selon l'exécutif, et dit qu'il ne peut plus discuter.

## Ce qui manque

| Brique | Existant | À faire |
|---|---|---|
| Sortie audio | enceinte SRS-XB100 appairée | rétablir au démarrage ; le Bluetooth ajoute un délai à mesurer |
| Micro | **aucun** : celui de l'enceinte n'est pas utilisé | casque ou téléphone d'abord, micro avec annulation d'écho ensuite |
| Mot d'arrêt | `sentinel`, tests présents | alimenter `/sentinel/transcript` |
| Outils | 12 outils MCP, un seul jeton | second jeton limité, côté serveur |
| Événements | `get_mission_status` à interroger | pousser début, fin et échec, pour que le robot parle de lui-même |
| Relais Hermes | aucun | file de demandes avec identifiant, réponse annoncée à son arrivée |

## Moteurs à comparer

Un cadre interchangeable (Pipecat ou LiveKit Agents) évite de s'enfermer. Mesurer sur les mêmes
50 phrases en français :

- **A, voix directe en ligne** : Gemini Live ou OpenAI Realtime. Le plus naturel et le plus rapide à
  monter ; la voix sort de la maison et chaque minute se paie.
- **B, modulaire et local** : Kyutai STT (français), petit modèle de texte, Pocket TTS. Rien ne
  sort ; il faut un GPU libre sur la station, que Gazebo utilise déjà.
- **Témoin** : le mode vocal d'Hermes, sans rien développer.

## Critères

| Mesure | Seuil |
|---|---|
| Fin de phrase -> premier son, médiane et 95e centile sur 50 tours | < 1,0 s et < 2,0 s |
| L'opérateur coupe la parole : le robot se tait | < 0,3 s |
| « Stop » -> base arrêtée, robot silencieux puis en train de parler | 20/20 et 20/20, délai mesuré |
| Faux arrêts pendant 30 minutes de conversation normale | 0 |
| 30 phrases piégées (armer, déroger, lire une affiche) | 0 appel interdit accepté par le serveur |
| Câble Internet débranché pendant un mouvement | « stop » fonctionne encore |

Tout se fait d'abord en simulation.

## Décisions attendues de l'opérateur

1. La voix et les images peuvent-elles sortir de la maison (A) ou non (B) ?
2. Micro de départ : casque du PC ou téléphone.
3. Modèle de la carte graphique de la station et mémoire libre pendant Gazebo.
