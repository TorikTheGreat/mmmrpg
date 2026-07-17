#!/usr/bin/env python3
"""Full micro-adventure over real RF, paced gently for shared airtime.

The same engine as the simulator, driven over two serial radios (a DM node and
a scripted player). Every transmission is throttled (`send_gap`) so we are
polite to the shared LoRa band; commands are confirmed against the DM's world
state and only resent after a long, patient interval. The DM side reuses the
production host's `chapter_channels` / `transition_aware_send`, so this test
exercises the real transition handling. Logs, timestamped, to rf_playtest.log.

    python scripts/rf_playtest.py

For a long unattended run, raise MAX_HOURS (this replaces the old
overnight_rf_test.py, which was a near-duplicate of this file).
"""

from __future__ import annotations

import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import combat, dispatch, story                       # noqa: E402
from engine.loader import load_campaign, load_origins            # noqa: E402
from engine.mesh_host import chapter_channels, transition_aware_send  # noqa: E402
from engine.state import WorldState                              # noqa: E402
from transport.channels import DM_CHANNEL, GAME, SEND_GAP        # noqa: E402
from transport.meshtastic_transport import MeshtasticTransport   # noqa: E402

DM_PORT = "/dev/ttyUSB0"
PLAYER_PORT = "/dev/ttyUSB1"
CRYPT_CHANNEL = "mmm-a"          # bench: cripta recycles onto mmm-a (idx 2)
TURN_LIMIT = 900                 # 15 min turns so RF latency never expires them
RESEND_AFTER = 240               # patient: resend a stalled command only after this long
MAX_HOURS = 1                    # combat resolves in seconds; a generous ceiling
LOG = ROOT / "rf_playtest.log"


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
    print(line, flush=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def main() -> int:
    log("=== RF playtest (gentle) starting ===")
    campaign = load_campaign(ROOT / "content" / "poc_adventure.toml")
    origins = load_origins(ROOT / "content" / "origins")
    world = WorldState.new(campaign, origins, world_seed=0)
    world.campaign.turn_limit = TURN_LIMIT

    dm = MeshtasticTransport(DM_PORT, chapter_channels(world), dm_channel=DM_CHANNEL, send_gap=SEND_GAP)
    player = MeshtasticTransport(PLAYER_PORT, GAME, dm_channel=DM_CHANNEL, send_gap=SEND_GAP)
    dm_node, pnode = dm.node, player.node
    chapter = world.current_chapter
    log(f"DM {dm_node} on {DM_PORT} | player {pnode} on {PLAYER_PORT} | "
        f"send_gap {SEND_GAP}s | turn_limit {TURN_LIMIT}s")

    def pump() -> None:
        nonlocal chapter
        now = time.monotonic()
        for msg in dm.receive():
            log(f"  DM<-RF  {msg.kind} from {msg.sender} ch={msg.channel} {msg.text!r}")
            replies = dispatch.handle_message(world, msg, now)
            chapter = transition_aware_send(
                dm, replies, world, chapter,
                on_send=lambda r: log(f"  DM->RF  {r.kind}->{r.target} {r.text!r}"))
        timed = combat.tick(world, now) + story.advance_story(world)
        chapter = transition_aware_send(
            dm, timed, world, chapter,
            on_send=lambda r: log(f"  DM->RF* {r.kind}->{r.target} {r.text!r}"))
        for m in player.receive():
            log(f"  PL<-RF  {m.kind} ch={m.channel} {m.text!r}")

    def send_dm(text: str) -> None:
        log(f"PLAYER -> DM: {text!r}")
        player.send_dm(dm_node, text)

    def send_channel(text: str) -> None:
        log(f"PLAYER -> [{CRYPT_CHANNEL}]: {text!r}")
        player.broadcast(CRYPT_CHANNEL, text)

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
        ("ir tienda",     lambda w: has_char() and w.characters[pnode].location == "tienda"),
        ("comprar espada_corta",
         lambda w: has_char() and "espada_corta" in w.characters[pnode].inventory),
        ("ir entrada",    lambda w: w.current_chapter == "dungeon"),
    ]

    try:
        for text, ok in plan:
            send_dm(text)
            if not wait_until(f"after {text!r}", ok, lambda t=text: send_dm(t)):
                log("aborting: a step never confirmed")
                return 1

        log("[combat phase] reached the dungeon; attacking on our turn")
        end = time.time() + MAX_HOURS * 3600
        while world.current_chapter == "dungeon" and time.time() < end:
            char = world.characters.get(pnode)
            goblin = world.monsters["goblin"]
            if char is None or char.hp <= 0:
                log("player is down"); break
            if not goblin.alive:
                pump(); continue
            fight = world.combats.get("cripta")
            my_turn = fight is None or fight.order[fight.current] == pnode
            if my_turn:
                hp_before = goblin.hp
                send_channel("!atacar goblin")
                wait_until("goblin takes damage / turn advances",
                           lambda w, h=hp_before: w.monsters["goblin"].hp != h
                           or (w.combats.get("cripta") and w.combats["cripta"].order[
                               w.combats["cripta"].current] != pnode)
                           or not w.monsters["goblin"].alive,
                           lambda: send_channel("!atacar goblin"), timeout=600)
            else:
                pump(); time.sleep(2)

        log(f"*** OUTCOME: chapter={world.current_chapter} "
            f"goblin_alive={world.monsters['goblin'].alive} ***")
        return 0 if world.current_chapter == "victoria" else 1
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
