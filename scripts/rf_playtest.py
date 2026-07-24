#!/usr/bin/env python3
"""Drive the demo campaign over real RF, paced gently for shared airtime.

The same engine as the simulator, over two serial radios (a DM node and a
scripted player): create a character, buy, talk to Borin, take the errand,
walk the prologue, fight through both chapters of the adventure, free Tolo,
come home a hero, and slip into the tavern unseen (`colarse`) — the full
diegetic loop, stealth included, over the air. Every
transmission is throttled (`send_gap`); each step is confirmed against the
DM's world state and only resent after a patient interval (shorter for combat,
where re-sending *is* taking your turn). The DM side reuses the production
host's `channel_map` / `transition_aware_send`, so this exercises the real
channel handling, including the chapter remap mid-adventure. Logs to
rf_playtest.log.

    python scripts/rf_playtest.py

Bench tuning: the fight is tuned in-memory (logged) so a single scripted
player can win it — the content's real numbers assume a party. The rig
validates the machinery over RF, not the balance.
"""

from __future__ import annotations

import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import combat, dispatch, raids                                     # noqa: E402
from engine.loader import (                                                    # noqa: E402
    load_adventures, load_bestiary, load_campaign, load_factions, load_npcs,
    load_origins, load_quests,
)
from engine.mesh_host import channel_map, refresh_labels, transition_aware_send  # noqa: E402
from engine.state import WorldState                                            # noqa: E402
from transport.channels import (                                               # noqa: E402
    ADVENTURE_CHANNELS, DM_CHANNEL, SEND_GAP, WORLD_CHANNELS, allocate,
)
from transport.meshtastic_transport import MeshtasticTransport                 # noqa: E402

