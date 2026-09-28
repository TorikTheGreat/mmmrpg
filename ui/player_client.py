"""The player client — one window, many players (Textual TUI).

A tab per radio (or per simulated player): channel list with unread badges,
the selected feed's log, your character sheet (the last `estado` line the
radio actually received — the client never peeks at engine state), and a
free notes pad that persists per tab. The input line talks to whatever feed
is selected: a room broadcasts, «✉ DM» writes the engine. `d` sends a
player-to-player DM — node to node, the engine never sees it.

    python -m ui.player_client --radio /dev/ttyACM0 --radio /dev/ttyUSB1
    python -m ui.player_client --sim J1 --sim J2
    python -m ui.player_client --radio /dev/ttyACM0

Same threading contract as the cockpit: links are touched only by the pump
worker; the UI enqueues sends and receives feed lines via call_from_thread.
"""

from __future__ import annotations

import argparse
import queue
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from textual.app import App, ComposeResult                          # noqa: E402
from textual.containers import Horizontal, Vertical                 # noqa: E402
from textual.widgets import (                                       # noqa: E402
    Footer, Header, Input, OptionList, RichLog, Static, TabbedContent, TabPane,
    TextArea,
)
from textual.widgets.option_list import Option                      # noqa: E402
from textual.worker import get_current_worker                       # noqa: E402

from engine import vocab                                           # noqa: E402
from ui.gm_cockpit import Prompt                                        # noqa: E402
from ui.links import DM_FEED, Feed, SerialLink, SimHub, radio_rooms  # noqa: E402

POLL = 0.5
NOTES_DIR = Path(__file__).resolve().parent.parent / "notes"


def _looks_like_status(text: str) -> bool:
    """The character sheet line, recognized from the traffic itself (by words
    every `estado` sheet carries — the client never peeks at engine state)."""
    return all(marker in text for marker in vocab.STATUS_MARKERS)


class Pane:
    """One tab's state (pure data; the widgets read from it)."""

    def __init__(self, link) -> None:
        self.link = link
        self.feeds: dict[str, list[str]] = {DM_FEED: []}
        for room in link.rooms:
            self.feeds[room] = []
        self.unread: dict[str, int] = {}
        self.selected = DM_FEED
        self.status_line = f"[dim]{vocab.UI_NO_STATUS_YET}[/dim]"

    def deliver(self, feed: Feed) -> None:
        self.feeds.setdefault(feed.channel, []).append(
            f"[b]{feed.sender}[/b] {feed.text}")
        if _looks_like_status(feed.text):
            self.status_line = feed.text
        if feed.channel != self.selected:
            self.unread[feed.channel] = self.unread.get(feed.channel, 0) + 1

    def local_echo(self, channel: str, text: str) -> None:
        self.feeds.setdefault(channel, []).append(f"[cyan]{vocab.UI_YOU}[/cyan] {text}")

    def channel_options(self) -> list[Option]:
        out = []
        for ch in self.feeds:
            n = self.unread.get(ch, 0)
            badge = f" [red]●{n}[/red]" if n else ""
            marker = "▸ " if ch == self.selected else "  "
            out.append(Option(f"{marker}{ch}{badge}", id=ch))
        return out


