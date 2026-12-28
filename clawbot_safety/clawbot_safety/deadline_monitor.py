"""Instrumentation temporelle et surveillance des échéances critiques S1 (CB-052-B / S1-11 / V05).

Mesure : période réelle, durée de callback, dépassements consécutifs et maximum observé.
Toute violation répétée du budget critique produit un statut `INHIBIT` (jamais ignoré).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class TimingStatus(str, Enum):
    OK = "OK"
    DEGRADED = "DEGRADED"
    INHIBIT = "INHIBIT"


@dataclass(frozen=True)
class TimingSample:
    status: TimingStatus
    callback_ms: float
    period_ms: Optional[float]
    max_callback_ms: float
    consecutive_misses: int
    total_misses: int
    reason: str = "ok"


class DeadlineMonitor:
    def __init__(
        self,
        max_callback_ms: float = 20.0,
        max_period_ms: float = 75.0,
        inhibit_after_consecutive_misses: int = 3,
    ) -> None:
        self.max_callback_ms = float(max_callback_ms)
        self.max_period_ms = float(max_period_ms)
        self.inhibit_after_consecutive_misses = int(inhibit_after_consecutive_misses)
        self._last_tick_mono: Optional[float] = None
        self.max_observed_callback_ms: float = 0.0
        self.consecutive_misses: int = 0
        self.total_misses: int = 0

    def record_tick(self, now_mono_s: float, callback_ms: float) -> TimingSample:
        cb = float(callback_ms)
        if cb > self.max_observed_callback_ms:
            self.max_observed_callback_ms = cb

        period_ms: Optional[float] = None
        if self._last_tick_mono is not None:
            period_ms = (float(now_mono_s) - self._last_tick_mono) * 1000.0
        self._last_tick_mono = float(now_mono_s)

        missed_cb = cb > self.max_callback_ms
        missed_period = period_ms is not None and (period_ms < 0.0 or period_ms > self.max_period_ms)

        if missed_cb or missed_period:
            self.consecutive_misses += 1
            self.total_misses += 1
            why = "callback_overrun" if missed_cb else "period_overrun"
            if self.consecutive_misses >= self.inhibit_after_consecutive_misses:
                return TimingSample(
                    TimingStatus.INHIBIT, cb, period_ms,
                    self.max_observed_callback_ms, self.consecutive_misses, self.total_misses,
                    f"critical_deadline_breach:{why}",
                )
            return TimingSample(
                TimingStatus.DEGRADED, cb, period_ms,
                self.max_observed_callback_ms, self.consecutive_misses, self.total_misses,
                why,
            )

        self.consecutive_misses = 0
        return TimingSample(
            TimingStatus.OK, cb, period_ms,
            self.max_observed_callback_ms, 0, self.total_misses, "ok",
        )
