"""The GM cockpit — the game master's console (Textual TUI).

One screen over a live `HostSession`: world dashboard on the left, the
radio's activity in the middle, the GM's levers on the right. Works over a
real radio (`<campaign> <port>`) or fully simulated (`<campaign> --sim`),
where an inject box lets you speak as any player — solo prototyping with
zero hardware.

    python -m ui.gm_cockpit content/campaign.toml /dev/ttyUSB0
    python -m ui.gm_cockpit content/campaign.toml --sim

Threading contract (the one rule that keeps this correct): the WORLD IS
TOUCHED ONLY BY THE PUMP WORKER. The UI thread never calls the engine — it
enqueues closures (GM ops, injected messages) that the worker drains at the
top of each pump, and the worker posts log lines back with
`call_from_thread`. One owner, no locks.
"""

from __future__ import annotations

import queue
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from textual.app import App, ComposeResult                          # noqa: E402
from textual.containers import Horizontal, Vertical                 # noqa: E402
from textual.screen import ModalScreen                              # noqa: E402
from textual.worker import get_current_worker                       # noqa: E402
from textual.widgets import (                                       # noqa: E402
    Footer, Header, Input, Label, OptionList, RichLog, Static,
)
from textual.widgets.option_list import Option                      # noqa: E402

from engine import gm, vocab                                        # noqa: E402
from engine.errors import ContentError, SaveError                   # noqa: E402
from engine.state import WorldState                                 # noqa: E402
from host.session import HostSession                                # noqa: E402
from host.settings import SAVES_DIR, TELEMETRY_ON, TELEMETRY_PATH   # noqa: E402
from transport.telemetry import Telemetry                           # noqa: E402
from transport.sim import SimTransport, parse_line                  # noqa: E402

POLL = 1.0


# --- pure rendering (testable without a terminal) -----------------------

def status_panel_lines(world: WorldState) -> str:
    """The dashboard's left panel as Rich markup — a GM-glanceable summary."""
    out = [f"[b]{vocab.UI_PANEL_CHARACTERS}[/b]"]
    if not world.characters:
        out.append(f"  [dim]{vocab.UI_NOBODY_YET}[/dim]")
    for node, c in sorted(world.characters.items()):
        health = f"{c.hp}/{c.max_hp}" if c.alive else "[red]✝[/red]"
        hidden = f" [yellow]{vocab.UI_HIDDEN}[/yellow]" if c.sneaking else ""
        out.append(f"  [b]{c.name}[/b] [dim]({node})[/dim] {c.location} {health} "
                   f"{vocab.UI_GOLD.format(gold=c.gold)}{hidden}")
    if world.pending:
        busy = vocab.UI_IN_TALK.format(nodes=", ".join(sorted(world.pending)))
        out.append(f"  [dim]{busy}[/dim]")

    out.append("")
    out.append(f"[b]{vocab.UI_PANEL_FIGHTS}[/b]")
    if not world.combats:
        out.append(f"  [dim]{vocab.UI_NONE}[/dim]")
    for loc, fight in world.combats.items():
        cid = fight.order[fight.current]
        who = world.characters[cid].name if cid in world.characters else cid
        out.append("  " + vocab.UI_FIGHT_LINE.format(room=loc, who=f"[b]{who}[/b]",
                                                     order=fight.order))

    out.append("")
    out.append(f"[b]{vocab.UI_PANEL_ADVENTURES}[/b]")
    if not world.running:
        out.append(f"  [dim]{vocab.UI_NONE_RUNNING}[/dim]")
    for aid, inst in world.running.items():
        out.append("  " + vocab.UI_ADVENTURE_LINE.format(
            adventure=aid, chapter=inst.current_chapter, roster=sorted(inst.roster)))

    out.append("")
    quests = sum(1 for c in world.characters.values()
                 for p in c.quests.values() if not p.done)
    founded = ", ".join(world.founded) or "—"
    out.append(f"[b]{vocab.UI_PANEL_QUESTS.format(count=quests)}[/b]   "
               f"[b]{vocab.UI_PANEL_SETTLEMENTS.format(founded=founded)}[/b]")
    raids_due = {rid: max(0, int(t - time.monotonic()))
                 for rid, t in world.raid_next.items()}
    if raids_due:
        out.append(f"[b]{vocab.UI_PANEL_RAIDS}[/b] " + "  ".join(
            vocab.UI_RAID_DUE.format(raid=r, secs=secs) for r, secs in raids_due.items()))
    return "\n".join(out)


