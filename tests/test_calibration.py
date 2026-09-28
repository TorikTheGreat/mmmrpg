"""The calibration verdicts (hito 16): pure logic, no radios.

The thresholds these encode are field decisions recorded in DESIGN — the
proximity RSSI line, first-attempt delivery as the gap bar, and Marco's
playability bar of p90 <= 60 s — so each gets a test that would fail if a
refactor quietly moved it.
"""

import pytest

from mmmrpg.transport.calibration import (
    PLAYABLE_P90_S, RSSI_TOO_CLOSE, GapTrial, LatencyMatcher, Rung, ceiling,
    percentile, proximity_advice, recommend_gap,
)


# --- percentile (nearest rank) ------------------------------------------

def test_percentile_nearest_rank():
    values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]
    assert percentile(values, 50) == 50.0
    assert percentile(values, 90) == 90.0
    assert percentile(values, 100) == 100.0


def test_percentile_uses_ceil_so_a_small_sample_tail_cannot_hide():
    """8 samples: p90 must land on the 8th (ceil(7.2)), not the 7th — one
    5-minute straggler in 8 replies has to show in the number."""
    assert percentile([5.0] * 7 + [300.0], 90) == 300.0


def test_percentile_of_empty_is_an_error_not_a_zero():
    with pytest.raises(ValueError):
        percentile([], 90)


# --- proximity ----------------------------------------------------------

def test_a_hot_link_gets_turn_it_down_advice():
    advice = proximity_advice([-25.0, -28.0, -30.0])
    assert advice is not None
    assert advice.disable_boosted_gain
    assert advice.tx_power < 10                 # a bench-safe power, not a boost


def test_a_normal_link_gets_no_advice():
    assert proximity_advice([-70.0, -80.0, -65.0]) is None


def test_one_reflected_packet_does_not_trigger_the_advice():
    """Judged on the median: a single anomalous strong reading among normal
    ones must not reconfigure anyone's radio."""
    assert proximity_advice([-20.0, -75.0, -80.0, -70.0, -72.0]) is None


def test_no_readings_no_advice():
    assert proximity_advice([]) is None
    assert RSSI_TOO_CLOSE == -40                # the documented field threshold


# --- send-gap sweep -----------------------------------------------------

def test_the_smallest_fully_delivering_gap_wins():
    trials = [GapTrial(gap=4.0, sent=6, delivered=6),
              GapTrial(gap=2.0, sent=6, delivered=6),
              GapTrial(gap=1.0, sent=6, delivered=4)]     # too fast: drops
    best = recommend_gap(trials)
    assert best is not None and best.gap == 2.0


def test_no_recommendation_when_nothing_delivers_cleanly():
    trials = [GapTrial(gap=4.0, sent=6, delivered=5),
              GapTrial(gap=2.0, sent=6, delivered=3)]
    assert recommend_gap(trials) is None


# --- latency matching ---------------------------------------------------

def test_fifo_matching_pairs_in_order():
    m = LatencyMatcher()
    m.sent(0.0)
    m.sent(10.0)
    m.received(5.0)          # answers the first command
    m.received(30.0)         # answers the second
    assert m.latencies == [5.0, 20.0]
    assert m.unanswered == 0


def test_lost_commands_are_counted_not_averaged_away():
    m = LatencyMatcher()
    m.sent(0.0)
    m.sent(1.0)
    m.received(2.0)
    assert m.unanswered == 1


def test_a_stray_reply_with_nothing_pending_is_ignored():
    m = LatencyMatcher()
    m.received(1.0)          # e.g. a straggler from the previous rung
    assert m.latencies == [] and m.unanswered == 0


# --- the playability bar ------------------------------------------------

def test_a_rung_is_playable_when_p90_holds_the_bar():
    fast = [10.0] * 9 + [55.0]
    assert Rung(players=4, period=90, latencies=fast, unanswered=0).playable


def test_a_slow_tail_breaks_the_rung():
    slow = [10.0] * 8 + [70.0, 80.0]            # p90 lands on the tail
    assert not Rung(players=4, period=90, latencies=slow, unanswered=0).playable


def test_an_unanswered_command_breaks_the_rung_regardless_of_speed():
    """A lost command is worse than a slow one: it must fail the rung even
    if every answered command was instant."""
    r = Rung(players=4, period=90, latencies=[1.0] * 20, unanswered=1)
    assert r.p90 is None and not r.playable


def test_the_ceiling_is_the_last_playable_rung():
    rungs = [Rung(2, 90, [5.0] * 10, 0),
             Rung(4, 90, [20.0] * 10, 0),
             Rung(6, 90, [80.0] * 10, 0)]       # broke here
    assert ceiling(rungs) == 4
    assert PLAYABLE_P90_S == 60.0               # Marco's recorded threshold


def test_no_playable_rung_means_ceiling_zero():
    assert ceiling([Rung(2, 90, [90.0] * 5, 0)]) == 0
