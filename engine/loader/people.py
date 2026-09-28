"""Origins (how a character is born), NPCs (people to talk to) and factions."""

from __future__ import annotations

from ..errors import ContentError
from ..model import Faction, Npc, Origin

from .adventures import _noticing
from .fields import _as_int, _keyed, _load_dir, _read_toml, _require
from .interactions import _interaction_from, _validate_interaction


def load_factions(directory) -> dict[str, Faction]:
    """Load every `*.toml` in a factions directory."""
    return _load_dir(directory, lambda f: _keyed(load_faction(f)), "faction")


def load_faction(path) -> Faction:
    raw = _read_toml(path)
    ctx = str(path)
    fa = _require(raw, "faction", ctx)
    fid = _require(fa, "id", f"{ctx} [faction]")
    if fid == "none":
        raise ContentError(f"{ctx}: 'none' is reserved — `faction.none` is the "
                           f"condition for belonging to NO faction")
    return Faction(id=fid, name=fa.get("name", fid), description=fa.get("description", ""))

# --- Origins -----------------------------------------------------------


def load_origins(directory) -> dict[str, Origin]:
    """Load every `*.toml` in an origins directory."""
    return _load_dir(directory, lambda f: _keyed(load_origin(f)), "origin")


def load_origin(path) -> Origin:
    """Load and validate a single origin file (an interaction graph plus the
    origin's identity — the prototype the other three uses generalize)."""
    raw = _read_toml(path)
    ctx = str(path)

    og = _require(raw, "origin", ctx)
    oid = _require(og, "id", f"{ctx} [origin]")
    graph = _interaction_from(_require(raw, "steps", ctx),
                              _require(og, "start", f"{ctx} [origin]"), ctx)
    _validate_interaction(graph, ctx)
    for sid, st in graph.steps.items():
        for opt in st.options:
            if opt.enter or opt.prologue:
                # Creation would silently ignore these (it always births into
                # the world's spawn); accepting them would let an author write
                # an ending that validates cleanly and does nothing.
                raise ContentError(
                    f"{ctx} [steps.{sid}]: an origin cannot use enter/prologue — "
                    f"creation always ends at the world's spawn")
            if opt.conditions:
                # Equally dead: conditions read a character, and during
                # creation there is none yet — the option would simply never
                # be shown to anyone, silently.
                raise ContentError(
                    f"{ctx} [steps.{sid}]: an origin option cannot have "
                    f"conditions — there is no character yet to evaluate them "
                    f"against, so the option could never appear")
            if opt.clear_flags:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: an origin option cannot clear_flags — "
                    f"a new character has none to clear")
            if opt.announce:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: an origin option cannot announce — "
                    f"during creation the character stands in no room yet")
            if opt.leave_faction:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: an origin option cannot leave a faction — "
                    f"a character being born belongs to none yet")
            if opt.rotate_channel:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: an origin option cannot rotate a channel — "
                    f"a character being born holds nobody's trust to revoke")
            if opt.found_settlement:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: an origin option cannot found a settlement — "
                    f"the prize belongs to a chain played in the world")
    return Origin(id=oid, name=og.get("name", oid), intro=og.get("intro", ""), graph=graph,
                  order=_as_int(og.get("order", 0), "order", f"{ctx} [origin]"))

# --- NPCs: people as placeable content ---------------------------------


def load_npcs(directory) -> dict[str, Npc]:
    """Load every `*.toml` in an npcs directory.

    An NPC file is its identity plus its dialogue graph; where it *stands*
    is a placement (campaign `[[npcs]]` for the world, chapter `[[npcs]]`
    inside an adventure) — the same definition/placement split as monsters."""
    return _load_dir(directory, lambda f: _keyed(load_npc(f)), "npc")


def load_npc(path) -> Npc:
    """Load and validate a single NPC file."""
    raw = _read_toml(path)
    ctx = str(path)
    np = _require(raw, "npc", ctx)
    nid = _require(np, "id", f"{ctx} [npc]")
    dialogue = _interaction_from(_require(raw, "steps", ctx),
                                 _require(np, "start", f"{ctx} [npc]"), ctx)
    _validate_interaction(dialogue, ctx)
    return Npc(id=nid, name=np.get("name", nid), description=np.get("description", ""),
               perception=_as_int(np.get("perception", 0), "perception", f"{ctx} [npc]"),
               #  NPCs don't fight, so "attack" is monsters-only.
               on_noticing=_noticing(np, f"{ctx} [npc]", allowed=("shout", "quiet"),
                                     default="quiet"),
               private=bool(np.get("private", False)),
               farewell=str(np.get("farewell", "")),
               dialogue=dialogue)
