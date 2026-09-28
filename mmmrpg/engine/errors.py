"""The project's error vocabularies, all aimed at humans: `ContentError`
(the content author), `SaveError` (the operator restoring a game) and
`GmError` (the GM at the cockpit).

Everything a content author, an operator or a GM can get wrong should
surface as one of these, with a message naming the file/field/reference —
never a traceback.
"""


class _HumanError(Exception):
    """An error whose whole point is its message: a human reads it and fixes
    something. A message-less one is useless — refuse it at construction."""

    def __init__(self, message: str) -> None:
        if not isinstance(message, str) or not message:
            raise TypeError(f"{type(self).__name__} needs a message, got {message!r}")
        super().__init__(message)


class ContentError(_HumanError):
    """Error in any content file (campaign, adventures, bestiary, origins,
    NPCs, quests, factions) or across them.

    Carries a message aimed at the content author (which file, which field,
    what is wrong), not a stack trace. The loader validates on load and
    raises one of these instead of blowing up later.
    """


class SaveError(_HumanError):
    """Error restoring a saved game.

    Raised when a save belongs to a different campaign or references content
    that no longer exists (an item, room, adventure or origin removed while
    the save aged). Restoring is strict on purpose: a broken reference fails
    loudly naming the exact reference, instead of being cleaned up in silence
    — in an alpha, hand-fixing the save is acceptable; hiding the error is not.
    The one exception is a conversation half-way that no longer fits the
    content: it is closed with a note (saves.restore), since it holds no
    value and redoing it costs one `hablar`.
    """


class GmError(_HumanError, ValueError):
    """A GM op refused: bad reference or impossible request, said plainly.

    Raised by engine/gm.py before anything changes, so the cockpit can show
    the message and carry on. Still a ValueError, as it always was, for any
    front-end that catches that."""
