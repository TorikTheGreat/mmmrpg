#!/usr/bin/env python3
"""A scripted PARTY playtest over real RF: one DM radio, three player radios.

Where `rf_playtest.py` walks one player through the demo, this drives a group
through the paths the 2026-09-24 playtest reshaped, over the air:

  - creation for three players, `estado`, `repetir` (a whole burst resent);
  - buying, `equipar` (the sword adds to ATQ), a potion for later;
  - Borin's errand and the adventure's two doors (two by the gate, one
    through the loose grate — a split party on `aventura1`/`aventura2`);
  - a turn-based fight on a shared frequency, `!!` re-running the last attack;
  - the chapter news on every frequency;
  - the PUBLIC scene with Tolo: one player opens it on the channel, EACH
    player decides (on the channel or by DM) and carries their own choice;
  - the boss fight, the homecoming.

The DM side is the production host (`HostSession`: delivery packing with
`[n/N]`, option blocks last, channel remaps, radio reconnection), so what is
measured is what players will get. Each step is confirmed against the DM's own
world state (action as acknowledgement); a stalled step is resent only after
a patient interval. At the end it reports, per player, how many DM packets
the host sent and how many arrived — the delivery ratio at bench range.

    MESH_DM_PORT=/dev/ttyACM0 MESH_PLAYERS=/dev/ttyACM1,/dev/ttyACM2,/dev/ttyUSB0 \\
        python scripts/rf_party.py

Bench tuning (logged, in-memory only): monsters' accuracy is lowered so the
run tests the machinery, not the balance; turns are long so RF latency never
expires them. The world starts fresh in a scratch save.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import interaction                                         # noqa: E402
from engine.mesh_host import HostSession                               # noqa: E402
from engine.state import PendingCreation, PendingDialogue              # noqa: E402
from transport.channels import (                                       # noqa: E402
    ADVENTURE_CHANNELS, DM_CHANNEL, SEND_GAP, WORLD_CHANNELS, allocate,
)
from transport.meshtastic_transport import MeshtasticTransport         # noqa: E402

DM_PORT = os.environ.get("MESH_DM_PORT", "/dev/ttyACM0")
PLAYER_PORTS = os.environ.get("MESH_PLAYERS",
                              "/dev/ttyACM1,/dev/ttyACM2,/dev/ttyUSB0").split(",")
NAMES = ["Ana", "Bruno", "Cai"]
TURN_LIMIT = 900
RESEND_AFTER = 240
COMBAT_RESEND = 60
DRAIN = 45                       # s to keep listening after the last step
ADVENTURE = "la_bodega_del_cuervo"
CAMPAIGN = ROOT / "content" / "campaign.toml"
LOG = ROOT / "rf_party.log"


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
    print(line, flush=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


class Aborted(Exception):
    pass


def main() -> int:
    log("=== RF party playtest starting ===")
    save = Path(tempfile.mkdtemp(prefix="rf_party_")) / "world.json"
    sent: Counter = Counter()          # DM packets the host put on the air, per player
    got: Counter = Counter()           # ...and the ones each player radio received
    heard: Counter = Counter()         # channel packets each player radio heard

    def on_tx(r):
        log(f"  DM->RF  {r.kind}->{r.target} {r.text!r}")
        if r.kind == "dm":
            sent[r.target] += 1

    session = HostSession.boot(CAMPAIGN, port=DM_PORT, save_path=save, on_tx=on_tx,
                               on_rx=lambda m: log(f"  DM<-RF  {m.kind} from {m.sender} "
                                                   f"ch={m.channel} {m.text!r}"),
                               on_note=lambda t: log(f"  note: {t}"))
    world = session.world
    world.campaign.turn_limit = TURN_LIMIT
    for mid in ("bandido", "cuervo"):
        world.bestiary[mid].hit_chance = 25
        log(f"bench tuning: {mid} hit -> 25%")
    session.rearm(time.monotonic())
    dm_node = session.transport.node

    rooms = allocate(world.world_locations, WORLD_CHANNELS)
    rooms.update({world.campaign.frequency(i): slot for i, slot in enumerate(ADVENTURE_CHANNELS)})
    players = [MeshtasticTransport(p, rooms, dm_channel=DM_CHANNEL, send_gap=SEND_GAP)
               for p in PLAYER_PORTS]
    nodes = [p.node for p in players]
    name_of = dict(zip(nodes, NAMES))
    log(f"DM {dm_node} on {DM_PORT}; players "
        + ", ".join(f"{NAMES[i]}={nodes[i]} on {PLAYER_PORTS[i]}" for i in range(len(players))))

    inbox: dict[str, list[str]] = {n: [] for n in nodes}

    def pump() -> None:
        session.pump_once(time.monotonic())
        for p in players:
            for m in p.receive():
                who = name_of[p.node]
                if m.kind == "dm":
                    got[p.node] += 1
                    inbox[p.node].append(m.text)
                else:
                    heard[p.node] += 1
                log(f"  {who}<-RF {m.kind} ch={m.channel} {m.text!r}")

    def radio(node):
        return players[nodes.index(node)]

    def dm(node, text):
        log(f"{name_of[node]} -> DM: {text!r}")
        radio(node).send_dm(dm_node, text)

    def ch(node, text):
        freq = world.channel_label(char(node).location) or char(node).location
        log(f"{name_of[node]} -> #{freq}: {text!r}")
        radio(node).broadcast(freq, text)

    def char(node):
        return world.characters.get(node)

    def wait(label, ok, resend, *, timeout=1800, resend_after=RESEND_AFTER):
        t0 = last = time.time()
        while time.time() - t0 < timeout:
            pump()
            if ok():
                log(f"[ok] {label}")
                return
            if resend is not None and time.time() - last > resend_after:
                log(f"[resend] {label}")
                resend()
                last = time.time()
            time.sleep(1)
        log(f"[TIMEOUT] {label}")
        raise Aborted(label)

    def step(node, text, ok, label=None):
        dm(node, text)
        wait(label or f"{name_of[node]}: {text!r}", ok, lambda: dm(node, text))

    def pick(node, prefix, ok, *, public=False):
        """Answer the open question with the option whose text starts with
        `prefix` — the number a human would read off their list."""
        p = world.pending[node]
        graph = interaction._graph_of(world, p)
        opts = graph.steps[p.step].options
        n = next(n for n, i in enumerate(p.shown, 1) if opts[i].text.startswith(prefix))
        if public:
            ch(node, f"!{n}")
            wait(f"{name_of[node]} picks {prefix!r} on the channel", ok,
                 lambda: ch(node, f"!{n}"))
        else:
            step(node, str(n), ok, f"{name_of[node]} picks {prefix!r}")

    def fight(monster):
        """Whoever's turn it is attacks; a repeat attack goes as `!!`."""
        attacked: set[str] = set()
        t0 = time.time()
        while time.time() - t0 < 3600:
            inst = world.running.get(ADVENTURE)
            if inst is None or monster not in inst.monsters or not inst.monsters[monster].alive:
                log(f"[ok] {monster} is down")
                return
            fights = [f for f in world.combats.values() if f.adventure == ADVENTURE]
            turn = fights[0].order[fights[0].current] if fights else None
            actor = turn if turn in nodes else None
            if fights and actor is None:
                pump(); time.sleep(1); continue          # a monster's turn
            actor = actor or next(n for n in nodes if char(n).alive
                                  and char(n).location == inst.monsters[monster].location)
            text = "!!" if actor in attacked else f"!atacar {monster}"
            before = (fights[0].current, len(fights[0].order)) if fights else None
            ch(actor, text)
            attacked.add(actor)
            deadline = time.time() + COMBAT_RESEND
            while time.time() < deadline:
                pump()
                now_f = [f for f in world.combats.values() if f.adventure == ADVENTURE]
                now = (now_f[0].current, len(now_f[0].order)) if now_f else None
                if now != before:
                    break
                time.sleep(1)
        raise Aborted(f"fight with {monster}")

    try:
        # 1. Creation, all three (answers until the character exists).
        for node, name in zip(nodes, NAMES):
            step(node, f"crear {name}", lambda n=node: n in world.pending)
            while node not in world.characters:
                p = world.pending[node]
                answer = "-" if p.stage == "describe" else "1"
                key = (p.stage, p.step, len(p.effects))
                step(node, answer, lambda n=node, k=key: n in world.characters or (
                    isinstance(world.pending.get(n), PendingCreation)
                    and (world.pending[n].stage, world.pending[n].step,
                         len(world.pending[n].effects)) != k),
                    f"{name} creation answer {answer!r}")
        a, b, c = nodes

        # 2. Reading one's sheet, and `repetir` resending a whole burst.
        before = got[a]
        step(a, "estado", lambda: got[a] > before, "Ana reads estado")
        burst = len(world.last_burst.get(a, []))
        before = got[a]
        step(a, "repetir", lambda: got[a] >= before + burst, f"Ana gets {burst} packet(s) again")

        # 3. Shopping and equipment.
        for n in nodes:
            step(n, "ir tienda", lambda n=n: char(n).location == "tienda")
        step(a, "comprar espada", lambda: "espada_corta" in char(a).inventory)
        step(a, "equipar espada", lambda: char(a).equipped.get("arma") == "espada_corta")
        log(f"Ana ATQ {char(a).attack} -> effective {world.attack_of(char(a))}")
        step(b, "comprar pocion", lambda: "pocion" in char(b).inventory)

        # 4. Borin's errand; two go by the gate, one by the grate.
        for n, door in ((a, "Entrar por el portón"), (b, "Entrar por el portón"),
                        (c, "Forzar la reja")):
            step(n, "hablar borin", lambda n=n: isinstance(world.pending.get(n), PendingDialogue))
            pick(n, "Preguntar por el robo", lambda n=n: world.pending[n].step == "encargo")
            pick(n, "Aceptar el encargo", lambda n=n: world.pending[n].step == "salida")
            pick(n, "Salir ahora", lambda n=n: world.pending.get(n) is not None
                 and world.pending[n].kind == "prologue")
            pick(n, door, lambda n=n: char(n).adventure == ADVENTURE)
        log("rooms: " + ", ".join(f"{name_of[n]}@{char(n).location}"
                                  f"({world.channel_label(char(n).location)})" for n in nodes))
        step(c, "ir patio", lambda: char(c).location == "patio")

        # 5. The bandit, on a shared frequency.
        fight("bandido")
        wait("chapter: la_guarida",
             lambda: world.running[ADVENTURE].current_chapter == "la_guarida", None, timeout=120)

        # 6. The public scene: Ana opens it; each decides for themselves.
        ch(a, "!hablar tolo")
        wait("the decision is open for everyone",
             lambda: all(isinstance(world.pending.get(n), PendingDialogue)
                         and world.pending[n].mode == "decision" for n in nodes),
             lambda: ch(a, "!hablar tolo"))
        pick(a, "Cortarle", lambda: "liberaste_a_tolo" in char(a).flags, public=True)
        pick(b, "Cortarle", lambda: "liberaste_a_tolo" in char(b).flags, public=True)
        pick(c, "Dejarlo atado", lambda: "rep.abandono_al_aprendiz" in char(c).flags)

        # 7. The boss.
        fight("cuervo")
        wait("homecoming", lambda: all(char(n).adventure == "" for n in nodes if char(n).alive),
             None, timeout=300)
        # Let the last bursts land before counting (and closing the radios):
        # the first run cut two packets short and read them as lost.
        drain = time.time() + DRAIN
        while time.time() < drain:
            pump()
            time.sleep(1)

        for n in nodes:
            ch_ = char(n)
            log(f"*** {ch_.name}: {ch_.hp}/{ch_.max_hp} PV at {ch_.location}, {ch_.gold}o, "
                f"flags={sorted(ch_.flags)}")
        return 0
    except Aborted as e:
        log(f"ABORTED at: {e}")
        return 1
    except Exception:
        log("EXCEPTION:\n" + traceback.format_exc())
        return 1
    finally:
        for n in nodes:
            ratio = f"{got[n]}/{sent[n]}" if sent[n] else "0/0"
            log(f"delivery {name_of[n]}: DM packets received/sent {ratio}; "
                f"channel packets heard {heard[n]}")
        log("=== party playtest finished; closing radios ===")
        for t in [*players, session.transport]:
            try:
                t.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
