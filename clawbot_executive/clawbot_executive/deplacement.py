"""Boucle de déplacement : proportionnelle saturée, arrêt de sûreté (REQ-EXEC-003/004).

Logique pure : l'horloge et les consignes sont injectées, la période est une
propriété de la boucle (20 Hz), donc la latence d'arrêt est bornée par construction.
"""
from __future__ import annotations

from dataclasses import dataclass

CODES_SAFETY = {
    "HOLD": "SAFETY_HOLD",
    "SAFETY_HOLD": "SAFETY_HOLD",
    "SENSOR_STALE": "SENSOR_STALE",
    "ESTOP_LATCHED": "ESTOP_LATCHED",
    "LOW_VOLTAGE": "LOW_VOLTAGE",
    # DEC-LAB-10 : un arrêt protecteur pour obstacle est un refus de mouvement, pas un
    # silence. Sans ces entrées, `code_safety` rendait None et le skill continuait à
    # publier une consigne que S1 annulait : la boucle tournait jusqu'au délai et le
    # bilan ne disait pas pourquoi le robot n'avait pas bougé.
    "PROTECTIVE_STOP": "SAFETY_OBSTACLE",
    "OBSTACLE_STOP": "SAFETY_OBSTACLE",
    "SAFE_IDLE": "SAFETY_NOT_ARMED",
}

# Liste blanche : un état qui n'est pas explicitement autorisant refuse le mouvement.
# Une liste noire laissait passer tout état non cartographié — `UNKNOWN` au démarrage,
# `BOOT_INHIBITED`, `FAULT_LATCHED`, `STOPPING`, `MAINTENANCE` — c'est-à-dire une
# porte ouverte à chaque fois que S1 n'était pas dans un état connu du skill.
ETATS_AUTORISANTS = frozenset({"ARMED_AUTONOMOUS"})


def code_safety(safety_state: str, estop_latched: bool,
                protective_stop: str | None = None,
                safety_reason: str = "") -> str | None:
    """Code à rendre si la sûreté interdit le mouvement, sinon None.

    `protective_stop` est le motif d'écrasement publié par S1 : il est TRANSITOIRE et
    n'apparaît pas dans `state` (qui reste ARMED_AUTONOMOUS). L'ignorer revenait à
    traiter un arrêt protecteur comme un silence et à laisser le skill publier une
    consigne que S1 annulait — constaté en LAB-03 sur obstacle.

    Fail-closed : seuls les états de `ETATS_AUTORISANTS` autorisent. Un état vide,
    inconnu ou non cartographié vaut refus (`SAFETY_NOT_ARMED`), jamais permission.
    """
    if estop_latched:
        return "ESTOP_LATCHED"
    for motif in (protective_stop, safety_reason):
        if motif and CODES_SAFETY.get(str(motif).upper()):
            return CODES_SAFETY[str(motif).upper()]
    etat = str(safety_state or "").upper()
    if etat in CODES_SAFETY:
        return CODES_SAFETY[etat]
    if etat in ETATS_AUTORISANTS:
        return None
    return "SAFETY_NOT_ARMED"


@dataclass
class Pas:
    vitesse_mps: float
    progress: float
    termine: bool
    code: str | None = None


class Deplacement:
    """Poursuit une cible (distance ou angle) à vitesse bornée."""

    def __init__(self, cible_m: float, max_speed: float, gain: float = 1.0,
                 tolerance_m: float = 0.02, periode_s: float = 0.05,
                 sans_progres_s: float = 5.0, progression_min_m: float = 0.005,
                 resolution_m: float = 0.025):
        if cible_m == 0.0:
            raise ValueError("cible nulle : rien à parcourir")
        self.cible = abs(cible_m)
        self.signe = 1.0 if cible_m > 0 else -1.0
        self.max_speed = abs(max_speed)
        self.gain = gain
        self.tolerance = tolerance_m
        self.periode_s = periode_s
        # DEC-LAB-10 : une consigne publiée n'est pas un mouvement. Si la distance
        # parcourue n'a pas augmenté de plus de `progression_min_m` depuis
        # `sans_progres_s`, la boucle rend un échec explicite plutôt que de tourner.
        #
        # La fenêtre est en secondes RÉELLES alors que le déplacement se produit en
        # temps simulé : à facteur temps réel 0,2, cinq secondes réelles valent une
        # seconde de simulation, soit 1 cm à 1 cm/s en fin d'approche. Un seuil plus
        # serré déclarait « bloqué » un robot qui avançait encore (mesuré en LAB-03 :
        # 0,253 m parcourus sur 0,30, arrêté par le détecteur, pas par S1).
        self.sans_progres_s = sans_progres_s
        self.progression_min_m = progression_min_m
        # Résolution démontrée de la base : le déficit d'une marche est additif et vaut
        # 0,0196 m (consigne 0,250 -> 0,2305 ; 0,271 -> 0,2514), soit exactement la
        # tolérance de 0,02 m. Quand le robot s'immobilise à moins de cette résolution de
        # la cible, il a fait ce qu'il pouvait : on le déclare sur la mesure, au lieu
        # d'appeler « blocage » un écart que la mécanique explique.
        self.resolution_m = resolution_m
        self._meilleure = 0.0
        self._dernier_progres: float | None = None
        self._premier_tick: float | None = None

    def pas(self, avance_m: float, safety_code: str | None,
            maintenant_s: float | None = None) -> Pas:
        """Prochain consigne. `maintenant_s` active la détection d'absence de progrès.

        Sans horodatage, la boucle se comporte comme avant (utile aux tests unitaires
        de saturation) ; le skill, lui, fournit toujours l'instant courant.
        """
        if safety_code:
            return Pas(0.0, self._progress(avance_m), True, safety_code)
        parcouru = abs(avance_m)
        erreur = self.cible - parcouru
        if erreur <= self.tolerance:
            return Pas(0.0, 1.0, True, None)
        if maintenant_s is not None:
            instant = float(maintenant_s)
            if self._premier_tick is None:
                self._premier_tick = instant
                self._dernier_progres = instant
            if parcouru > self._meilleure + self.progression_min_m:
                self._meilleure = parcouru
                self._dernier_progres = instant
            elif self._dernier_progres is not None and \
                    instant - self._dernier_progres >= self.sans_progres_s:
                # Consigne émise, aucun déplacement : ce n'est pas un succès, ni une
                # attente. C'est un blocage, et il doit remonter comme tel.
                if erreur <= self.resolution_m:
                    return Pas(0.0, self._progress(parcouru), True, None)
                return Pas(0.0, self._progress(parcouru), True, "NO_PROGRESS")
        vitesse = min(self.gain * erreur, self.max_speed)
        return Pas(self.signe * vitesse, self._progress(parcouru), False, None)

    def _progress(self, avance_m: float) -> float:
        return max(0.0, min(1.0, abs(avance_m) / self.cible))
