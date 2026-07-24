"""Pure measurement logic for field calibration (no serial I/O here).

`scripts/calibrate.py` drives the radios and feeds what happened into these
evaluators; keeping them pure makes every verdict testable without hardware
and every threshold visible in one place. Three measurements, one per
deliverable of the field milestone:

- **Proximity**: bench radios sit centimeters apart, which overloads the
  LNA and *worsens* delivery. RSSI above `RSSI_TOO_CLOSE` means "lower the
  TX power / turn off the boosted gain" — the most likely failure mode of a
  crowded real playtest, caught before it ruins one.
- **Send gap**: the smallest pause between our transmissions that still
  delivers on the first attempt. Smaller = snappier game; too small and the
  half-duplex radio talks over its own ACKs.
- **Airtime ceiling**: how many concurrent players the DM node can serve
  before latency breaks the playability bar (Marco's threshold: p90 of
  command->reply within 60 s). Concurrency is synthetic for now — one
  player radio emitting at the aggregate pace of N — so the number measures
  DM throughput, not mesh contention; re-run with more radios for the
  honest figure.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

RSSI_TOO_CLOSE = -40      # dBm; stronger than this = radios too close (LNA overload)
SAFE_TX_POWER = 2         # dBm to suggest for bench/table distances
PLAYABLE_P90_S = 60.0     # Marco's bar: 90% of replies within a minute is playable


def percentile(values: list[float], p: float) -> float:
    """The nearest-rank percentile (p in 0..100) of a non-empty list.

    Nearest-rank uses ceil, not round: with 8 samples, p90 must be the 8th
    (ceil(7.2)), not the 7th — rounding down would let 1 slow reply in 8
    hide entirely from the number that decides playability."""
    if not values:
        raise ValueError("percentile of an empty list")
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


# --- proximity ---------------------------------------------------------

@dataclass
class ProximityAdvice:
    median_rssi: float
    tx_power: int             # suggested new TX power (dBm)
    disable_boosted_gain: bool


def proximity_advice(rssi_values: list[float]) -> ProximityAdvice | None:
    """Whether the link is hot enough to warrant turning power down.

    Judged on the median so one reflected packet can't trigger it; None
    means the levels are fine and nothing should be suggested."""
    readings = [r for r in rssi_values if isinstance(r, (int, float))]
    if not readings:
        return None
    median = percentile(readings, 50)
    if median <= RSSI_TOO_CLOSE:
        return None
    return ProximityAdvice(median_rssi=median, tx_power=SAFE_TX_POWER,
                           disable_boosted_gain=True)


# --- send-gap sweep ----------------------------------------------------

@dataclass
class GapTrial:
    """One rung of the sweep: `sent` probes spaced by `gap` seconds, of which
    `delivered` got a clean first-attempt ACK (routing NONE, attempt 1)."""
    gap: float
    sent: int
    delivered: int
    ack_latencies: list[float] = field(default_factory=list)

    @property
    def rate(self) -> float:
        return self.delivered / self.sent if self.sent else 0.0


def recommend_gap(trials: list[GapTrial], min_rate: float = 1.0) -> GapTrial | None:
    """The smallest gap whose first-attempt delivery rate holds the bar.

    None when no rung passes — the caller should then report the sweep raw
    rather than recommend a number nothing supports."""
    passing = [t for t in trials if t.rate >= min_rate]
    if not passing:
        return None
    return min(passing, key=lambda t: t.gap)


# --- airtime ceiling ---------------------------------------------------

class LatencyMatcher:
    """Pair commands with replies first-in-first-out.

    The synthetic players all share one radio and one node id, so replies
    cannot be matched by addressee; FIFO is honest as long as the DM answers
    in order, which the single-threaded host loop guarantees. Commands still
    unanswered when the rung closes are reported separately — a lost command
    is worse than a slow one and must not just vanish from the average."""

    def __init__(self) -> None:
        self._pending: list[float] = []
        self.latencies: list[float] = []

    def sent(self, t: float) -> None:
        self._pending.append(t)

    def received(self, t: float) -> None:
        if self._pending:
            self.latencies.append(t - self._pending.pop(0))

    @property
    def unanswered(self) -> int:
        return len(self._pending)


@dataclass
class Rung:
    """One step of the ramp: `players` synthetic players, each commanding
    every `period` seconds (aggregate: one command every period/players)."""
    players: int
    period: float
    latencies: list[float]
    unanswered: int

    @property
    def p90(self) -> float | None:
        """p90 over everything sent: an unanswered command counts as slower
        than any answered one (None = worse than any number)."""
        if self.unanswered:
            return None
        if not self.latencies:
            return None
        return percentile(self.latencies, 90)

    @property
    def playable(self) -> bool:
        p90 = self.p90
        return p90 is not None and p90 <= PLAYABLE_P90_S


def ceiling(rungs: list[Rung]) -> int:
    """The highest player count whose rung was playable, 0 if none.

    The ramp stops at the first failing rung, so this is simply the last
    passing one — but computed defensively over the whole list in case a
    re-run mixes orders."""
    return max((r.players for r in rungs if r.playable), default=0)