class PlayerClient(App):
    CSS = """
    .channels { width: 22%; border: solid $primary; }
    .log     { width: 52%; border: solid $secondary; }
    .side    { width: 26%; }
    .stats   { height: 7; border: solid $accent; padding: 0 1; }
    .notes   { height: 1fr; border: solid $accent; }
    .input   { dock: bottom; }
    #prompt-box { width: 60; padding: 1 2; background: $surface;
                  border: thick $primary; align: center middle; }
    Prompt { align: center middle; }
    """
    def __init__(self, panes: list[Pane], hub: SimHub | None) -> None:
        super().__init__()
        self.panes = panes
        self.hub = hub
        self._sends: queue.Queue = queue.Queue()
        # Read now, not at import: the loaded campaign chose the language.
        self.title = vocab.UI_CLIENT_TITLE
        self.bind("q", "quit", description=vocab.UI_QUIT)
        self.bind("d", "dm_player", description=vocab.UI_DM_PLAYER)

    # --- layout --------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with TabbedContent():
            for i, pane in enumerate(self.panes):
                with TabPane(pane.link.label, id=f"tab{i}"):
                    with Vertical():
                        with Horizontal():
                            yield OptionList(*pane.channel_options(),
                                             id=f"channels{i}", classes="channels")
                            yield RichLog(id=f"log{i}", classes="log",
                                          markup=True, wrap=True)
                            with Vertical(classes="side"):
                                yield Static(pane.status_line, id=f"stats{i}",
                                             classes="stats")
                                yield TextArea(self._load_notes(pane), id=f"notes{i}",
                                               classes="notes")
                        yield Input(placeholder=vocab.UI_TYPE_HERE,
                                    id=f"input{i}", classes="input")
        yield Footer()

    def on_mount(self) -> None:
        self.run_worker(self._pump_forever, thread=True, exclusive=True)

    # --- the pump worker (sole owner of links and hub) -------------------
    def _pump_forever(self) -> None:
        worker = get_current_worker()
        while not worker.is_cancelled:
            now = time.monotonic()
            while True:
                try:
                    send = self._sends.get_nowait()
                except queue.Empty:
                    break
                try:
                    err = send()
                    if err:
                        self.call_from_thread(self._toast, err)
                except Exception as e:      # a send must never kill the pump
                    self.call_from_thread(self._toast, f"{type(e).__name__}: {e}")
            if self.hub:
                self.hub.pump(now)
            for i, pane in enumerate(self.panes):
                feeds = pane.link.poll()
                if feeds:
                    self.call_from_thread(self._deliver, i, feeds)
            time.sleep(POLL)
        for pane in self.panes:
            pane.link.close()
        if self.hub:
            self.hub.close()

    # --- UI side --------------------------------------------------------
    def _deliver(self, i: int, feeds: list[Feed]) -> None:
        pane = self.panes[i]
        for f in feeds:
            pane.deliver(f)
            if f.channel == pane.selected:
                self.query_one(f"#log{i}", RichLog).write(
                    f"[b]{f.sender}[/b] {f.text}")
        self.query_one(f"#stats{i}", Static).update(pane.status_line)
        self._rebuild_channels(i)

    def _rebuild_channels(self, i: int) -> None:
        lst = self.query_one(f"#channels{i}", OptionList)
        lst.clear_options()
        lst.add_options(self.panes[i].channel_options())

    def _pane_index(self, widget) -> int:
        node = widget
        while node is not None and not (isinstance(node, TabPane)):
            node = node.parent
        return int(node.id.removeprefix("tab"))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        i = self._pane_index(event.option_list)
        pane = self.panes[i]
        pane.selected = event.option.id
        pane.unread.pop(pane.selected, None)
        log = self.query_one(f"#log{i}", RichLog)
        log.clear()
        for line in pane.feeds.get(pane.selected, []):
            log.write(line)
        self._rebuild_channels(i)
        self.query_one(f"#input{i}", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        if not text:
            return
        i = self._pane_index(event.input)
        pane = self.panes[i]
        event.input.value = ""
        pane.local_echo(pane.selected, text)
        self.query_one(f"#log{i}", RichLog).write(f"[cyan]{vocab.UI_YOU}[/cyan] {text}")
        link, channel = pane.link, pane.selected
        if channel == DM_FEED:
            self._sends.put(lambda: link.dm_engine(text))
        else:
            self._sends.put(lambda: link.say(channel, text))

    def action_dm_player(self) -> None:
        try:
            active = self.query_one(TabbedContent).active or "tab0"
            i = int(active.removeprefix("tab"))
        except Exception:
            i = 0
        pane = self.panes[i]

        def submitted(values: dict | None) -> None:
            if not values or not values.get("node") or not values.get("text"):
                return
            node, text = values["node"], values["text"]
            pane.local_echo(DM_FEED, vocab.UI_DM_PLAYER_ECHO.format(node=node, text=text))
            if pane.selected == DM_FEED:
                self.query_one(f"#log{i}", RichLog).write(
                    f"[cyan]{vocab.UI_YOU} → {node}[/cyan] {text}")
            self._sends.put(lambda: pane.link.dm_player(node, text))

        self.push_screen(Prompt(vocab.UI_DM_PLAYER_PROMPT,
                                [("node", vocab.UI_FIELD_NODE, "J2 / !a1b2c3d4"),
                                 ("text", vocab.UI_FIELD_TEXT, "…")]),
                         submitted)

    def _toast(self, text: str) -> None:
        self.notify(text, severity="warning")

    # --- notes persistence ----------------------------------------------
    def _load_notes(self, pane: Pane) -> str:
        path = NOTES_DIR / f"{pane.link.label}.md"
        return path.read_text() if path.exists() else ""

    def on_unmount(self) -> None:
        NOTES_DIR.mkdir(exist_ok=True)
        for i, pane in enumerate(self.panes):
            try:
                text = self.query_one(f"#notes{i}", TextArea).text
                (NOTES_DIR / f"{pane.link.label}.md").write_text(text)
            except Exception:
                pass                       # notes must never block shutdown


# --- entry --------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--radio", action="append", default=[],
                    help="serial port of a player radio (repeatable)")
    ap.add_argument("--sim", action="append", default=[],
                    help="a simulated player's node id (repeatable)")
    ap.add_argument("--campaign", default="content/campaign.toml")
    ap.add_argument("--dm", default="", help="the DM node id (serial; else learned)")
    args = ap.parse_args(argv)
    if not args.radio and not args.sim:
        ap.error("at least one --radio or --sim")

    panes: list[Pane] = []
    hub = SimHub(args.campaign) if args.sim else None
    for node in args.sim:
        panes.append(Pane(hub.link(node)))
    if args.radio:
        rooms = radio_rooms(args.campaign)
        for port in args.radio:
            panes.append(Pane(SerialLink(port, rooms, dm_node=args.dm)))
    PlayerClient(panes, hub).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
