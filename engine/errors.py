"""The project's two error vocabularies, both aimed at humans.

Everything a content author or an operator can get wrong should surface as one
of these, with a message naming the file/field/reference — never a traceback.
"""


class _HumanError(Exception):
    """An error whose whole point is its message: a human reads it and fixes
    something. A message-less one is useless — refuse it at construction."""

    def __init__(self, message: str) -> None:
        if not isinstance(message, str) or not message:
            raise TypeError(f"{type(self).__name__} needs a message, got {message!r}")
        super().__init__(message)


class ContentError(_HumanError):
    """Error in campaign or origin content.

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
    content: it is closed with a note (store.restore), since it holds no
    value and redoing it costs one `hablar`.
    """
