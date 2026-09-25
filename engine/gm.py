"""The game master's levers — engine operations, not UI.

Every op is a plain function so ANY front-end can drive it (the Textual
cockpit, a REPL, a script), each validates its references loudly (a GM
mid-playtest needs "no such node" now, not a silent no-op), and each returns
the `Reply` list its consequences produce, to be sent through the host's
normal path — a GM action is world state changing, so it saves and
transmits like any other mutation.

Two design rules bind these:
- **Respect the engine's invariants** — teleport clears stealth, cancels a
  mid-dialogue, and extracts from a fight with the same bookkeeping fleeing
  uses; it never leaves the half-states a raw `char.location = x` would.
- **Settle the aftermath** — flag and location changes can advance quests
  and story edges; every mutating op runs the same sweep the dispatcher
  runs, so a GM-granted flag completes a quest exactly like an earned one.
"""

from __future__ import annotations

from . import combat, dispatch, interaction, raids, render
from .reply import Reply
from .state import Character, WorldState


class GmError(ValueError):
    """A GM op refused: bad reference or impossible request, said plainly."""

    def __init__(self, message: str) -> None:
        if not isinstance(message, str) or not message:
            raise TypeError(f"GmError needs a message, got {message!r}")
        super().__init__(message)


def _char(world: WorldState, node: str) -> Character:
    char = world.characters.get(node)
    if char is None:
        known = ", ".join(sorted(world.characters)) or "—"
        raise GmError(f"no character on node '{node}' (known: {known})")
    return char


# --- voice -------------------------------------------------------------

def announce(world: WorldState, location: str, text: str) -> list[Reply]:
    """One public line on a room's channel — the GM's narrator voice.

    The room must be live (world, founded, or an active adventure room):
    broadcasting to a dead room would vanish, and the GM should know."""
    live = (set(world.world_locations)
            | {loc for inst in world.running.values() for loc in inst.locations()})
    if location not in live:
        raise GmError(f"'{location}' is not a live room (live: {sorted(live)})")
    return [Reply("channel", location, text)]


def whisper(world: WorldState, node: str, text: str) -> list[Reply]:
    """A private DM-node line to one player — for nudges and rulings."""
    _char(world, node)
    return [Reply("dm", node, text)]


# --- flags (the universal lever) ---------------------------------------

def set_flag(world: WorldState, node: str | None, flag: str) -> list[Reply]:
    """Raise a flag — on a character, or on the world (node=None).

    THE most powerful lever: quests advance, dialogue gates open, story
    edges fire — whatever the content wired to that name. The aftermath
    sweep runs so those consequences land immediately."""
    if node is None:
        world.flags.add(flag)
    else:
        _char(world, node).flags.add(flag)
    return dispatch.aftermath(world)


def clear_flag(world: WorldState, node: str | None, flag: str) -> list[Reply]:
    """Erase a flag (character, or world with node=None)."""
    if node is None:
        world.flags.discard(flag)
    else:
        _char(world, node).flags.discard(flag)
    return dispatch.aftermath(world)


# --- bodies and purses --------------------------------------------------

def heal(world: WorldState, node: str) -> list[Reply]:
    """Restore a character to full hp (the classic unstick)."""
    char = _char(world, node)
    char.hp = char.max_hp
    return [Reply("dm", node, render.status_line(world, char))]


def give_gold(world: WorldState, node: str, amount: int) -> list[Reply]:
    """Adjust a purse. Negative allowed, but never below zero — the solvency
    rule binds the GM too (a negative purse would corrupt every later
    transaction check)."""
    char = _char(world, node)
    if char.gold + amount < 0:
        raise GmError(f"{char.name} has {char.gold}o — taking {-amount} would go negative")
    char.gold += amount
    return [Reply("dm", node, render.status_line(world, char))]


def give_item(world: WorldState, node: str, item_id: str) -> list[Reply]:
    char = _char(world, node)
    if item_id not in world.campaign.item_ids():
        raise GmError(f"no item '{item_id}' in this campaign "
                      f"(known: {sorted(world.campaign.item_ids())})")
    char.inventory.append(item_id)
    # `has.<item>` is a documented condition: a granted item can complete a
    # quest, so the sweep runs here as it does for flags.
    return ([Reply("dm", node, render.look_text(world, node, char))]
            + dispatch.aftermath(world))


# --- space --------------------------------------------------------------

def teleport(world: WorldState, node: str, dest: str, now: float = 0.0) -> list[Reply]:
    """Move a character by fiat — within their own context.

    Valid targets: the world's rooms (for world-side characters) or their
    adventure's rooms (for members) — never across bundles, the same rule
    every legitimate move follows. All relocation invariants hold: stealth
    dropped, a mid-dialogue cancelled, a fight left with the fleeing
    bookkeeping (no broadcastless ghost turns), the destination's fight
    joined openly."""
    char = _char(world, node)
    inst = world.instance_for(char)
    rooms = set(inst.locations()) if inst else set(world.world_locations)
    if dest not in rooms:
        raise GmError(f"'{dest}' is not a room of {char.name}'s context "
                      f"(valid: {sorted(rooms)})")
    if dest == char.location:
        # Not a no-op if we let it through: it would rip them out of their
        # own fight (and could dissolve it) for nothing.
        raise GmError(f"{char.name} is already in '{dest}'")
    replies: list[Reply] = []
    fight = world.combats.get(char.location)
    if fight is not None and node in fight.order:
        was_current = fight.order[fight.current] == node
        combat.remove_combatant(fight, node)
        ended = combat.player_left(world, fight)
        if ended is not None:
            replies += ended               # no zombie fight left behind
        elif was_current:
            # We vacated the turn that was in play: hand it on, or the fight
            # freezes forever pointing at a creature nobody can act for.
            replies += combat.advance(world, fight, now)
    char.location = dest
    char.drop_stealth()
    replies += interaction.cancel_if_left(world, node, char)
    replies += combat.join_if_fighting(world, node, char)
    replies.append(Reply("dm", node, render.look_text(world, node, char)))
    return replies + dispatch.aftermath(world)


# --- time ---------------------------------------------------------------

def force_raid(world: WorldState, raid_id: str, now: float) -> list[Reply]:
    """Fire a raid this instant (and reschedule its natural next pass)."""
    # Checked up front, not caught after: a ValueError from inside the op
    # (a malformed Reply, say) is an engine bug and must surface as one —
    # not as a polite refusal after the world was already half-changed.
    if all(r.id != raid_id for r in world.campaign.raids):
        raise GmError(f"no raid '{raid_id}' in this campaign")
    return raids.force(world, raid_id, now) + dispatch.aftermath(world)


def expire_turn(world: WorldState, location: str, now: float) -> list[Reply]:
    """End the current combat turn as if its clock ran out."""
    if location not in world.combats:
        raise GmError(f"no fight at '{location}'")
    # An expiry can end a fight (defeat), which the story graph reads.
    return combat.expire_turn(world, location, now) + dispatch.aftermath(world)
