#!/usr/bin/env python3
"""A scripted TWO-player playtest over real RF of the demo expansion
(the night of 2026-09-25): one DM radio, two player radios.

Where rf_party.py walks the original demo, this walks what was written to
test MULTIPLAYER, all of it with existing mechanics:
  - the bread (el_pan_del_invierno): one part per player — it takes two;
  - Aurelia's hook: one gathers the group, both enter the mill by
    different doors (two frequencies at once);
  - the mill's coordination puzzle: each player works a machine in their own
    room; the chapter moves only when both halves are done;
  - Jacinta's PUBLIC decision: each decides, one walks off (move_to);
  - the vigía's parley (a bribe), the boss as a pair, the homecoming and
    Aurelia's reward.

    MESH_DM_PORT=/dev/ttyACM0 MESH_PLAYERS=/dev/ttyACM1,/dev/ttyUSB0 \\
        python scripts/rf_molino.py

Bench tuning (logged, in-memory only): the creatures' accuracy is lowered so
the run tests the machinery, not the balance.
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
LOG = ROOT / "rf_molino.log"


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
    log("=== RF molino playtest starting ===")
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
        inst = lambda: world.running.get(ADVENTURE)

        # 2. The bread: each gives one part; it completes for both.
        for n in nodes:                  # Cai signs up too, but gives no part
            step(n, "hablar Aurelia", lambda n=n: isinstance(world.pending.get(n), PendingDialogue))
            pick(n, "¿Y el pan?", lambda n=n: world.pending[n].step == "pan")
            pick(n, "Me apunto", lambda n=n: world.pending[n].step == "tareas")
        pick(a, "Poner la colecta", lambda: "colecta_reunida" in world.flags)
        for n in nodes:
            if n in world.pending:
                step(n, "9", lambda n=n: n not in world.pending, f"{name_of[n]} leaves Aurelia")
        step(b, "ir taberna", lambda: char(b).location == "taberna")
        step(b, "hablar Fermin", lambda: isinstance(world.pending.get(b), PendingDialogue))
        pick(b, "Pagar el carro", lambda: all(
            char(n).quests.get("el_pan_del_invierno") and char(n).quests["el_pan_del_invierno"].done
            for n in nodes))
        log(f"bread done for all three (Cai gave nothing): {[char(n).gold for n in nodes]}")
        step(b, "ir plaza", lambda: char(b).location == "plaza")

        # 3. Aurelia's hook: Ana gathers, Bruno goes first; both enter, by two doors.
        step(a, "hablar Aurelia", lambda: isinstance(world.pending.get(a), PendingDialogue))
        pick(a, "¿Y el molino?", lambda: world.pending[a].step == "molino")
        pick(a, "Reunir un grupo", lambda: "oyo_el_molino" in char(a).flags)
        if isinstance(world.pending.get(a), PendingDialogue):
            step(a, "9", lambda: a not in world.pending, "Ana leaves Aurelia")
        step(b, "hablar Aurelia", lambda: isinstance(world.pending.get(b), PendingDialogue))
        pick(b, "¿Y el molino?", lambda: world.pending[b].step == "molino")
        pick(b, "Ir ya al molino", lambda: world.pending[b].kind == "prologue")
        pick(b, "Entrar por la puerta", lambda: char(b).adventure == ADVENTURE)
        step(a, "hablar Aurelia", lambda: isinstance(world.pending.get(a), PendingDialogue))
        pick(a, "Ir al molino", lambda: world.pending.get(a) is not None
             and world.pending[a].kind == "prologue")
        pick(a, "Bajar por la acequia", lambda: char(a).adventure == ADVENTURE)
        step(c, "hablar Aurelia", lambda: isinstance(world.pending.get(c), PendingDialogue))
        pick(c, "¿Y el molino?", lambda: world.pending[c].step == "molino")
        pick(c, "Ir ya al molino", lambda: world.pending[c].kind == "prologue")
        pick(c, "Bajar por la acequia", lambda: char(c).adventure == ADVENTURE)
        log("rooms: " + ", ".join(f"{name_of[n]}@{char(n).location}"
                                  f"({world.channel_label(char(n).location)})" for n in nodes))

        # 4. The coordination puzzle: each works a machine in their own room.
        for n, room in ((a, "acequia"), (b, "molienda")):
            if char(n).location != room:
                step(n, f"ir {room}", lambda n=n, room=room: char(n).location == room)
        step(a, "hablar Ruperta", lambda: isinstance(world.pending.get(a), PendingDialogue))
        pick(a, "Girar la manivela", lambda: "compuerta_abierta" in inst().flags)
        log(f"half done, chapter still {inst().current_chapter}")
        step(b, "hablar Nando", lambda: isinstance(world.pending.get(b), PendingDialogue))
        pick(b, "Tirar de la palanca", lambda: inst().current_chapter == "el_sotano")

        # 5. Jacinta's public decision: each decides; Bruno walks off to the vigía.
        for n in nodes:
            if char(n).location != "granero":
                step(n, "ir granero", lambda n=n: char(n).location == "granero")
        ch(a, "!hablar Jacinta")
        wait("the scene with Jacinta is open", lambda: isinstance(world.pending.get(a), PendingDialogue)
             and world.pending[a].mode == "scene", lambda: ch(a, "!hablar Jacinta"))
        pick(a, "¿Qué hay en ese cofre?", lambda: all(
            isinstance(world.pending.get(n), PendingDialogue) and world.pending[n].mode == "decision"
            for n in nodes), public=True)
        pick(a, "Dejarla para Ruperta", lambda: "rep.honrado_del_molino" in char(a).flags)
        pick(c, "Guardarte tu parte", lambda: "rep.bolsillo_tiznado" in char(c).flags, public=True)
        pick(b, "No hay tiempo", lambda: char(b).location == "escalera", public=True)

        # 6. The vigía's parley: a bribe opens the oven.
        step(b, "hablar vigia", lambda: isinstance(world.pending.get(b), PendingDialogue)
             and world.pending[b].kind == "parley")
        pick(b, "Ofrecerle 8 monedas", lambda: inst() is not None
             and inst().current_chapter == "el_horno")

        # 7. The boss, as a pair.
        fight("tizon")
        wait("homecoming", lambda: all(char(n).adventure == "" for n in nodes if char(n).alive),
             None, timeout=300)
        if "molino_liberado" in world.flags and char(a).alive:
            step(a, "hablar Aurelia", lambda: isinstance(world.pending.get(a), PendingDialogue))
            gold = char(a).gold
            pick(a, "Vuelvo del molino", lambda: char(a).gold > gold)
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
