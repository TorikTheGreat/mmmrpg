"""Widgets both front-ends share (the GM cockpit and the player client).

`Prompt` carries its own CSS, so an app that opens it needs no styling of
its own for it — the two apps had drifted into identical copies.
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, Label


class Prompt(ModalScreen[dict | None]):
    """A tiny field form: `fields` is [(key, label, example)], and the screen
    dismisses with {key: value}. Enter on the last field submits; Escape
    cancels (None)."""

    DEFAULT_CSS = """
    Prompt { align: center middle; }
    #prompt-box { width: 60; padding: 1 2; background: $surface;
                  border: thick $primary; align: center middle; }
    """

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
