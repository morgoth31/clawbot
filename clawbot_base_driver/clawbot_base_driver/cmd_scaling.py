"""Mise à l'échelle des commandes de vitesse — logique pure, testable hors ROS.

La carte Rosmaster attend des m/s et des rad/s, pas des unités internes. ERR-009 vient de deux
choses distinctes : un seuil mort dans le MCU qui ignore les petites consignes, et un gain
d'échelle entre la consigne et la vitesse réelle. Ce module traite la première, borne la seconde,
et laisse le gain mesurable (`LINEAR_GAIN`, `ANGULAR_GAIN`) pour l'étalonnage physique.
"""

DEADBAND_RATIO = 0.02   # 2 % de la commande max : sous ce seuil le MCU n'agit pas
MAX_LINEAR = 0.35       # m/s, butée logicielle du X3 Plus
MAX_ANGULAR = 2.0       # rad/s

# Gains à ajuster après la mesure physique des 2 m (Tâche 1.2). 1.0 = pas de correction.
LINEAR_GAIN = 1.0
ANGULAR_GAIN = 1.0


def _finite(value: float) -> float:
    """Une valeur NaN ou infinie ne doit jamais atteindre le MCU."""
    if value is None:
        return 0.0
    value = float(value)
    if value != value or value in (float("inf"), float("-inf")):
        return 0.0
    return value


def scale_linear(value: float, gain: float = LINEAR_GAIN) -> float:
    """Consigne linéaire bornée et sortie de la bande morte, en m/s."""
    value = _finite(value) * gain
    if abs(value) <= MAX_LINEAR * DEADBAND_RATIO:
        return 0.0
    return max(-MAX_LINEAR, min(MAX_LINEAR, value))


def scale_angular(value: float, gain: float = ANGULAR_GAIN) -> float:
    """Consigne angulaire bornée et sortie de la bande morte, en rad/s."""
    value = _finite(value) * gain
    if abs(value) <= MAX_ANGULAR * DEADBAND_RATIO:
        return 0.0
    return max(-MAX_ANGULAR, min(MAX_ANGULAR, value))


def scale_cmd_vel(vx: float, vy: float, wz: float) -> tuple[float, float, float]:
    """Trame prête pour `set_car_motion(vx, vy, wz)`."""
    return scale_linear(vx), scale_linear(vy), scale_angular(wz)


# Signe du retour encodeur. L'inversion observée venait de la trame : le driver annonçait
# car_type=1 (X3, moteurs 370) alors que le châssis est un X3 Plus (moteurs 520). Avec
# car_type=2 dans la trame ET en EEPROM, le STM32 renvoie un signe positif natif (mesuré
# le 2026-11-11 : échelon +0,05 -> retour positif, sans emballement). Aucune correction.
FEEDBACK_SIGN = 1.0


def feedback(value: float, sign: float = FEEDBACK_SIGN) -> float:
    """Vitesse mesurée remise dans la convention ROS (avance = +x).

    Le paramètre `sign` doit valoir strictement +1.0 (car_type=2 X3 Plus) ou -1.0.
    """
    if sign not in (-1.0, 1.0):
        raise ValueError(f"sign invalide ({sign!r}) : attendu -1.0 ou +1.0")
    return _finite(value) * sign


#: pas de rampe par appel de commande (m/s). À 10-20 Hz, cela borne l'accélération demandée
#: et empêche l'intégrateur du STM32 de windup pendant le temps mort de friction statique.
RAMP_STEP = 0.05


def ramp_cmd(prev, target, max_delta=RAMP_STEP):
    """Approche la consigne par petits pas au lieu d'un échelon.

    Exception, et elle est de sécurité : une consigne nulle passe sans rampe. La rampe
    protège l'intégrateur du MCU d'un échelon de *consigne*, elle n'a pas à retarder une
    demande d'arrêt. À 20 Hz et 0,05 m/s par message, arrêter 0,30 m/s demanderait six
    messages, soit 300 ms — cinq fois le budget d'arrêt du §4 (60 ms), et le réflexe ne
    pourrait plus jamais arrêter la base.
    """
    out = []
    for p, t in zip(prev, target):
        cible = _finite(t)
        if cible == 0.0:
            out.append(0.0)
            continue
        delta = max(-max_delta, min(max_delta, cible - _finite(p)))
        out.append(_finite(p) + delta)
    return tuple(out)


#: Impulsion de décollage : le MCU ne bouge pas avant ~1 s à cause de la friction statique.
#: On dépasse brièvement la consigne pour casser l'adhérence, puis on y revient.
KICK_FACTOR = 1.8
KICK_S = 0.25


def kick_boost(target, elapsed_s, factor=KICK_FACTOR, window_s=KICK_S):
    """Multiplie la consigne pendant la fenêtre de décollage, puis la laisse telle quelle."""
    if elapsed_s >= window_s or target == 0.0:
        return target
    return target * factor