def gm_actions(world: WorldState) -> list:
    """The levers, declaratively: (title, [(key, label, example), ...], builder).

    The builder returns the engine op as a closure the pump worker will run.
    Examples come from the loaded campaign, so the forms speak its world."""
    room = next(iter(world.campaign.world.locations), "")
    raid = world.campaign.raids[0].id if world.campaign.raids else ""
    item = next(iter(sorted(world.campaign.item_ids())), "")
    return [
        (vocab.UI_ACT_ANNOUNCE, [("room", vocab.UI_FIELD_ROOM, room),
                                 ("text", vocab.UI_FIELD_TEXT, "…")],
         lambda w, v, now: gm.announce(w, v["room"], v["text"])),
        (vocab.UI_ACT_WHISPER, [("node", vocab.UI_FIELD_NODE, "!a1b2c3d4"),
                                ("text", vocab.UI_FIELD_TEXT, "…")],
         lambda w, v, now: gm.whisper(w, v["node"], v["text"])),
        (vocab.UI_ACT_SET_FLAG, [("node", vocab.UI_FIELD_NODE_OR_WORLD, ""),
                                 ("flag", vocab.UI_FIELD_FLAG, "")],
         lambda w, v, now: gm.set_flag(w, v["node"] or None, v["flag"])),
        (vocab.UI_ACT_CLEAR_FLAG, [("node", vocab.UI_FIELD_NODE_OR_WORLD, ""),
                                   ("flag", vocab.UI_FIELD_FLAG, "")],
         lambda w, v, now: gm.clear_flag(w, v["node"] or None, v["flag"])),
        (vocab.UI_ACT_TELEPORT, [("node", vocab.UI_FIELD_NODE, ""),
                                 ("room", vocab.UI_FIELD_ROOM, room)],
         lambda w, v, now: gm.teleport(w, v["node"], v["room"])),
        (vocab.UI_ACT_HEAL, [("node", vocab.UI_FIELD_NODE, "")],
         lambda w, v, now: gm.heal(w, v["node"])),
        (vocab.UI_ACT_GOLD, [("node", vocab.UI_FIELD_NODE, ""),
                             ("amount", vocab.UI_FIELD_AMOUNT, "10")],
         lambda w, v, now: gm.give_gold(w, v["node"], int(v["amount"]))),
        (vocab.UI_ACT_ITEM, [("node", vocab.UI_FIELD_NODE, ""),
                             ("item", vocab.UI_FIELD_ITEM, item)],
         lambda w, v, now: gm.give_item(w, v["node"], v["item"])),
        (vocab.UI_ACT_RAID, [("raid", vocab.UI_FIELD_RAID, raid)],
         lambda w, v, now: gm.force_raid(w, v["raid"], now)),
        (vocab.UI_ACT_EXPIRE, [("room", vocab.UI_FIELD_ROOM, "")],
         lambda w, v, now: gm.expire_turn(w, v["room"], now)),
    ]


class Prompt(ModalScreen[dict | None]):
    """A tiny field form for one GM action. Enter on the last field submits;
    Escape cancels."""

    def __init__(self, title: str, fields: list[tuple[str, str, str]]) -> None:
        super().__init__()
        self._title, self._fields = title, fields

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt-box"):
            yield Label(f"[b]{self._title}[/b]")
            for i, (_, label, example) in enumerate(self._fields):
                yield Label(label)
                yield Input(placeholder=example, id=f"f{i}")

    def on_mount(self) -> None:
        self.query(Input).first().focus()

    def key_escape(self) -> None:
        self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        # Stop the bubble: without this the host App's own handler also sees
        # this submission (and looks for a tab that isn't there).
        event.stop()
        inputs = list(self.query(Input))
        i = inputs.index(event.input)
        if i + 1 < len(inputs):
            inputs[i + 1].focus()
            return
        self.dismiss({key: inp.value.strip()
                      for (key, _, _), inp in zip(self._fields, inputs)})


