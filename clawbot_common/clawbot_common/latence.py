"""Fenêtre glissante de mesures, sans allocation dans le callback (REQ-PERF-001).

L'arbitre publie la latence de la chaîne perception → consigne : l'âge du `/scan` utilisé
et la période de publication de `/cmd_vel_safe`. Le calcul doit être assez léger pour
tourner à 20 Hz sans créer de gigue : le tampon est alloué une fois, à la construction,
et les écritures écrasent la plus ancienne valeur.
"""
from __future__ import annotations


class FenetreGlissante:
    """Tampon circulaire préalloué et percentiles linéaires (même définition que numpy)."""

    def __init__(self, taille: int = 600):
        if taille < 1:
            raise ValueError("taille doit être >= 1")
        self.capacite = taille
        self._valeurs = [0.0] * taille     # alloué une fois, jamais agrandi
        self._index = 0
        self._compte = 0

    # ── écriture ─────────────────────────────────────────────────────────────
    def ajouter(self, valeur: float) -> None:
        self._valeurs[self._index] = float(valeur)
        self._index = (self._index + 1) % self.capacite
        if self._compte < self.capacite:
            self._compte += 1

    def vider(self) -> None:
        self._index = 0
        self._compte = 0

    # ── lecture ──────────────────────────────────────────────────────────────
    def taille(self) -> int:
        """Nombre d'échantillons retenus (au plus la capacité)."""
        return self._compte

    def _ordonnees(self) -> list[float]:
        if self._compte < self.capacite:
            return sorted(self._valeurs[: self._compte])
        return sorted(self._valeurs)

    def percentile(self, p: float) -> float:
        """Percentile par interpolation linéaire, sur les valeurs retenues."""
        if self._compte == 0:
            return 0.0
        valeurs = self._ordonnees()
        rang = (float(p) / 100.0) * (len(valeurs) - 1)
        bas = int(rang)
        haut = min(bas + 1, len(valeurs) - 1)
        fraction = rang - bas
        return valeurs[bas] + (valeurs[haut] - valeurs[bas]) * fraction

    def maximum(self) -> float:
        return max(self._valeurs[: self._compte]) if self._compte else 0.0

    def minimum(self) -> float:
        return min(self._valeurs[: self._compte]) if self._compte else 0.0

    def resume(self) -> dict[str, float]:
        """Ce que publie l'arbitre : p50, p99, max et le nombre d'échantillons."""
        return {"p50": self.percentile(50), "p99": self.percentile(99),
                "max": self.maximum(), "n": self._compte}
