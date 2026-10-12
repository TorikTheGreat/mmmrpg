"""Origins (how a character is born), NPCs (people to talk to) and factions
— the three content kinds that are mostly an identity plus, for the first
two, an interaction graph (interactions.py)."""

from __future__ import annotations

from ..conditions import NO_FACTION
from ..errors import ContentError
from ..model import HP, NOTICING_QUIET, NPC_NOTICINGS, Faction, Npc, Origin

from .fields import _coerce_int, _keyed, _load_dir, _noticing, _read_toml, _require
from .interactions import _interaction_from, _validate_interaction


def load_factions(directory) -> dict[str, Faction]:
    """Load every `*.toml` in a factions directory."""
    return _load_dir(directory, lambda f: _keyed(load_faction(f)), "faction")


def load_faction(path) -> Faction:
    """Load a single faction file: its id, name and description — all the
    engine keeps of a faction (what belonging means is content)."""
    raw = _read_toml(path)
    ctx = str(path)
    fa = _require(raw, "faction", ctx)
    fid = _require(fa, "id", f"{ctx} [faction]")
    if fid == NO_FACTION:
        raise ContentError(f"{ctx}: '{NO_FACTION}' is reserved — `faction.{NO_FACTION}` "
                           f"is the condition for belonging to NO faction")
    return Faction(id=fid, name=fa.get("name", fid), description=fa.get("description", ""))


# --- Origins -----------------------------------------------------------

# What an origin option may not carry (the fields, and why): each would
# validate cleanly and then do nothing (or something impossible) during
# creation. Checked in this order, first hit reported.
ORIGIN_FORBIDDEN = {
    # Creation would silently ignore these (it always births into the
    # world's spawn).
    ("enter", "prologue"): ("an origin cannot use enter/prologue — "
                            "creation always ends at the world's spawn"),
    # Conditions read a character, and during creation there is none yet —
    # the option would simply never be shown to anyone, silently.
    ("conditions",): ("an origin option cannot have conditions — there is no "
                      "character yet to evaluate them against, so the option could "
                      "never appear"),
    ("clear_flags",): "an origin option cannot clear_flags — a new character has none to clear",
    ("announce",): ("an origin option cannot announce — during creation the character "
                    "stands in no room yet"),
    ("leave_faction",): ("an origin option cannot leave a faction — a character being "
                         "born belongs to none yet"),
    ("rotate_channel",): ("an origin option cannot rotate a channel — a character being "
                          "born holds nobody's trust to revoke"),
    ("found_settlement",): ("an origin option cannot found a settlement — the prize "
                            "belongs to a chain played in the world"),
    ("take_items",): ("an origin option cannot take_items — a character being born "
                      "carries nothing yet, and a birth can't be refused and retried"),
}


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
            for fields, reason in ORIGIN_FORBIDDEN.items():
                if any(getattr(opt, f) for f in fields):
                    raise ContentError(f"{ctx} [steps.{sid}]: {reason}")
            if HP in opt.effects:
                # Birth rolls the effects, THEN starts at full hp: an `hp`
                # effect would be silently erased. max_hp is the birth stat.
                raise ContentError(f"{ctx} [steps.{sid}]: an origin option cannot have "
                                   f"an `{HP}` effect — a character is born at full hp; "
                                   f"use max_hp")
    return Origin(id=oid, name=og.get("name", oid), intro=og.get("intro", ""), graph=graph,
                  order=_coerce_int(og.get("order", 0), "order", f"{ctx} [origin]"))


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
               perception=_coerce_int(np.get("perception", 0), "perception", f"{ctx} [npc]"),
               on_noticing=_noticing(np, f"{ctx} [npc]", allowed=NPC_NOTICINGS,
                                     default=NOTICING_QUIET),
               private=bool(np.get("private", False)),
               farewell=str(np.get("farewell", "")),
               dialogue=dialogue)
