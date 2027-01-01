"""Interverrouillage base/bras et définition du hold — logique pure, sans rclpy.

Traçabilité : P2-01 (proposition validée le 2027-01-01), S1-03, S1-09, INV-02, INV-07.

Trois règles, et elles suffisent au défaut constaté :

1. **Le hold n'est pas le désarmement.** `hold` est vrai pour un arrêt d'urgence latché, pour
   `FAULT_LATCHED`, ou pour une mesure indispensable périmée. Être désarmé est un état normal,
   pas une interdiction : sinon `arm_trajectory_server` abandonne toute trajectoire avant même
   que l'on ait pu armer.
0. **L'interverrouillage ne donne jamais un permis.** Le permis vient de `SafetyAuthority`
   (armement, mode, homme-mort, suspension). Ce module ne peut que le **retirer** : désarmé,
   le résultat vaut toujours « blocked ».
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

import math
from dataclasses import dataclass
from typing import Optional

# --- Seuils de cette fonction, tous nouveaux : aucun seuil existant n'est modifié. -----------
# Immobilité de la base. À 0,10 m/s et 50 Hz, un tick de commande déplace 2 mm ; en dessous de
# 5 mm/s, la base n'a pas parcouru le quart de cette distance pendant un tick. La valeur est
# donc sous le bruit de quantification de la commande la plus lente que le banc utilise.
BASE_IMMOBILE_M_S = 0.005
# Une rotation sur place a une vitesse linéaire nulle : elle se juge à part. Valeur à confirmer
# sur le robot, où le bruit de l'odométrie n'a pas été mesuré.
BASE_IMMOBILE_RAD_S = 0.02
# Une demande de bras non renouvelée s'oublie : sinon elle serait accordée des minutes plus tard.
DEMANDE_VALIDITE_S = 1.0
# Une commande de bras plus récente que cela signifie que le bras travaille encore.
BRAS_ACTIF_S = 0.5
# Réservation accordée mais jamais utilisée : elle est rendue au bout de ce délai.
RESERVATION_ATTENTE_S = 5.0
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
        immobile_seuil_rad_s: float = BASE_IMMOBILE_RAD_S,
        immobile_duree_s: float = BASE_IMMOBILE_DUREE_S,
        transport_duree_s: float = BRAS_TRANSPORT_DUREE_S,
    ) -> None:
        self.stale_s = float(stale_s)
        self.immobile_seuil_m_s = float(immobile_seuil_m_s)
        self.immobile_seuil_rad_s = float(immobile_seuil_rad_s)
        self.immobile_duree_s = float(immobile_duree_s)
        self.transport_duree_s = float(transport_duree_s)

        self._immobile_depuis: Optional[float] = None
        self._transport_depuis: Optional[float] = None
        self._demande_t: Optional[float] = None
        self._commande_t: Optional[float] = None
        self._reserve_t: Optional[float] = None
        self._a_bouge = False

    # --- observations ---------------------------------------------------------------------
    def observe_base(self, vitesse_m_s: float, t: float, rotation_rad_s: float = 0.0) -> None:
        """Vitesses mesurées sur l'odométrie. Une valeur non finie vaut « en mouvement »."""
        v, w = abs(float(vitesse_m_s)), abs(float(rotation_rad_s))
        if (math.isfinite(v) and math.isfinite(w)
                and v <= self.immobile_seuil_m_s and w <= self.immobile_seuil_rad_s):
            if self._immobile_depuis is None:
                self._immobile_depuis = float(t)
        else:
            self._immobile_depuis = None

    def observe_bras(self, en_transport: bool, t: float) -> None:
        """Position mesurée du bras. Sortir du transport n'est PAS une demande : armé, le garde
        refuse le bras tant que la réservation n'est pas accordée, il ne pourrait donc jamais
        sortir. La demande est explicite (`demander_bras`) ou vient d'une commande."""
        if en_transport:
            if self._transport_depuis is None:
                self._transport_depuis = float(t)
        else:
            self._transport_depuis = None
            if self._reserve_t is not None:
                self._a_bouge = True

    def demander_bras(self, t: float) -> None:
        """Demande explicite, avant le premier mouvement."""
        if self._reserve_t is None:
            self._demande_t = float(t)

    def commande_bras(self, t: float) -> None:
        """Une commande de servo vient d'être demandée : le bras est actif."""
        self._commande_t = float(t)
        self.demander_bras(t)

    def base_immobile_depuis(self, t: float) -> Optional[float]:
        if self._immobile_depuis is None:
            return None
        return float(t) - self._immobile_depuis

    def _annuler(self) -> None:
        self._reserve_t = None
        self._demande_t = None
        self._a_bouge = False

    # --- décision -------------------------------------------------------------------------
    def decision(self, t: float, mesures: Mesures, estop_latche: bool, etat: str,
                 permis_vie: str) -> DecisionInterlock:
        """`permis_vie` : `SafetyAuthority.permis_reflexe()`. Il n'est jamais élargi ici."""
        t = float(t)
        perimees = mesures.perimees(self.stale_s)
        immobile = self.base_immobile_depuis(t)
        # Une odométrie périmée ne prouve pas l'immobilité, même si la dernière valeur était nulle.
        base_speed_zero = immobile is not None and "odom" not in perimees

        for actif, motif, texte in (
                (estop_latche, MOTIF_ESTOP, "estop latche"),
                (etat == "FAULT_LATCHED", MOTIF_FAULT, "defaut latche"),
                (bool(perimees), MOTIF_MESURE, "mesure perimee: " + ",".join(perimees))):
            if actif:
                self._annuler()
                return DecisionInterlock(True, motif, PERMIS_BLOQUE, False, base_speed_zero,
                                         False, texte)

        if self._demande_t is not None and t - self._demande_t > DEMANDE_VALIDITE_S:
            self._demande_t = None
        if (self._demande_t is not None and self._reserve_t is None
                and immobile is not None and immobile >= self.immobile_duree_s):
            self._reserve_t, self._demande_t, self._a_bouge = t, None, False

        invalider = False
        if self._reserve_t is not None:
            inactif = self._commande_t is None or t - self._commande_t >= BRAS_ACTIF_S
            rentre = (self._transport_depuis is not None
                      and t - self._transport_depuis >= self.transport_duree_s)
            servie = self._a_bouge or t - self._reserve_t >= RESERVATION_ATTENTE_S
            if rentre and inactif and servie:
                self._annuler()
                invalider = True

        if self._reserve_t is not None:
            return DecisionInterlock(False, "", PERMIS_BLOQUE, True, base_speed_zero, False,
                                     "bras reserve")
        if self._transport_depuis is None:
            return DecisionInterlock(False, "", PERMIS_BLOQUE, False, base_speed_zero,
                                     invalider, "bras hors transport")
        return DecisionInterlock(False, "", permis_vie, False, base_speed_zero, invalider,
                                 "ok" if permis_vie != PERMIS_BLOQUE else "permis: " + etat)

    # --- lecture ---------------------------------------------------------------------------
    @property
    def reservation(self) -> bool:
        return self._reserve_t is not None
