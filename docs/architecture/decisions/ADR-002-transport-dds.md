# ADR-002 — Transport DDS : confiner le domaine à l'hôte (cas A)

**Date :** 2026-11-22 · **Statut :** proposé · **Prompt :** P16
**Décideur :** opérateur (à valider)

## 1. Décision

**Cas A** : le domaine 28 est confiné au Jetson (`ROS_LOCALHOST_ONLY=1`), et la mémoire
partagée reste le transport par défaut. Aucun profil Fast DDS n'est chargé.

## 2. Mesures qui fondent la décision (P01, `docs/audit/2026-11-22-complements/`)

| Mesure | Résultat | Conséquence |
|---|---|---|
| M01 — SHM Fast DDS | 85 segments `fastrtps_*`, 11 Mo / 7,7 Go ; aucune unité ne pose `FASTRTPS_DEFAULT_PROFILES_FILE`, `RMW_IMPLEMENTATION` ni `ROS_LOCALHOST_ONLY` | La mémoire partagée **est** utilisée : la prémisse de l'audit (« tout passe en UDP sur le Wi-Fi », S13/S15/R06/O08) est **fausse** |
| M02 — la radio porte-t-elle l'image ? | Wi-Fi TX 4 065 o/s, RX 2 032 o/s ; boucle locale 37,4 Mo/s ; une image 640×480 yuv422 à 30 Hz pèse 18,4 Mo/s | L'image circule en local, pas sur la radio |
| M08 — ports en écoute | 8000, 8001, 8003, 9090, 8080 (et d'autres) | Les interfaces distantes sont HTTP ; le graphe n'est pas consommé à distance |
| M10 — outils MCP | Hermes tourne **sur** le Jetson, transport `stdio` | Aucun consommateur DDS distant |
| M03 — domaine 28 visible du réseau ? | **NON MESURÉ** (exige un second poste) | REQ-NET-010 reste une démonstration à faire ; le confinement ne peut pas être *prouvé* aujourd'hui, seulement *imposé* |

## 3. Écart trouvé à l'écriture de cette ADR

`services/orbbec-camera.service` porte, seule,
`Environment=FASTRTPS_DEFAULT_PROFILES_FILE=/home/jetson/clawbot/fastdds_profile.xml`.
C'est exactement le cas que le prompt signale : un participant avec une configuration de
découverte différente des autres. Le profil du dépôt déclare un transport UDP seul
(`useBuiltinTransports=false`), donc **sans mémoire partagée** — le charger désactiverait
le transport qui fonctionne (M01). L'unité est corrigée : l'override disparaît.

## 4. Conséquences

- Aucune régression de cadence attendue : M02 montre que rien de volumineux ne passait par
  le réseau.
- Un poste distant (RViz, développement) **ne verra plus** le domaine 28 : c'est la
  contrepartie acceptée du cas A. Le jour où ce besoin apparaît, il faudra passer au cas B
  (profil avec SHM intra-hôte + UDP borné à une interface, ou serveur de découverte), et
  basculer toutes les unités en une fois.
- `fastdds_profile.xml` (UDP seul) reste au dépôt mais n'est plus référencé : il est marqué
  obsolète et ne doit pas être chargé.
