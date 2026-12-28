"""Instrumentation temporelle complète S1 (CB-052-B / R-22 / S1-11, S1-12, V05).

Mesure :
  - Temps écoulé (`perf_counter_ns`), temps CPU thread (`thread_time_ns`) et processus (`process_time_ns`)
    **par nom de callback** (distingue travail Python vs préemption OS / blocage DDS).
  - Périodes inter-ticks, intervalles réels entre publications (`/cmd_vel_safe`), compteurs réels
    de dépassements d'échéances (`late_ticks`, `callback_overruns`).
  - Distributions temporelles bornées (`count`, `min`, `p50`, `p95`, `p99`, `max`), pas seulement les max.
  - Coût propre de l'instrumentation (`instrumentation_overhead_us`).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
import math
from time import perf_counter_ns, process_time_ns, thread_time_ns
from typing import Deque, Dict, Optional


class TimingStatus(str, Enum):
    OK = "OK"
    DEGRADED = "DEGRADED"
    INHIBIT = "INHIBIT"


@dataclass(frozen=True)
class DistributionStats:
    count: int
    min_ms: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float


@dataclass(frozen=True)
class TimingSample:
    status: TimingStatus
    callback_ms: float
    period_ms: Optional[float]
    max_callback_ms: float
    consecutive_misses: int
    total_misses: int
    reason: str = "ok"


def compute_distribution(samples: Deque[float]) -> Optional[DistributionStats]:
    if not samples:
        return None
    ordered = sorted(samples)
    n = len(ordered)

    def _pct(p: float) -> float:
        idx = min(n - 1, max(0, int(math.ceil(p * n)) - 1))
        return round(ordered[idx], 4)

    return DistributionStats(
        count=n,
        min_ms=round(ordered[0], 4),
        p50_ms=_pct(0.50),
        p95_ms=_pct(0.95),
        p99_ms=_pct(0.99),
        max_ms=round(ordered[-1], 4),
    )


class DeadlineMonitor:
    """Moniteur temporel déterministe à mémoire bornée (sans allocation lourde en boucle)."""

    def __init__(
        self,
        max_callback_ms: float = 20.0,
        max_period_ms: float = 75.0,
        inhibit_after_consecutive_misses: int = 3,
        window_samples: int = 2000,
    ) -> None:
        self.max_callback_ms = float(max_callback_ms)
        self.max_period_ms = float(max_period_ms)
        self.inhibit_after_consecutive_misses = int(inhibit_after_consecutive_misses)
        self._window_samples = int(window_samples)

        self._last_tick_mono: Optional[float] = None
        self._last_pub_mono: Optional[float] = None
        self.max_observed_callback_ms: float = 0.0
        self.consecutive_misses: int = 0
        self.total_misses: int = 0
        self.late_ticks: int = 0
        self.callback_overruns: Dict[str, int] = {}

        self._cb_elapsed: Dict[str, Deque[float]] = {}
        self._cb_thread_cpu: Dict[str, Deque[float]] = {}
        self._cb_proc_cpu: Dict[str, Deque[float]] = {}
        self._tick_periods: Deque[float] = deque(maxlen=self._window_samples)
        self._pub_intervals: Deque[float] = deque(maxlen=self._window_samples)
        self._overhead_ms: Deque[float] = deque(maxlen=self._window_samples)

    def begin_callback(self) -> tuple[int, int, int]:
        """Capture (perf_ns, thread_ns, proc_ns) à l'entrée d'un callback."""
        return perf_counter_ns(), thread_time_ns(), process_time_ns()

    def end_callback(self, name: str, start_tokens: tuple[int, int, int]) -> float:
        """Enregistre temps écoulé, CPU thread, CPU processus et coût de l'instrumentation."""
        t0 = perf_counter_ns()
        elapsed_ms = (t0 - start_tokens[0]) / 1e6
        thread_ms = (thread_time_ns() - start_tokens[1]) / 1e6
        proc_ms = (process_time_ns() - start_tokens[2]) / 1e6

        self._cb_elapsed.setdefault(name, deque(maxlen=self._window_samples)).append(elapsed_ms)
        self._cb_thread_cpu.setdefault(name, deque(maxlen=self._window_samples)).append(thread_ms)
        self._cb_proc_cpu.setdefault(name, deque(maxlen=self._window_samples)).append(proc_ms)
        if elapsed_ms > self.max_observed_callback_ms:
            self.max_observed_callback_ms = elapsed_ms
        if elapsed_ms > self.max_callback_ms:
            self.callback_overruns[name] = self.callback_overruns.get(name, 0) + 1

        overhead_ms = (perf_counter_ns() - t0) / 1e6
        self._overhead_ms.append(overhead_ms)
        return elapsed_ms

    def record_publication(self, now_mono_s: float) -> Optional[float]:
        """Enregistre l'intervalle réel entre deux publications consécutives (`/cmd_vel_safe`)."""
        interval_ms: Optional[float] = None
        if self._last_pub_mono is not None:
            interval_ms = (float(now_mono_s) - self._last_pub_mono) * 1000.0
            self._pub_intervals.append(interval_ms)
        self._last_pub_mono = float(now_mono_s)
        return interval_ms

    def record_tick(self, now_mono_s: float, callback_ms: float) -> TimingSample:
        cb = float(callback_ms)
        if cb > self.max_observed_callback_ms:
            self.max_observed_callback_ms = cb

        period_ms: Optional[float] = None
        if self._last_tick_mono is not None:
            period_ms = (float(now_mono_s) - self._last_tick_mono) * 1000.0
            self._tick_periods.append(period_ms)
        self._last_tick_mono = float(now_mono_s)

        missed_cb = cb > self.max_callback_ms
        missed_period = period_ms is not None and (period_ms < 0.0 or period_ms > self.max_period_ms)
        if missed_period:
            self.late_ticks += 1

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

    def summary(self) -> Dict[str, object]:
        """Exporte les distributions complètes (p50/p95/p99/max), compteurs et coût d'instrumentation."""
        def _as_dict(st: Optional[DistributionStats]) -> Optional[Dict[str, float]]:
            return st.__dict__ if st is not None else None

        return {
            "late_ticks": self.late_ticks,
            "total_misses": self.total_misses,
            "callback_overruns": dict(self.callback_overruns),
            "tick_period_ms": _as_dict(compute_distribution(self._tick_periods)),
            "pub_interval_ms": _as_dict(compute_distribution(self._pub_intervals)),
            "instrumentation_overhead_ms": _as_dict(compute_distribution(self._overhead_ms)),
            "callbacks": {
                name: {
                    "elapsed_ms": _as_dict(compute_distribution(vals)),
                    "thread_cpu_ms": _as_dict(compute_distribution(self._cb_thread_cpu[name])),
                    "process_cpu_ms": _as_dict(compute_distribution(self._cb_proc_cpu[name])),
                }
                for name, vals in self._cb_elapsed.items()
            },
        }
