"""Interverrouillage base/bras et définition du hold — logique pure, sans rclpy.

Traçabilité : P2-01 (proposition validée le 2027-01-01), S1-03, S1-09, INV-02, INV-07.

Trois règles, et elles suffisent au défaut constaté :

1. **Le hold n'est pas le désarmement.** `hold` est vrai pour un arrêt d'urgence latché, pour
   `FAULT_LATCHED`, ou pour une mesure indispensable périmée. Être désarmé est un état normal,
   pas une interdiction : sinon `arm_trajectory_server` abandonne toute trajectoire avant même
   que l'on ait pu armer.
2. **Une seule autorisation à la fois.** Le bras ne peut bouger que pendant une *réservation*,
   accordée lorsque la base est mesurée immobile depuis `BASE_IMMOBILE_DUREE_S`. Pendant la
   réservation, le permis de la base vaut « blocked ». Base et bras ne sont jamais autorisés
   ensemble.
3. **La base ne repart pas sur une consigne ancienne.** À la fin de la réservation, la commande
   qui dormait dans le tampon est invalidée : il faut une commande fraîche.

`base_speed_zero` vient de la **mesure** (vitesse d'odométrie), jamais de la consigne : un nœud
de sûreté qui déduirait l'immobilité de ce qu'il a demandé se mentirait à lui-même.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

# --- Seuils de cette fonction, tous nouveaux : aucun seuil existant n'est modifié. -----------
# Immobilité de la base. À 0,10 m/s et 50 Hz, un tick de commande déplace 2 mm ; en dessous de
# 5 mm/s, la base n'a pas parcouru le quart de cette distance pendant un tick. La valeur est
# donc sous le bruit de quantification de la commande la plus lente que le banc utilise.
BASE_IMMOBILE_M_S = 0.005
# Durée d'immobilité exigée avant d'accorder la réservation (imposée par la consigne P2-01).
BASE_IMMOBILE_DUREE_S = 0.5
# Durée de présence en transport et au repos exigée pour clore la réservation.
BRAS_TRANSPORT_DUREE_S = 0.5
# Validité du permis publié : au-delà, le réflexe et le bras doivent s'arrêter d'eux-mêmes.
PERMIS_VALIDITE_S = 0.25

PERMIS_AUTONOME = "autonomous"
PERMIS_BLOQUE = "blocked"

MOTIF_ESTOP = "ESTOP"
MOTIF_FAULT = "FAULT_LATCHED"
MOTIF_MESURE = "MESURE_INDISPENSABLE_PERIMEE"


def permis_valide(t_publication: float, t_maintenant: float,
                  validite_s: float = PERMIS_VALIDITE_S) -> bool:
    """Le permis publié vaut-il encore ?

    C'est la seule chose qui arrête la base quand le nœud d'état meurt : il n'a plus personne
    pour publier « blocked », donc l'expiration du dernier permis doit suffire. Un permis dont
    l'horodatage vient du futur (horloge qui recule) est refusé : mieux vaut un arrêt qu'une
    autorisation fondée sur une mesure impossible.
    """
    age = float(t_maintenant) - float(t_publication)
    return 0.0 <= age <= float(validite_s)


@dataclass(frozen=True)
class Mesures:
    """Âges des mesures indispensables, en secondes. `None` vaut « jamais reçue »."""

    age_odom_s: Optional[float]
    age_scan_s: Optional[float]
    age_imu_s: Optional[float]
    age_voltage_s: Optional[float]
    age_arm_s: Optional[float]

    def perimees(self, stale_s: float) -> list:
        """Liste des mesures périmées, nommées. Une mesure absente est périmée."""
        noms = []
        for nom, age in (("odom", self.age_odom_s), ("scan", self.age_scan_s),
                         ("imu", self.age_imu_s), ("voltage", self.age_voltage_s),
                         ("arm", self.age_arm_s)):
            if age is None or age > stale_s:
                noms.append(nom)
        return noms


@dataclass(frozen=True)
class DecisionInterlock:
    hold: bool
    motif_hold: str
    permis_base: str
    reservation_bras: bool
    base_speed_zero: bool
    invalider_commandes_base: bool
    motif: str


class BaseArmInterlock:
    """État d'autorisation base/bras. Aucune entrée n'est supposée : tout est mesuré."""

    def __init__(
        self,
        stale_s: float = 2.0,
        immobile_seuil_m_s: float = BASE_IMMOBILE_M_S,
        immobile_duree_s: float = BASE_IMMOBILE_DUREE_S,
        transport_duree_s: float = BRAS_TRANSPORT_DUREE_S,
    ) -> None:
        self.stale_s = float(stale_s)
        self.immobile_seuil_m_s = float(immobile_seuil_m_s)
        self.immobile_duree_s = float(immobile_duree_s)
        self.transport_duree_s = float(transport_duree_s)

        self._immobile_depuis: Optional[float] = None
        self._transport_depuis: Optional[float] = None
        self._vitesse_derniere = None
        self._demande_bras = False
        self._reservation = False
        self._invalider = False

    # --- observations ---------------------------------------------------------------------
    def observe_base(self, vitesse_m_s: float, t: float) -> None:
        """Vitesse mesurée sur l'odométrie, en m/s (norme du plan)."""
        self._vitesse_derniere = float(vitesse_m_s)
        if abs(float(vitesse_m_s)) <= self.immobile_seuil_m_s:
            if self._immobile_depuis is None:
                self._immobile_depuis = float(t)
        else:
            self._immobile_depuis = None

    def observe_bras(self, en_transport: bool, actif: bool, t: float) -> None:
        """Position du bras et activité de la pince/poignet.

        Sortir du transport **est** la demande de réservation : c'est le seul signal dont on
        dispose aussi bien sur le robot (angles mesurés) qu'en simulation (articulations), et
        il ne peut pas être oublié par un appelant. La demande explicite reste possible, mais
        elle n'est pas nécessaire.
        """
        if en_transport and not actif:
            if self._transport_depuis is None:
                self._transport_depuis = float(t)
        else:
            self._transport_depuis = None
            if not en_transport and not self._reservation:
                self._demande_bras = True

    def demander_bras(self, t: float) -> None:
        """Une commande de bras vient d'arriver : la réservation est demandée."""
        if not self._reservation:
            self._demande_bras = True

    def base_immobile_depuis(self, t: float) -> Optional[float]:
        if self._immobile_depuis is None:
            return None
        return float(t) - self._immobile_depuis

    # --- décision -------------------------------------------------------------------------
    def decision(self, t: float, mesures: Mesures, estop_latche: bool,
                 etat: str) -> DecisionInterlock:
        perimees = mesures.perimees(self.stale_s)
        self._invalider = False

        if estop_latche:
            self._reservation = False
            self._demande_bras = False
            return DecisionInterlock(True, MOTIF_ESTOP, PERMIS_BLOQUE, False, True, False,
                                     "estop latche")
        if etat == "FAULT_LATCHED":
            self._reservation = False
            self._demande_bras = False
            return DecisionInterlock(True, MOTIF_FAULT, PERMIS_BLOQUE, False, True, False,
                                     "defaut latche")
        if perimees:
            self._reservation = False
            self._demande_bras = False
            return DecisionInterlock(True, MOTIF_MESURE, PERMIS_BLOQUE, False, True, False,
                                     "mesure perimee: " + ",".join(perimees))

        immobile = self.base_immobile_depuis(t)
        base_speed_zero = immobile is not None

        # Ouverture de la réservation : demande + base mesurée immobile assez longtemps.
        if (self._demande_bras and not self._reservation
                and immobile is not None and immobile >= self.immobile_duree_s):
            self._reservation = True
            self._demande_bras = False
            # Le bras va quitter le transport : son chronomètre de retour repart de zéro,
            # sinon une présence au repos antérieure à la réservation la clorait aussitôt.
            self._transport_depuis = None

        # Clôture : le bras est revenu en transport et ne bouge plus.
        if self._reservation and self._transport_depuis is not None:
            if (float(t) - self._transport_depuis) >= self.transport_duree_s:
                self._reservation = False
                # La consigne de base qui dormait dans le tampon ne doit pas repartir seule.
                self._invalider = True

        if self._reservation:
            return DecisionInterlock(False, "", PERMIS_BLOQUE, True, base_speed_zero,
                                     False, "bras reserve")
        # Bras hors de sa position de transport et sans réservation : la base reste bloquée.
        # Déplacer la base avec le bras déployé est exactement ce que le gabarit interdit.
        if self._transport_depuis is None:
            return DecisionInterlock(False, "", PERMIS_BLOQUE, False, base_speed_zero,
                                     self._invalider, "bras hors transport")
        return DecisionInterlock(False, "", PERMIS_AUTONOME, False, base_speed_zero,
                                 self._invalider, "ok")

    # --- lecture ---------------------------------------------------------------------------
    @property
    def reservation(self) -> bool:
        return self._reservation

    @property
    def demande_bras(self) -> bool:
        return self._demande_bras