class GmCockpit(App):
    """The cockpit app. See the module docstring for the threading contract."""

    CSS = """
    #status { width: 34%; border: solid $primary; padding: 0 1; }
    #center { width: 44%; }
    #log    { height: 1fr; border: solid $secondary; }
    #actions { width: 22%; border: solid $accent; }
    #prompt-box { width: 60; padding: 1 2; background: $surface;
                  border: thick $primary; align: center middle; }
    Prompt { align: center middle; }
    """
    def __init__(self, session: HostSession, *, sim: bool) -> None:
        super().__init__()
        self.session = session
        self.sim = sim
        self._ops: queue.Queue = queue.Queue()   # closures for the pump worker
        self._actions = gm_actions(session.world)
        # Titles and key labels are read now, not at import: the campaign
        # just loaded decided the language (engine/vocab.py).
        self.title = vocab.UI_COCKPIT_TITLE
        self.bind("q", "quit", description=vocab.UI_QUIT)
        self.bind("i", "inject", description=vocab.UI_INJECT_KEY)

    # --- layout --------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal():
            yield Static("", id="status")
            with Vertical(id="center"):
                yield RichLog(id="log", markup=True, wrap=True)
            yield OptionList(*[Option(t, id=str(i))
                               for i, (t, _, _) in enumerate(self._actions)],
                             id="actions")
        yield Footer()

    def on_mount(self) -> None:
        s = self.session
        s.on_rx = lambda m: self.call_from_thread(
            self._log, f"[cyan]<- {m.sender} {m.kind}"
                       f"{'#' + m.channel if m.channel else ''}[/cyan] {m.text}")
        s.on_tx = lambda r: self.call_from_thread(
            self._log, f"[green]-> {r.kind}:{r.target}[/green] {r.text}")
        s.on_note = lambda t: self.call_from_thread(self._log, f"[yellow]{t}[/yellow]")
        mode = vocab.UI_MODE_SIM if self.sim else vocab.UI_MODE_RADIO
        self._log(f"[b]{vocab.UI_COCKPIT_READY.format(mode=mode, save=s.store.path.name)}[/b]")
        for warning in s.startup_warnings():
            self._log(f"[yellow]{vocab.UI_WARNING.format(text=warning)}[/yellow]")
        self.run_worker(self._pump_forever, thread=True, exclusive=True)

    # --- the single owner of the world ---------------------------------
    def _pump_forever(self) -> None:
        worker = get_current_worker()
        self.session.rearm(time.monotonic())
        while not worker.is_cancelled:
            now = time.monotonic()
            while True:
                try:
                    op = self._ops.get_nowait()
                except queue.Empty:
                    break
                try:
                    self.session.gm_apply(op(self.session.world, now))
                except gm.GmError as e:
                    self.call_from_thread(self._log, f"[red]⚠ {e}[/red]")
                except Exception as e:                     # a lever must never kill the host
                    self.call_from_thread(self._log, f"[red]⚠ {type(e).__name__}: {e}[/red]")
            try:
                self.session.pump_once(now)
            except Exception as e:
                # A serial hiccup must not kill the host: report it and keep
                # the loop (and the shutdown save) alive.
                self.call_from_thread(self._log, f"[red]⚠ pump: {type(e).__name__}: {e}[/red]")
            # The dashboard is rendered HERE, by the world's only owner —
            # reading it from the UI thread would race the pump's mutations.
            self.call_from_thread(self._set_status, status_panel_lines(self.session.world))
            time.sleep(POLL)
        self.session.close()

    # --- UI events (never touch the world; enqueue) ---------------------
    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        title, fields, builder = self._actions[int(event.option.id)]

        def submitted(values: dict | None) -> None:
            if values is None:
                return
            self._log(f"[magenta]GM ▸ {title}: {values}[/magenta]")
            self._ops.put(lambda w, now: builder(w, values, now))

        self.push_screen(Prompt(title, fields), submitted)

    def action_inject(self) -> None:
        if not self.sim:
            self._log(f"[red]⚠ {vocab.UI_INJECT_SIM_ONLY}[/red]")
            return

        def submitted(values: dict | None) -> None:
            if values is None or not values.get("line"):
                return
            parsed = parse_line(values["line"])
            if parsed[0] != "player":
                self._log(f"[red]⚠ {vocab.UI_INJECT_FORMAT}[/red]")
                return
            self._log(f"[cyan]sim ▸ {values['line']}[/cyan]")
            msg = parsed[1]

            def inject(w, now):
                self.session.transport.inject(msg)
                return []
            self._ops.put(inject)

        self.push_screen(Prompt(vocab.UI_INJECT,
                                [("line", vocab.UI_FIELD_LINE, vocab.UI_INJECT_EXAMPLE)]),
                         submitted)

    def _log(self, text: str) -> None:
        self.query_one("#log", RichLog).write(text)

    def _set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(text)


# --- entry --------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("usage: python -m ui.gm_cockpit <campaign.toml> </dev/ttyUSB0 | --sim>")
        return 2
    campaign_path, target = Path(argv[0]), argv[1]
    sim = target == "--sim"
    try:
        if sim:
            # The simulator keeps its own save: prototyping must never
            # contaminate the real deployment's world.
            session = HostSession.boot(campaign_path, transport=SimTransport(),
                                       save_path=SAVES_DIR / "gm_cockpit_sim.json")
        else:
            # Field sessions are data: the cockpit must record telemetry
            # exactly like `python -m host` does.
            telemetry = Telemetry(TELEMETRY_PATH) if TELEMETRY_ON else None
            session = HostSession.boot(campaign_path, port=target, telemetry=telemetry)
            if telemetry:
                telemetry.log("session_start",
                              detail=f"node={session.transport.node} (gm_cockpit)")
    except (ContentError, SaveError) as e:
        print(f"error: {e}")
        return 1
    GmCockpit(session, sim=sim).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
