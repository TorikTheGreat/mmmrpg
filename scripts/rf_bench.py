"""The shared harness of the scripted RF playtests (rf_party, rf_molino, ...).

Each `rf_*.py` scenario is only a docstring, a bench tuning and a PLAN: a
function that drives the players through a `Bench`. Everything else lives
here — booting the production host, opening the player radios, the
confirm-by-world-state loop, the fights, the delivery report — so a fix to
the harness reaches every scenario at once (they had drifted as copies).

The DM side is the production host (`HostSession`), so what is measured is
what players get. Each step is confirmed against the DM's own world state
(action as acknowledgement); a stalled step is resent only after a patient
interval.

Three ways to field the players, one plan:

  - radios: every player on its own radio (MESH_DM_PORT, MESH_PLAYERS);
  - short of radios: the missing players are simulated inside the host;
  - `--sim` (or MESH_SIM=1): no radio at all — the DM runs on the in-memory
    transport and every player is simulated. Nothing is transmitted; the
    whole scenario runs in seconds. This is how a harness or content change
    is checked before a field session.

Also the one home of the bench's port defaults and log helper, which
`calibrate.py` imports too.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mmmrpg.engine import interaction, vocab                                  # noqa: E402
from mmmrpg.engine.message import Message                                     # noqa: E402
from mmmrpg.engine.state import PendingCreation, PendingDialogue              # noqa: E402
from mmmrpg.host.channel_plan import player_rooms                             # noqa: E402
from mmmrpg.host.radio import player_transport                                # noqa: E402
from mmmrpg.host.session import HostSession                                   # noqa: E402
from mmmrpg.transport.sim import SimTransport                                 # noqa: E402

DM_PORT = os.environ.get("MESH_DM_PORT", "/dev/ttyACM0")
# Fewer ports than players is fine: the rest are simulated.
PLAYER_PORTS = [p for p in os.environ.get(
    "MESH_PLAYERS", "/dev/ttyACM1,/dev/ttyUSB0,/dev/ttyUSB1").split(",") if p]
NAMES = ["Ana", "Bruno", "Cai"]
CAMPAIGN = ROOT / "content" / "demo" / "campaign.toml"
TURN_LIMIT = 900                 # long turns: RF latency must never expire one
RESEND_AFTER = 240
COMBAT_RESEND = 60
# s to keep listening after the last step: let the last bursts land before
# counting (and closing the radios) — the first run cut two packets short and
# read them as lost.
DRAIN = 45
# In --sim nothing is lost or slow, so every wall-clock wait shrinks by this
# factor: a stalled step still fails, in seconds instead of half an hour.
SIM_SCALE = 0.01


def make_log(path: Path) -> Callable[[str], None]:
    """A logger that prints and appends to `path`: bench runs are field data."""
    def log(msg: str) -> None:
        line = f"{datetime.now().strftime('%H:%M:%S')}  {msg}"
        print(line, flush=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(line + "\n")
    return log


def command(verb: str) -> str:
    """The keyword a player types for `verb` in the campaign's language
    («hablar» for talk) — for the harness's own moves; the scenarios' lines
    are scripts of one campaign and keep its words."""
    return vocab.COMMAND_HELP[verb][0].split()[0]


def close_all(*closables) -> None:
    """Close everything, never letting one failure keep the rest open."""
    for c in closables:
        if c is not None:
            try:
                c.close()
            except Exception:
                pass


class Aborted(Exception):
    """A step never got confirmed: the scenario stops there."""


class SimPlayer:
    """A player without a radio, living inside the host: its commands are
    injected as if heard on the air; what the DM sends it is handed to its
    inbox by the Bench (see `Bench._capture_sim_replies`/`_route_outbox`)."""

    def __init__(self, session: HostSession, node: str) -> None:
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


class Bench:
    """One playtest bench: the DM session, the players, and the counters of
    what the host sent and what each player received."""

    def __init__(self, log, *, sim: bool, adventure: str | None = None, save: Path) -> None:
        self.log, self.sim, self.adventure, self.names = log, sim, adventure, list(NAMES)
        self.scale = SIM_SCALE if sim else 1.0
        self.sent: Counter = Counter()     # DM packets the host put on the air, per player
        self.got: Counter = Counter()      # ...and the ones each player received
        self.heard: Counter = Counter()    # channel packets each player heard
        self.players: list = []
        self.nodes: list[str] = []
        self.name_of: dict[str, str] = {}
        self.dm_texts: dict[str, list[str]] = {}   # the DM texts each player received
        hooks = dict(on_tx=self._on_tx,
                     on_rx=lambda m: log(f"  DM<-RF  {m.kind} from {m.sender} "
                                         f"ch={m.channel} {m.text!r}"),
                     on_note=lambda t: log(f"  note: {t}"))
        if sim:
            self.session = HostSession.boot(CAMPAIGN, transport=SimTransport(),
                                            save_path=save, **hooks)
            self.dm_node = self.session.transport.dm_node
        else:
            self.session = HostSession.boot(CAMPAIGN, port=DM_PORT, save_path=save, **hooks)
            self.dm_node = self.session.transport.node
        self.world = self.session.world
        self.world.campaign.turn_limit = TURN_LIMIT

    def _on_tx(self, r) -> None:
        self.log(f"  DM->RF  {r.kind}->{r.target} {r.text!r}")
        if r.kind == "dm":
            self.sent[r.target] += 1

    def _t(self, seconds: float) -> float:
        return seconds * self.scale

    # --- setup ----------------------------------------------------------

    def open_players(self) -> None:
        """Open the player radios (none in --sim) and simulate the rest."""
        ports = [] if self.sim else PLAYER_PORTS[:len(self.names)]
        rooms = player_rooms(self.world.campaign, self.world.adventures.values())
        self.players = [player_transport(p, rooms) for p in ports]
        while len(self.players) < len(self.names):
            self.players.append(SimPlayer(self.session, f"!51a00{len(self.players):03d}"))
        self.nodes = [p.node for p in self.players]
        self.name_of = dict(zip(self.nodes, self.names))
        self.dm_texts = {n: [] for n in self.nodes}
        sims = self.nodes[len(ports):]
        if sims:
            if not self.sim:
                self._capture_sim_replies()
            self.log(f"simulated players: {[self.name_of[n] for n in sims]}")
        where = [f"{self.name_of[n]}={n} on {port}"
                 for n, port in zip(self.nodes, ports + ["sim"] * len(sims))]
        self.log(f"DM {self.dm_node} on {'sim' if self.sim else DM_PORT}; players "
                 + ", ".join(where))

    def _hears(self, node: str, room: str) -> bool:
        """Whether `node`'s player is in `room` — a room's channel reaches
        only whoever stands there (a radio holds every channel, but a player
        is only in one room)."""
        c = self.world.characters.get(node)
        return c is not None and c.location == room

    def _capture_sim_replies(self) -> None:
        """Short of radios (bench 2026-09-25: both Heltecs silent), the DM's
        DMs to simulated players are captured instead of transmitted (no
        retries at a node that doesn't exist). Channel traffic still goes on
        the air, so the real players hear the simulated ones. Wraps
        `session.send`, not the transport: a reconnect replaces the transport."""
        sims = {p.node: p for p in self.players if isinstance(p, SimPlayer)}
        real_send = self.session.send

        def send(replies):
            kept = []
            for r in replies:
                if r.kind == "dm" and r.target in sims:
                    sims[r.target].inbox.append(Message(self.dm_node, "dm", None,
                                                        r.target, r.text))
                    self.log(f"  DM->sim {self.name_of[r.target]} {r.text!r}")
                    continue
                if r.kind == "channel":
                    for sim in sims.values():
                        if self._hears(sim.node, r.target):
                            sim.inbox.append(Message(self.dm_node, "channel", r.target,
                                                     None, r.text))
                kept.append(r)
            real_send(kept)
        self.session.send = send

    def _route_outbox(self) -> None:
        """--sim: hand every packet the in-memory DM radio emitted to the
        players who would hear it — the packed packets, as on the air."""
        box = self.session.transport.outbox
        out, box[:] = list(box), []
        by_node = {p.node: p for p in self.players}
        for m in out:
            if m.kind == "dm":
                if m.to in by_node:
                    by_node[m.to].inbox.append(m)
                continue
            for p in self.players:
                if self._hears(p.node, m.channel):
                    p.inbox.append(m)

    # --- the loop -------------------------------------------------------

    def pump(self) -> None:
        self.session.pump_once(time.monotonic())
        if self.sim:
            self._route_outbox()
        for p in self.players:
            for m in p.receive():
                who = self.name_of[p.node]
                if m.kind == "dm":
                    self.got[p.node] += 1
                    self.dm_texts[p.node].append(m.text)
                else:
                    self.heard[p.node] += 1
                self.log(f"  {who}<-RF {m.kind} ch={m.channel} {m.text!r}")

    def idle(self, seconds: float) -> None:
        """Keep the host running for a while (scaled down in --sim)."""
        end = time.time() + self._t(seconds)
        while time.time() < end:
            self.pump()
            time.sleep(self._t(1))

    def char(self, node):
        return self.world.characters.get(node)

    def inst(self):
        """The bench adventure's running instance (None when not running)."""
        return self.world.running.get(self.adventure)

    def radio(self, node):
        return self.players[self.nodes.index(node)]

    def dm(self, node, text) -> None:
        self.log(f"{self.name_of[node]} -> DM: {text!r}")
        self.radio(node).send_dm(self.dm_node, text)

    def ch(self, node, text) -> None:
        loc = self.char(node).location
        freq = self.world.channel_label(loc) or loc
        self.log(f"{self.name_of[node]} -> #{freq}: {text!r}")
        self.radio(node).broadcast(freq, text)

    def wait(self, label, ok, resend, *, timeout=1800, resend_after=RESEND_AFTER) -> None:
        """Pump until `ok()`, resending after a patient interval; Aborted
        if it never comes."""
        t0 = last = time.time()
        while time.time() - t0 < self._t(timeout):
            self.pump()
            if ok():
                self.log(f"[ok] {label}")
                return
            if resend is not None and time.time() - last > self._t(resend_after):
                self.log(f"[resend] {label}")
                resend()
                last = time.time()
            time.sleep(self._t(1))
        self.log(f"[TIMEOUT] {label}")
        raise Aborted(label)

    def step(self, node, text, ok, label=None) -> None:
        self.dm(node, text)
        self.wait(label or f"{self.name_of[node]}: {text!r}", ok,
                  lambda: self.dm(node, text))

    def pick(self, node, prefix, ok, *, public=False) -> None:
        """Answer the open question with the option whose text starts with
        `prefix` — the number a human would read off their list."""
        n = interaction.option_number(self.world, node, prefix)
        if public:
            self.ch(node, f"!{n}")
            self.wait(f"{self.name_of[node]} picks {prefix!r} on the channel", ok,
                      lambda: self.ch(node, f"!{n}"))
        else:
            self.step(node, str(n), ok, f"{self.name_of[node]} picks {prefix!r}")

    # --- recurring moves ------------------------------------------------

    def talk(self, n, who) -> None:
        self.step(n, f"{command('talk')} {who}",
                  lambda: isinstance(self.world.pending.get(n), PendingDialogue))

    def goto(self, n, room) -> None:
        if self.char(n).location != room:
            self.step(n, f"{command('move')} {room}", lambda: self.char(n).location == room)

    def leave(self, n, label=None) -> None:
        if n in self.world.pending:
            self.step(n, str(interaction.LEAVE_CHOICE), lambda: n not in self.world.pending,
                      label or f"{self.name_of[n]} leaves the talk")

    def create_all(self) -> None:
        """Creation for every player: answers until the character exists."""
        world = self.world
        for node, name in zip(self.nodes, self.names):
            self.step(node, f"{command('create')} {name}", lambda n=node: n in world.pending)
            while node not in world.characters:
                p = world.pending[node]
                answer = "-" if p.stage == "describe" else "1"
                key = (p.stage, p.step, len(p.effects))
                self.step(node, answer, lambda n=node, k=key: n in world.characters or (
                    isinstance(world.pending.get(n), PendingCreation)
                    and (world.pending[n].stage, world.pending[n].step,
                         len(world.pending[n].effects)) != k),
                    f"{name} creation answer {answer!r}")

    def fight(self, monster) -> None:
        """Whoever's turn it is attacks; a repeat attack goes as `!!`."""
        world, char, adv = self.world, self.char, self.adventure

        def turn_state():
            fights = [f for f in world.combats.values() if f.adventure == adv]
            return fights, ((fights[0].current, len(fights[0].order)) if fights else None)

        attacked: set[str] = set()
        t0 = time.time()
        while time.time() - t0 < self._t(3600):
            inst = world.running.get(adv)
            if inst is None or monster not in inst.monsters or not inst.monsters[monster].alive:
                self.log(f"[ok] {monster} is down")
                return
            fights, before = turn_state()
            turn = fights[0].order[fights[0].current] if fights else None
            actor = turn if turn in self.nodes else None
            if fights and actor is None:                 # a monster's turn
                self.pump()
                time.sleep(self._t(1))
                continue
            actor = actor or next(n for n in self.nodes if char(n).alive
                                  and char(n).location == inst.monsters[monster].location)
            self.ch(actor, "!!" if actor in attacked else f"!atacar {monster}")
            attacked.add(actor)
            deadline = time.time() + self._t(COMBAT_RESEND)
            while time.time() < deadline:
                self.pump()
                if turn_state()[1] != before:
                    break
                time.sleep(self._t(1))
        raise Aborted(f"fight with {monster}")

    def homecoming(self) -> None:
        """Wait for every living player to be home from the adventure."""
        self.wait("homecoming", lambda: all(self.char(n).adventure == ""
                                            for n in self.nodes if self.char(n).alive),
                  None, timeout=300)

    def log_rooms(self) -> None:
        self.log("rooms: " + ", ".join(
            f"{self.name_of[n]}@{self.char(n).location}"
            f"({self.world.channel_label(self.char(n).location)})" for n in self.nodes))

    # --- the end --------------------------------------------------------

    def summary(self) -> None:
        for n in self.nodes:
            c = self.char(n)
            if c is None:
                continue
            self.log(f"*** {c.name}: {c.hp}/{c.max_hp} PV at {c.location}, {c.gold}o, "
                     f"flags={sorted(c.flags)}")

    def report(self) -> None:
        """Per player: DM packets received out of those the host sent."""
        for n in self.nodes:
            ratio = f"{self.got[n]}/{self.sent[n]}" if self.sent[n] else "0/0"
            self.log(f"delivery {self.name_of[n]}: DM packets received/sent {ratio}; "
                     f"channel packets heard {self.heard[n]}")

    def close(self) -> None:
        close_all(*self.players, self.session.transport)


def sim_requested() -> bool:
    return "--sim" in sys.argv[1:] or os.environ.get("MESH_SIM", "") not in ("", "0")


def run(name: str, plan: Callable[[Bench], None], *, adventure: str | None = None,
        tune: Callable[[Bench], None] | None = None, sim: bool | None = None,
        log_path: Path | None = None) -> int:
    """Boot, tune, open the players, create the characters, run `plan`,
    drain and report. 0 when the plan went through, 1 when it stopped."""
    sim = sim_requested() if sim is None else sim
    # A sim run keeps out of the field log: that one is RF data.
    log = make_log(log_path or ROOT / f"rf_{name}{'.sim' if sim else ''}.log")
    log(f"=== RF {name} playtest starting{' (simulated, no radio)' if sim else ''} ===")
    save = Path(tempfile.mkdtemp(prefix=f"rf_{name}_")) / "world.json"
    bench = Bench(log, sim=sim, adventure=adventure, save=save)
    try:
        if tune:
            tune(bench)
        bench.session.rearm(time.monotonic())
        bench.open_players()
        bench.create_all()
        plan(bench)
        bench.idle(DRAIN)
        bench.summary()
        return 0
    except Aborted as e:
        log(f"ABORTED at: {e}")
        return 1
    except Exception:
        log("EXCEPTION:\n" + traceback.format_exc())
        return 1
    finally:
        bench.report()
        log(f"=== {name} playtest finished; closing {'the sim' if sim else 'radios'} ===")
        bench.close()
