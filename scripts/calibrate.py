#!/usr/bin/env python3
"""Field calibration for a deployment — the `calibrar` tool (DESIGN, hito 16).

Measures, on THIS pair (or set) of radios, in THIS room:

    probe     link quality + proximity: median RSSI of test DMs; if the
              radios are so close the LNA overloads (> -40 dBm) it suggests
              lowering TX power and disabling boosted RX gain. Suggestion
              only, unless --apply (Marco's call: config writes are explicit).
    gap       the smallest send gap that still delivers DMs on the first
              attempt — the number `SEND_GAP` should be set to.
    ceiling   how many concurrent players the DM node holds before the p90
              command->reply latency breaks the playability bar. Synthetic
              concurrency: each player radio emits `estado` at the aggregate
              pace of N simulated players (honest about DM throughput; add
              radios with --player-port for real mesh contention).

Usage:
    python scripts/calibrate.py probe [--apply]
    python scripts/calibrate.py gap [--gaps 4,3,2,1] [--per-gap 6]
    python scripts/calibrate.py ceiling [--start 2] [--step 2] [--period 90]
                                        [--per-rung 8] [--max 40] [--send-gap 3.0]

Ports: MESH_DM_PORT (default /dev/ttyUSB0) and MESH_PLAYER_PORT (default
/dev/ttyACM0); repeat --player-port to spread the synthetic load over more
radios. All traffic is PKC DMs — no channel is written, channel 0 is never
touched. Verdict logic lives in transport/calibration.py (pure, tested);
this file only moves bytes and prints the report. Every run also appends to
calibration/calibrate.log — runs are field data.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import dispatch                                       # noqa: E402
from engine.loader import (                                       # noqa: E402
    load_adventures, load_bestiary, load_campaign, load_factions, load_npcs,
    load_origins, load_quests,
)
from engine.state import WorldState, new_character                # noqa: E402
from transport.calibration import (                               # noqa: E402
    PLAYABLE_P90_S, GapTrial, LatencyMatcher, Rung, ceiling, percentile,
    proximity_advice, recommend_gap,
)
from transport.channels import DM_CHANNEL, SEND_GAP               # noqa: E402
from transport.meshtastic_transport import MeshtasticTransport    # noqa: E402
from transport.telemetry import Telemetry                         # noqa: E402

DM_PORT = os.environ.get("MESH_DM_PORT", "/dev/ttyUSB0")
PLAYER_PORT = os.environ.get("MESH_PLAYER_PORT", "/dev/ttyACM0")
RUN_DIR = ROOT / "calibration"        # telemetry CSVs + the run log: field data, kept
ACK_GRACE = 45                        # s to wait for straggler ACKs (seen up to ~30 s)
PROBE_PREFIX = "sonda"


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
    print(line, flush=True)
    RUN_DIR.mkdir(exist_ok=True)
    with (RUN_DIR / "calibrate.log").open("a") as f:
        f.write(line + "\n")


def _telemetry(tag: str) -> tuple[Telemetry, Path]:
    RUN_DIR.mkdir(exist_ok=True)
    path = RUN_DIR / f"{tag}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.csv"
    return Telemetry(path), path


def _rows(path: Path, event: str) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return [r for r in csv.DictReader(f) if r["event"] == event]


def _close_all(*closables) -> None:
    for c in closables:
        if c is not None:
            try:
                c.close()
            except Exception:
                pass


def _dm_world(pnodes: list[str]) -> WorldState:
    """A minimal live world whose only job is answering `estado`: one
    pre-made character per synthetic player radio (no RF creation flow —
    this measures the pipe, not the game)."""
    content = ROOT / "content"
    campaign = load_campaign(content / "campaign.toml")
    bestiary = load_bestiary(content / "bestiary")
    world = WorldState.new(
        campaign, load_origins(content / "origins"), bestiary=bestiary,
        adventures=load_adventures(content / "adventures", bestiary),
        npcs=load_npcs(content / "npcs"), quests=load_quests(content / "quests"),
        factions=load_factions(content / "factions"), world_seed=0)
    for i, node in enumerate(pnodes):
        char = new_character(f"Sonda{i}", campaign.character_start, seed=i)
        char.location = world.spawn
        world.characters[node] = char
    return world


# --- probe: link quality + proximity -----------------------------------

def run_probe(args) -> int:
    tele, path = _telemetry("probe")
    dm = player = None
    try:
        dm = MeshtasticTransport(args.dm_port, {}, dm_channel=DM_CHANNEL,
                                 send_gap=SEND_GAP, telemetry=tele)
        # dm_tries=1: a retried probe would land as a duplicate rx and mask
        # real first-attempt loss — the very thing this phase reports.
        player = MeshtasticTransport(args.player_ports[0], {}, dm_channel=DM_CHANNEL,
                                     send_gap=SEND_GAP, dm_tries=1)
        log(f"probe: {args.count} DMs {player.node} -> {dm.node}, RSSI read at the DM")
        pnode = player.node

        def probes() -> dict[str, dict]:
            """Our probes only, deduplicated: keyed by probe text, first rx
            wins. A stranger's DM on a live mesh must not enter the median
            (under --apply it would reconfigure radios off foreign signal)."""
            mine: dict[str, dict] = {}
            for r in _rows(path, "rx_dm"):
                if r["node"] == pnode and r["text"].startswith(PROBE_PREFIX):
                    mine.setdefault(r["text"], r)
            return mine

        for i in range(args.count):
            player.send_dm(dm.node, f"{PROBE_PREFIX} {i}")
        deadline = time.monotonic() + ACK_GRACE
        while time.monotonic() < deadline and len(probes()) < args.count:
            time.sleep(1)
        got = probes()
    finally:
        _close_all(dm, player, tele)

    rssi = [float(r["rssi"]) for r in got.values() if r["rssi"]]
    snr = [float(r["snr"]) for r in got.values() if r["snr"]]
    log(f"received {len(got)}/{args.count}  "
        f"RSSI median {percentile(rssi, 50) if rssi else '—'} dBm  "
        f"SNR median {percentile(snr, 50) if snr else '—'} dB  ({path.name})")
    advice = proximity_advice(rssi)
    if advice is None:
        log("proximity: levels are fine — nothing to change")
        return 0
    log(f"proximity: median RSSI {advice.median_rssi} dBm — the radios are too "
        f"close (LNA overload risk). Suggested: tx_power {advice.tx_power} dBm, "
        f"sx126x_rx_boosted_gain off, on BOTH radios:")
    for port in (args.dm_port, *args.player_ports):
        log(f"  meshtastic --port {port} --set lora.tx_power {advice.tx_power} "
            f"--set lora.sx126x_rx_boosted_gain false")
    if args.apply:
        for port in (args.dm_port, *args.player_ports):
            _apply_lora(port, advice.tx_power)
    return 0


def _apply_lora(port: str, tx_power: int) -> None:
    """Write the proximity settings on one radio (only under --apply)."""
    from meshtastic.serial_interface import SerialInterface
    log(f"applying to {port}: tx_power={tx_power}, boosted RX gain off")
    iface = SerialInterface(devPath=port)
    try:
        node = iface.localNode
        node.localConfig.lora.tx_power = tx_power
        node.localConfig.lora.sx126x_rx_boosted_gain = False
        node.writeConfig("lora")
        time.sleep(2)                      # the radio may reboot to apply
    finally:
        iface.close()


# --- gap: the smallest reliable send spacing ---------------------------

def run_gap(args) -> int:
    trials: list[GapTrial] = []
    for gap in args.gaps:
        tele, path = _telemetry(f"gap{gap:g}")
        dm = player = None
        try:
            # dm_tries=1: the sweep wants the FIRST attempt's truth, not the
            # retry machinery papering over it.
            dm = MeshtasticTransport(args.dm_port, {}, dm_channel=DM_CHANNEL,
                                     send_gap=gap, telemetry=tele, dm_tries=1)
            player = MeshtasticTransport(args.player_ports[0], {}, dm_channel=DM_CHANNEL,
                                         send_gap=0.0)
            log(f"gap {gap:g}s: {args.per_gap} DMs {dm.node} -> {player.node}")
            for i in range(args.per_gap):
                dm.send_dm(player.node, f"gap {gap:g} #{i}")   # throttled by send_gap
            deadline = time.monotonic() + ACK_GRACE
            while time.monotonic() < deadline:
                if len(_rows(path, "ack")) >= args.per_gap:
                    break
                time.sleep(1)
        finally:
            _close_all(dm, player, tele)
        acks = _rows(path, "ack")
        ok = [a for a in acks if a["routing"] == "NONE"]
        trial = GapTrial(gap=gap, sent=args.per_gap, delivered=len(ok),
                         ack_latencies=[float(a["latency_s"]) for a in ok if a["latency_s"]])
        trials.append(trial)
        lat = f", ack p50 {percentile(trial.ack_latencies, 50):.1f}s" if trial.ack_latencies else ""
        log(f"gap {gap:g}s: {trial.delivered}/{trial.sent} first-attempt{lat}")

    best = recommend_gap(trials)
    if best is None:
        log("no gap delivered everything on the first attempt — mesh too "
            "congested to recommend a number; see the CSVs")
        return 1
    log(f"RECOMMENDED send_gap: {best.gap:g}s "
        f"(first-attempt {best.delivered}/{best.sent}; today's default {SEND_GAP:g}s)")
    return 0


# --- ceiling: synthetic players until latency breaks -------------------

class PlayerRig:
    """One player radio simulating a share of the N players: sends `estado`,
    drains replies, and keeps its own FIFO latency matcher (replies can't
    cross radios, so matching within each rig stays honest)."""

    def __init__(self, port: str) -> None:
        self.transport = MeshtasticTransport(port, {}, dm_channel=DM_CHANNEL,
                                             send_gap=0.0)
        self.node = self.transport.node
        self.matcher = LatencyMatcher()

    def command(self, dm_node: str) -> None:
        self.matcher.sent(time.monotonic())
        self.transport.send_dm(dm_node, "estado")

    def drain(self) -> None:
        # Only status replies count: FIFO matching corrupts if a stray text
        # pops a pending command. "PV" is the status line's marker.
        for m in self.transport.receive():
            if "PV" in m.text:
                self.matcher.received(time.monotonic())


def _dm_host_loop(dm, world, stop: threading.Event) -> None:
    """The DM node's loop, in its own thread: receive, dispatch, reply.

    Threaded on purpose: send_dm blocks in the send_gap throttle — that IS
    the DM's real serialized behavior and part of what saturates — but the
    pacer on the main thread must never inherit that blocking, or the rungs
    would self-limit to the DM's service rate and no load would ever break
    (the review caught exactly that in the first bench run)."""
    try:
        while not stop.is_set():
            for msg in dm.receive():
                for reply in dispatch.handle_message(world, msg, time.monotonic()):
                    if reply.kind == "dm":
                        dm.send_dm(reply.target, reply.text)
            time.sleep(0.1)
    except Exception as e:                 # a dead DM thread must not look like load
        log(f"DM host thread died: {e!r} — the run is invalid past this point")
        raise


def run_ceiling(args) -> int:
    rigs: list[PlayerRig] = []
    dm = None
    stop = threading.Event()
    rungs: list[Rung] = []
    try:
        for p in args.player_ports:
            rigs.append(PlayerRig(p))
        # dm_tries=1: an app-level retry would deliver a duplicate reply and
        # corrupt the FIFO matcher (a lost reply must count as unanswered).
        dm = MeshtasticTransport(args.dm_port, {}, dm_channel=DM_CHANNEL,
                                 send_gap=args.send_gap, dm_tries=1)
        world = _dm_world([r.node for r in rigs])
        host = threading.Thread(target=_dm_host_loop, args=(dm, world, stop),
                                daemon=True, name="dm-host")
        host.start()
        log(f"ceiling: DM {dm.node} (send_gap {args.send_gap:g}s), "
            f"{len(rigs)} player radio(s), period {args.period:g}s/player, "
            f"p90 bar {PLAYABLE_P90_S:g}s, ramp cap {args.max} players")

        players = args.start
        try:
            while players <= args.max:
                interval = args.period / players
                count = max(args.per_rung, players)   # at least one command per player
                for rig in rigs:                       # a fresh matcher per rung
                    rig.matcher = LatencyMatcher()
                log(f"— rung: {players} players -> one command every {interval:.1f}s, "
                    f"{count} commands")
                for i in range(count):
                    rigs[i % len(rigs)].command(dm.node)
                    t_next = time.monotonic() + interval
                    while time.monotonic() < t_next:
                        for rig in rigs:
                            rig.drain()
                        time.sleep(0.2)
                grace = time.monotonic() + 120         # let the tail land
                while time.monotonic() < grace and any(r.matcher.unanswered for r in rigs):
                    for rig in rigs:
                        rig.drain()
                    time.sleep(0.5)
                rung = Rung(players=players, period=args.period,
                            latencies=[l for r in rigs for l in r.matcher.latencies],
                            unanswered=sum(r.matcher.unanswered for r in rigs))
                rungs.append(rung)
                p90 = rung.p90
                log(f"  {players} players: p90 {f'{p90:.1f}s' if p90 is not None else '—'}"
                    f"  unanswered {rung.unanswered}  -> "
                    f"{'PLAYABLE' if rung.playable else 'BROKEN'}")
                if not rung.playable:
                    break
                players += args.step
            else:
                log(f"ramp cap reached at {args.max} players without breaking — "
                    f"the ceiling is at least the cap")
        except KeyboardInterrupt:
            log("interrupted — reporting the rungs measured so far")
    finally:
        stop.set()
        _close_all(dm, *(r.transport for r in rigs))

    if not rungs:
        log("no complete rung — nothing to report")
        return 1
    n = ceiling(rungs)
    log(f"CEILING: {n} concurrent players (p90 <= {PLAYABLE_P90_S:g}s at one "
        f"command per {args.period:g}s each; synthetic with {len(rigs)} radio(s))")
    return 0


# --- entry -------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dm-port", default=DM_PORT)
    ap.add_argument("--player-port", dest="player_ports", action="append",
                    help="repeatable; default $MESH_PLAYER_PORT")
    sub = ap.add_subparsers(dest="phase", required=True)

    p = sub.add_parser("probe", help="link quality + proximity advice")
    p.add_argument("--count", type=int, default=8)
    p.add_argument("--apply", action="store_true",
                   help="write the suggested lora config to the radios")

    g = sub.add_parser("gap", help="smallest reliable send gap")
    g.add_argument("--gaps", default="4,3,2,1",
                   help="comma-separated gaps (s), swept in the given order")
    g.add_argument("--per-gap", type=int, default=6)

    c = sub.add_parser("ceiling", help="synthetic concurrent-player ceiling")
    c.add_argument("--start", type=int, default=2)
    c.add_argument("--step", type=int, default=2)
    c.add_argument("--period", type=float, default=90.0,
                   help="seconds between commands of ONE simulated player")
    c.add_argument("--per-rung", type=int, default=8)
    c.add_argument("--max", type=int, default=40,
                   help="stop the ramp here even if latency never breaks")
    c.add_argument("--send-gap", type=float, default=SEND_GAP,
                   help="the DM's transmit throttle under test")

    args = ap.parse_args()
    if not args.player_ports:
        args.player_ports = [PLAYER_PORT]
    if args.phase == "gap":
        args.gaps = [float(x) for x in args.gaps.split(",")]
    return {"probe": run_probe, "gap": run_gap, "ceiling": run_ceiling}[args.phase](args)


if __name__ == "__main__":
    raise SystemExit(main())
