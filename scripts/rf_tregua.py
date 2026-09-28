#!/usr/bin/env python3
"""A scripted THREE-player playtest over real RF of the faction content of
the demo expansion (2026-09-25): la tregua del camino.

Ana joins the Milicia (Borin), Bruno the Cuervos (the encapuchado, who hands
him the secret channel by DM), Cai stays unaligned. Both factions hear of the
truce from Fermín; the Cuervo gives his word, the miliciana seals it; both
collect. Then the Cuervos' patrol is forced through the taberna a few times
(the GM cockpit's op): with the truce sealed it must leave the Milicia alone
— and it never touches its own — while the unaligned Cai stays fair game.

    MESH_DM_PORT=/dev/ttyACM0 MESH_PLAYERS=/dev/ttyACM1,/dev/ttyUSB0,/dev/ttyUSB1 \\
        python scripts/rf_tregua.py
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

from engine import gm, interaction                                     # noqa: E402
from engine.mesh_host import HostSession                               # noqa: E402
from engine.state import PendingCreation, PendingDialogue              # noqa: E402
from transport.channels import (                                       # noqa: E402
    ADVENTURE_CHANNELS, DM_CHANNEL, SEND_GAP, WORLD_CHANNELS, allocate,
)
from transport.base import Message                                      # noqa: E402
from transport.meshtastic_transport import MeshtasticTransport         # noqa: E402

DM_PORT = os.environ.get("MESH_DM_PORT", "/dev/ttyACM0")
PLAYER_PORTS = os.environ.get("MESH_PLAYERS",
                              "/dev/ttyACM1,/dev/ttyUSB0,/dev/ttyUSB1").split(",")   # fewer than NAMES: the rest simulated
NAMES = ["Ana", "Bruno", "Cai"]
TURN_LIMIT = 900
RESEND_AFTER = 240
COMBAT_RESEND = 60
DRAIN = 45                       # s to keep listening after the last step
ADVENTURE = "el_molino_quemado"
CAMPAIGN = ROOT / "content" / "campaign.toml"
LOG = ROOT / "rf_tregua.log"


def log(msg: str) -> None:
    line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
    print(line, flush=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


class Aborted(Exception):
    pass


class _SimPlayer:
    """A player without a radio, living inside the host (see main)."""

    def __init__(self, session, node: str) -> None:
        self.session, self.node, self.inbox = session, node, []

    def send_dm(self, dm_node: str, text: str) -> None:
        self.session.transport.inject(Message(self.node, "dm", None, dm_node, text))

    def broadcast(self, frequency: str, text: str) -> None:
        room = self.session.world.characters[self.node].location
        self.session.transport.inject(Message(self.node, "channel", room, None, text))

    def receive(self):
        out, self.inbox = self.inbox, []
        return out

    def close(self) -> None:
        pass


def main() -> int:
    log("=== RF tregua playtest starting ===")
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
    for mid in ("vigia", "tizon"):
        world.adventures[ADVENTURE].monsters[mid].hit_chance = 25
        log(f"bench tuning: {mid} hit -> 25%")
    session.rearm(time.monotonic())
    dm_node = session.transport.node

    rooms = allocate(world.world_locations, WORLD_CHANNELS)
    rooms.update({world.campaign.frequency(i): slot for i, slot in enumerate(ADVENTURE_CHANNELS)})
    players = [MeshtasticTransport(p, rooms, dm_channel=DM_CHANNEL, send_gap=SEND_GAP)
               for p in PLAYER_PORTS if p]
    # Short of radios (bench 2026-09-25: both Heltecs silent), the missing
    # players are SIMULATED inside the host: their commands are injected as if
    # heard on the air, and the DM's DMs to them are captured instead of
    # transmitted (no retries at a node that doesn't exist). Channel traffic
    # still goes on the air, so the real players hear the simulated ones.
    while len(players) < len(NAMES):
        players.append(_SimPlayer(session, f"!51a00{len(players):03d}"))
    nodes = [p.node for p in players]
    name_of = dict(zip(nodes, NAMES))
    sims = {p.node: p for p in players if isinstance(p, _SimPlayer)}
    if sims:
        real_send = session.send

        def send(replies):
            kept = []
            for r in replies:
                if r.kind == "dm" and r.target in sims:
                    sims[r.target].inbox.append(Message(dm_node, "dm", None, r.target, r.text))
                    log(f"  DM->sim {name_of[r.target]} {r.text!r}")
                    continue
                if r.kind == "channel":
                    for sim in sims.values():
                        c = world.characters.get(sim.node)
                        if c is not None and c.location == r.target:
                            sim.inbox.append(Message(dm_node, "channel", r.target, None, r.text))
                kept.append(r)
            real_send(kept)
        session.send = send
        log(f"simulated players: {[name_of[n] for n in sims]}")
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

        def talk(n, who):
            step(n, f"hablar {who}", lambda: isinstance(world.pending.get(n), PendingDialogue))

        def goto(n, room):
            if char(n).location != room:
                step(n, f"ir {room}", lambda: char(n).location == room)

        def leave(n):
            if n in world.pending:
                step(n, "9", lambda: n not in world.pending, f"{name_of[n]} leaves the talk")

        # 2. Two factions: Ana to the Milicia, Bruno to the Cuervos (and the nest's key).
        goto(a, "tienda"); talk(a, "Borin")
        pick(a, "¿Y la Milicia?", lambda: world.pending[a].step == "milicia")
        pick(a, "Unirse a la Milicia", lambda: char(a).faction == "milicia")
        leave(a)
        goto(b, "taberna"); talk(b, "encapuchado")
        pick(b, "Escucharlo", lambda: world.pending[b].step == "oferta")
        pick(b, "Aceptar la marca", lambda: char(b).faction == "cuervos")
        leave(b)
        wait("Bruno got the nest's key by DM", lambda: any("nido" in t for t in inbox[b]), None,
             timeout=120)

        # 3. Fermín tells both sides.
        goto(a, "taberna")
        for n, how in ((a, "Hablaré con Ulla"), (b, "Hablaré con el encapuchado")):
            talk(n, "Fermin")
            pick(n, "La tregua", lambda n=n: world.pending[n].step == "tregua")
            pick(n, how, lambda n=n: "sabe_de_la_tregua" in char(n).flags)
            leave(n)

        # 4. The Cuervo gives his word; the miliciana seals it.
        talk(b, "encapuchado")
        pick(b, "La tregua", lambda: world.pending[b].step == "tregua")
        pick(b, "Dar mi palabra", lambda: "palabra_de_los_cuervos" in world.flags)
        leave(b)
        goto(a, "tienda"); talk(a, "Ulla")
        pick(a, "Lo de la tregua", lambda: world.pending[a].step == "tregua")
        pick(a, "Sellar la tregua", lambda: "tregua_sellada" in world.flags)
        leave(a)

        # 5. Both collect from Fermín.
        goto(a, "taberna")
        for n in (a, b):
            talk(n, "Fermin")
            gold = char(n).gold
            pick(n, "Cobrar la tregua", lambda n=n, g=gold: char(n).gold > g)
            leave(n)

        # 6. The patrol, forced through the taberna with all three there.
        goto(c, "taberna")
        losses = {n: 0 for n in nodes}
        raid = world.campaign.raids[0]
        raid.locations[:] = ["taberna"]            # (bench: make every pass hit the room)
        for k in range(5):
            before = {n: char(n).gold for n in nodes}
            session.gm_apply(gm.force_raid(world, raid.id, time.monotonic()))
            for n in nodes:
                losses[n] += before[n] - char(n).gold
            log(f"patrol pass {k + 1}: gold {[char(n).gold for n in nodes]}")
            t_end = time.time() + 30
            while time.time() < t_end:
                pump(); time.sleep(1)
        log(f"PATROL: gold lost over 5 passes: " + ", ".join(
            f"{name_of[n]} ({char(n).faction or 'sin bando'}) {losses[n]}" for n in nodes))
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
