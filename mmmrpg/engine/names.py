"""Matching what a player TYPES against what the world calls things.

Players type what they read: `mirar` shows «Tolo, el aprendiz (prisionero)»
and they write `hablar Tolo` — with the capital their keyboard added on its
own (the T-Deck does). So every argument that names a thing (an NPC, a
creature, a room, an item) resolves here, case- and accent-insensitive, by:

1. the id or the full name, exactly (after normalizing); else
2. a single word of the name (3+ letters), if exactly ONE candidate has it.

An ambiguous word matches nothing — a wrong guess would be worse than asking
the player to be more specific.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

_MIN_WORD = 3


def normalize(text: str) -> str:
    """Casefold and strip accents: «Tolo» == «tolo», «Pocion» == «Poción»."""
    decomposed = unicodedata.normalize("NFD", text.casefold().strip())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def find(query: str, candidates: Sequence[tuple[str, str]]) -> str | None:
    """The id of the candidate `query` names, or None.

    `candidates` are (id, display name) pairs, in a stable order."""
    q = normalize(query)
    if not q:
        return None
    for cid, name in candidates:
        if q in (normalize(cid), normalize(name)):
            return cid
    by_word = [cid for cid, name in candidates if q in _words(name)]
    return by_word[0] if len(by_word) == 1 else None


def _words(name: str) -> set[str]:
    return {w for w in re.split(r"[^\w]+", normalize(name)) if len(w) >= _MIN_WORD}
