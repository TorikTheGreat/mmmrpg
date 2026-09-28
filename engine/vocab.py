"""The player-facing language in force: every engine module reads its words
through here (`from . import vocab`, then `vocab.SOMETHING` at call time).

What a player types and reads is localizable; the engine's logic is not.
Each language is a sibling module with the same names — `vocab_es.py` today —
and a campaign picks one (`[campaign] language`, Spanish by default: the
alpha runs in Costa Rica). Adding a language means writing `vocab_<code>.py`
and listing it in LANGUAGES; no engine module changes (Marco, 2026-09-27:
translating a campaign and adopting the game elsewhere must be simple).

The words are copied into this module's namespace on `use()`, so a module
must look them up when it runs (`vocab.X`), never copy them at import.
"""

from __future__ import annotations

import importlib

LANGUAGES = ("es",)
DEFAULT_LANGUAGE = "es"

_in_force = ""


def use(language: str) -> None:
    """Switch every player-facing word to `language` (e.g. "es")."""
    global _in_force
    if language not in LANGUAGES:
        raise ValueError(f"no vocabulary for language {language!r} "
                         f"(available: {', '.join(LANGUAGES)})")
    words = importlib.import_module(f"{__package__}.vocab_{language}")
    globals().update({name: value for name, value in vars(words).items()
                      if not name.startswith("_")})
    _in_force = language


def in_force() -> str:
    """The language currently in use."""
    return _in_force


use(DEFAULT_LANGUAGE)
