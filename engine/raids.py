"""World encounters: bands that periodically pass through the open world.

The PBM seed of the faction design (14.2): "raiders come by, and your faction
changes the odds of being robbed". Every roughly `every` seconds (seeded
jitter, so no two deployments tick in lockstep) a raid crosses ONE of its
rooms; each character standing there rolls against the raid's robbery chance
— shifted by their faction's stance — and loses seeded dice of gold if it
lands. The pass is public (the room's channel sees the band and who got hit);
the exact toll is personal (a DM).

Time and determinism: like combat deadlines, the next-pass schedule is wall
clock and is NOT persisted — the host re-arms it after a restart. What IS
persisted is `raid_counter`, the position in the seeded stream: a draw is
never repeated after a restart (rearm itself consumes draws, so a restarted
session shifts the stream — what stays guaranteed is that it never rewinds).
A pass through an empty room is skipped outright: nothing observable happens,
and airtime is budget (§3) — the world does not narrate to nobody.

Raids belong to the WORLD: a character inside an adventure is beyond their
reach, even when the adventure names a room with the same id as one on the
route (room ids are local per bundle — the same reason CombatState carries
its adventure).
"""

from __future__ import annotations


from . import vocab_es as vocab
from .model import Raid
from .reply import Reply
from .state import WorldState, roll_effect


def rearm(world: WorldState, now: float) -> None:
    """Schedule every raid's next pass against this process's clock.

    Called at boot (fresh or restored). The first window is a full seeded
    interval, not "immediately": a node restart must not summon the bandits.
    """
    world.raid_next = {r.id: now + _interval(world, r) for r in world.campaign.raids}


def tick(world: WorldState, now: float) -> list[Reply]:
    """Fire every raid whose moment has come, and schedule its next pass."""
    replies: list[Reply] = []
    for raid in world.campaign.raids:
        due = world.raid_next.get(raid.id)
        if due is None:                       # host skipped rearm (tests, sim REPL)
            world.raid_next[raid.id] = now + _interval(world, raid)
            continue
        if now < due:
            continue
        world.raid_next[raid.id] = now + _interval(world, raid)
        replies += _pass_through(world, raid)
    return replies


def _interval(world: WorldState, raid: Raid) -> float:
    """Seconds until the next pass: the mean ± half, from the seeded stream."""
    return raid.every * (0.5 + world.raid_rng().random())


def force(world: WorldState, raid_id: str, now: float) -> list[Reply]:
    """Fire one raid NOW (the GM's lever) and reschedule its next pass."""
    raid = next((r for r in world.campaign.raids if r.id == raid_id), None)
    if raid is None:
        raise ValueError(f"no raid '{raid_id}' in this campaign")
    world.raid_next[raid.id] = now + _interval(world, raid)
    return _pass_through(world, raid)


def _pass_through(world: WorldState, raid: Raid) -> list[Reply]:
    """One pass: pick the room, rob the present, tell the room and the robbed."""
    def robbable(loc: str) -> list[tuple[str, object]]:
        # World-side and breathing: adventure members are elsewhere even when
        # their room shares an id, and corpses draw no narration.
        return [(n, c) for n, c in world.characters.items()
                if c.location == loc and not c.adventure and c.alive]

    candidates = {loc: robbable(loc) for loc in raid.locations}
    rooms = [loc for loc, present in candidates.items() if present]
    if not rooms:
        return []                             # nobody anywhere on its route: no airtime
    room = rooms[world.raid_rng().randrange(len(rooms))]

    replies = [Reply("channel", room, raid.description)]
    for node, char in candidates[room]:
        stance = next((r for r in raid.stances
                       if all(world.condition_met(char, c) for c in r.when)),
                      None) or (raid.factions.get(char.faction) if char.faction else None)
        chance = raid.chance + (stance.chance_mod if stance else 0)
        if world.raid_rng().randint(1, 100) > chance:
            continue
        taken = min(char.gold, abs(roll_effect(raid.amount, world.raid_rng())))
        if taken <= 0:
            continue
        char.gold -= taken
        replies.append(Reply("channel", room, vocab.RAID_ROBBED_PUBLIC.format(name=char.name)))
        replies.append(Reply("dm", node, vocab.RAID_ROBBED.format(gold=taken)))
    return replies