DM_PORT = os.environ.get("MESH_DM_PORT", "/dev/ttyUSB0")
PLAYER_PORT = os.environ.get("MESH_PLAYER_PORT", "/dev/ttyACM0")
TURN_LIMIT = 900                 # 15 min turns so RF latency never expires them
RESEND_AFTER = 240               # patient: resend a stalled command only after this long
COMBAT_RESEND = 45               # ...but re-attacking IS the combat loop: keep it moving
ADVENTURE = "la_bodega_del_cuervo"
LOG = ROOT / "rf_playtest.log"
CONTENT = ROOT / "content"


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
    print(line, flush=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def main() -> int:
    log("=== RF playtest (demo campaign, full loop) starting ===")
    campaign = load_campaign(CONTENT / "campaign.toml")
    origins = load_origins(CONTENT / "origins")
    bestiary = load_bestiary(CONTENT / "bestiary")
    adventures = load_adventures(CONTENT / "adventures", bestiary)
    npcs = load_npcs(CONTENT / "npcs")
    quests = load_quests(CONTENT / "quests")
    factions = load_factions(CONTENT / "factions")
    world = WorldState.new(campaign, origins, adventures=adventures, bestiary=bestiary,
                           npcs=npcs, quests=quests, factions=factions, world_seed=0)
    raids.rearm(world, time.monotonic())
    world.campaign.turn_limit = TURN_LIMIT

    # Bench tuning (logged, in-memory only): a lone scripted player must be
    # able to win a fight the content balances for a party.
    for mid, hp, acc in (("bandido", 6, 40), ("cuervo", 8, 40)):
        world.bestiary[mid].hp, world.bestiary[mid].hit_chance = hp, acc
        log(f"bench tuning: {mid} -> hp {hp}, hit {acc}%")

    channels = channel_map(world)
    refresh_labels(world, channels)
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
        timed = (combat.tick(world, now) + raids.tick(world, now)
                 + dispatch.aftermath(world))
        channels = transition_aware_send(
            dm, timed, world, channels,
            on_send=lambda r: log(f"  DM->RF* {r.kind}->{r.target} {r.text!r}"))
        refresh_labels(world, channels)
        # The scripted player's radio mirrors the live map (a human would be
        # told the channel by the DM's labels and switch in the app).
        player.set_channels(dict(channels))
        for m in player.receive():
            log(f"  PL<-RF  {m.kind} ch={m.channel} {m.text!r}")

    def send_dm(text: str) -> None:
        log(f"PLAYER -> DM: {text!r}")
        player.send_dm(dm_node, text)

    def send_ch(location: str, text: str) -> None:
        log(f"PLAYER -> #{location}: {text!r}")
        player.broadcast(location, text)

    def wait_until(label: str, ok, resend, timeout: float = 1800,
                   resend_after: float = RESEND_AFTER) -> bool:
        """Pump until `ok(world)` holds, patiently re-sending the step.

        Confirmation is read from the DM's OWN world state, not from radio
        ACKs — the same "action as acknowledgement" principle the game uses
        (§5): if the state changed, the message arrived."""
        t0 = last = time.time()
        while time.time() - t0 < timeout:
            pump()
            if ok(world):
                log(f"[ok] {label}")
                return True
            if time.time() - last > resend_after:
                log(f"[resend] {label}")
                resend()
                last = time.time()
            time.sleep(1)
        log(f"[TIMEOUT] {label}")
        return False

    def char():
        return world.characters.get(pnode)

    def monster_dead(mid: str):
        inst = world.running.get(ADVENTURE)
        return inst is None or mid not in inst.monsters or not inst.monsters[mid].alive

    def quest(qid: str):
        c = char()
        return c.quests.get(qid) if c else None

    # (text, ok) DM steps; ("#room", text, ok) channel steps run with the
    # combat resend cadence — re-sending an attack IS taking your next turn.
    plan = [
        ("crear Grognak", lambda w: pnode in w.pending),
        ("2",             lambda w: pnode in w.pending and w.pending[pnode].stage == "step"),
        ("1",             lambda w: pnode in w.pending and len(w.pending[pnode].effects) >= 1),
        ("1",             lambda w: pnode in w.pending and w.pending[pnode].stage == "describe"),
        ("-",             lambda w: pnode in w.characters),
        ("ir tienda",     lambda w: char() and char().location == "tienda"),
        ("comprar espada_corta",
         lambda w: char() and "espada_corta" in char().inventory),
        ("hablar borin",  lambda w: pnode in w.pending),
        ("1",             lambda w: pnode in w.pending and w.pending[pnode].step == "encargo"),
        ("1",             lambda w: quest("el_hierro_de_borin") is not None),
        ("1",             lambda w: pnode in w.pending and w.pending[pnode].kind == "prologue"),
        ("2",             lambda w: char() and char().location == "bodega"
                                    and "pocion" in char().inventory),   # the sneaky door
        ("ir patio",      lambda w: char() and char().location == "patio"),
        ("#patio", "!atacar bandido", lambda w: monster_dead("bandido")),
        # chapter remap fires here: both rooms recycle onto the guarida
        ("hablar prisionero", lambda w: pnode in w.pending),
        ("1",             lambda w: char() and "liberaste_a_tolo" in char().flags),
        ("#guarida", "!atacar cuervo", lambda w: monster_dead("cuervo")),
    ]

    def run_plan(steps) -> bool:
        """(text, ok) DM steps; ("#room", text, ok) channel steps with the
        combat resend cadence. Resends are safe: every step's ok-condition
        is state the command converges to, so repeating it is idempotent."""
        for step in steps:
            if step[0].startswith("#"):
                room, text, ok = step[0][1:], step[1], step[2]
                send_ch(room, text)
                good = wait_until(f"after {text!r} in {room}", ok,
                                  lambda r=room, t=text: send_ch(r, t),
                                  resend_after=COMBAT_RESEND)
            else:
                text, ok = step
                send_dm(text)
                good = wait_until(f"after {text!r}", ok, lambda t=text: send_dm(t))
            if not good:
                log("aborting: a step never confirmed")
                return False
        return True

    # The stealth beat (hito 15/16), after the homecoming: sneak into the
    # tavern — the DM's state must show the move with NO arrival broadcast —
    # then walk out openly, which reveals.
    epilogue = [
        ("colarse taberna", lambda w: char() and char().location == "taberna"
                            and char().sneaking),
        ("ir plaza",        lambda w: char() and char().location == "plaza"
                            and not char().sneaking),
    ]

    try:
        if not run_plan(plan):
            return 1

        if not wait_until("homecoming: victory, back in the plaza, quest done",
                          lambda w: char() and char().location == "plaza"
                          and quest("el_hierro_de_borin") and quest("el_hierro_de_borin").done,
                          lambda: None, timeout=300):
            return 1
        if not run_plan(epilogue):
            return 1
        c = char()
        log(f"*** OUTCOME: {c.name} at {c.location}, {c.gold}g, flags={sorted(c.flags)}, "
            f"world={sorted(world.flags)} ***")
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
