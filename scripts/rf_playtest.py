#!/usr/bin/env python3
"""Drive the persistent world over real RF, paced gently for shared airtime.

The same engine as the simulator, over two serial radios (a DM node and a
scripted player): create a character, look around, walk between rooms, buy
something. Every transmission is throttled (`send_gap`) so we are polite to the
shared LoRa band; each command is confirmed against the DM's world state and
only resent after a long, patient interval. The DM side reuses the production
host's `channel_map` / `transition_aware_send`, so this exercises the real
channel handling. Logs, timestamped, to rf_playtest.log.

    python scripts/rf_playtest.py

Scope note: this covers the **world** half only. Driving an adventure needs a
way to earn its hook (the diegetic entry prologue), which does not exist yet
— once it does, add those steps to `plan` below.
"""

from __future__ import annotations

import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import combat, dispatch, story                                    # noqa: E402
from engine.loader import (                                                   # noqa: E402
    load_adventures, load_bestiary, load_campaign, load_origins,
)
from engine.mesh_host import channel_map, transition_aware_send               # noqa: E402
from engine.state import WorldState                                           # noqa: E402
from transport.channels import DM_CHANNEL, SEND_GAP, WORLD_CHANNELS, allocate  # noqa: E402
from transport.meshtastic_transport import MeshtasticTransport                # noqa: E402

DM_PORT = "/dev/ttyUSB0"
PLAYER_PORT = "/dev/ttyUSB1"
TURN_LIMIT = 900                 # 15 min turns so RF latency never expires them
RESEND_AFTER = 240               # patient: resend a stalled command only after this long
LOG = ROOT / "rf_playtest.log"
CONTENT = ROOT / "content"


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
    print(line, flush=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def main() -> int:
    log("=== RF playtest (world) starting ===")
    campaign = load_campaign(CONTENT / "campaign.toml")
    origins = load_origins(CONTENT / "origins")
    bestiary = load_bestiary(CONTENT / "bestiary")
    adventures = load_adventures(CONTENT / "adventures", bestiary)
    world = WorldState.new(campaign, origins, adventures=adventures, bestiary=bestiary,
                           world_seed=0)
    world.campaign.turn_limit = TURN_LIMIT

    channels = channel_map(world)
    dm = MeshtasticTransport(DM_PORT, channels, dm_channel=DM_CHANNEL, send_gap=SEND_GAP)
    player = MeshtasticTransport(PLAYER_PORT, allocate(world.world_locations, WORLD_CHANNELS),
                                 dm_channel=DM_CHANNEL, send_gap=SEND_GAP)
    dm_node, pnode = dm.node, player.node
    log(f"DM {dm_node} on {DM_PORT} | player {pnode} on {PLAYER_PORT} | "
        f"send_gap {SEND_GAP}s | world {channels}")

    def pump() -> None:
        nonlocal channels
        now = time.monotonic()
        for msg in dm.receive():
            log(f"  DM<-RF  {msg.kind} from {msg.sender} ch={msg.channel} {msg.text!r}")
            replies = dispatch.handle_message(world, msg, now)
            channels = transition_aware_send(
                dm, replies, world, channels,
                on_send=lambda r: log(f"  DM->RF  {r.kind}->{r.target} {r.text!r}"))
        timed = combat.tick(world, now) + story.advance_story(world)
        channels = transition_aware_send(
            dm, timed, world, channels,
            on_send=lambda r: log(f"  DM->RF* {r.kind}->{r.target} {r.text!r}"))
        for m in player.receive():
            log(f"  PL<-RF  {m.kind} ch={m.channel} {m.text!r}")

    def send_dm(text: str) -> None:
        log(f"PLAYER -> DM: {text!r}")
        player.send_dm(dm_node, text)

    def wait_until(label: str, ok, resend, timeout: float = 1800) -> bool:
        t0 = last = time.time()
        while time.time() - t0 < timeout:
            pump()
            if ok(world):
                log(f"[ok] {label}")
                return True
            if time.time() - last > RESEND_AFTER:
                log(f"[resend] {label}")
                resend()
                last = time.time()
            time.sleep(1)
        log(f"[TIMEOUT] {label}")
        return False

    def has_char():
        return world.characters.get(pnode)

    plan = [
        ("crear Grognak", lambda w: pnode in w.pending),
        ("2",             lambda w: pnode in w.pending and w.pending[pnode].stage == "step"),
        ("1",             lambda w: pnode in w.pending and len(w.pending[pnode].effects) >= 1),
        ("1",             lambda w: pnode in w.pending and w.pending[pnode].stage == "describe"),
        ("-",             lambda w: pnode in w.characters),
        ("ayuda ir",      lambda w: has_char() is not None),          # discoverability
        ("ir tienda",     lambda w: has_char() and w.characters[pnode].location == "tienda"),
        ("comprar espada_corta",
         lambda w: has_char() and "espada_corta" in w.characters[pnode].inventory),
        ("ir plaza",      lambda w: has_char() and w.characters[pnode].location == "plaza"),
    ]

    try:
        for text, ok in plan:
            send_dm(text)
            if not wait_until(f"after {text!r}", ok, lambda t=text: send_dm(t)):
                log("aborting: a step never confirmed")
                return 1
        char = world.characters[pnode]
        log(f"*** OUTCOME: {char.name} at {char.location} with {char.inventory} "
            f"and {char.gold}g ***")
        return 0
    except Exception:
        log("EXCEPTION:\n" + traceback.format_exc())
        return 1
    finally:
        log("=== playtest finished; closing radios ===")
        try:
            dm.close(); player.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
