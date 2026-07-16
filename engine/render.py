"""Player-facing text rendering (localizable), shared by the dispatcher and
the guided flows so a given piece of text is formatted in exactly one place.
"""

from __future__ import annotations

from . import vocab_es as vocab
from .state import Character, WorldState


def status_line(char: Character) -> str:
    """One-line character sheet (name, hp, stats, gold)."""
    return vocab.STATUS.format(
        name=char.name, hp=char.hp, max_hp=char.max_hp,
        attack=char.attack, hit_chance=char.hit_chance, gold=char.gold)


def loc_name(world: WorldState, location: str) -> str:
    """Human-readable name of a location id (falls back to the id)."""
    loc = world.campaign.locations.get(location)
    return loc.name if loc else location


def help_list() -> str:
    """The compact list of command names shown by a bare `ayuda` (one short line
    to fit a single LoRa payload). Per-command detail is `ayuda <comando>`."""
    names = ", ".join(usage.split()[0] for usage, _ in vocab.COMMAND_HELP.values())
    return f"{vocab.HELP_LIST_HEADER}: {names}. {vocab.HELP_DETAIL_HINT}"


def look_text(world: WorldState, char: Character) -> str:
    """Describe a character's current location and who else is present."""
    parts: list[str] = []
    loc = world.campaign.locations.get(char.location)
    if loc:
        parts.append(f"{loc.name}: {loc.description}")
    others = [c.name for c in world.occupants(char.location) if c is not char]
    parts.append(vocab.LOOK_HERE.format(who=", ".join(others)) if others else vocab.LOOK_ALONE)
    return " | ".join(parts)
