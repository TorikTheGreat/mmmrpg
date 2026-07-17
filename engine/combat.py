"""Turn machine for combat encounters.

Combat is turn-based and public: turn announcements and staggered reminders
go to the location's channel. Time is passed in as `now` (seconds) so the
machine is deterministic and testable without real waiting.

Lifecycle:
  - The first `atacar` against a live monster in a room starts combat. The
    combatants are the players present plus the monster(s), acting in order.
  - On a player's turn they must act (`atacar`); acting resolves and advances
    the turn, cancelling any pending reminders.
  - A monster's turn resolves automatically (it attacks a present player).
  - `tick(now)` drives the passage of time: it re-announces the current turn
    at 1/3 and 2/3 of the limit, and skips the turn when it expires.
  - Combat ends when the last monster dies (victory) or no players remain
    (defeat).

All rolls come from `world.combat_roll` (seeded), so a whole fight is
reproducible from the world seed.
"""

from __future__ import annotations

from math import ceil

from . import vocab_es as vocab
from .reply import Reply
from .state import Character, CombatState, MonsterInstance, WorldState


# --- public entry points ----------------------------------------------

def player_attack(world: WorldState, node: str, char: Character, cmd, now: float) -> list[Reply]:
    """Resolve a player's `atacar <target>` and advance the turn.

    The caller guarantees `char` is alive (dead characters are gated out in the
    dispatcher), so no hp check is needed here."""
    loc = char.location
    monster = world.monsters.get(cmd.args[0])
    if monster is None or not monster.alive or monster.location != loc:
        return [Reply("channel", loc, vocab.ATTACK_NO_TARGET.format(target=cmd.args[0]))]

    combat = world.combats.get(loc)
    if combat is None:
        combat = _start_combat(world, loc, node)
    elif node not in combat.order:
        combat.order.append(node)                 # joined mid-fight; wait for your turn
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]
    elif combat.order[combat.current] != node:
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]

    replies = _player_hits_monster(world, char, monster, loc)
    replies += _advance(world, combat, now)
    return replies


def tick(world: WorldState, now: float) -> list[Reply]:
    """Drive time forward: emit staggered reminders and expire stale turns."""
    replies: list[Reply] = []
    for combat in list(world.combats.values()):
        replies += _tick_one(world, combat, now)
    return replies


# --- combat lifecycle --------------------------------------------------

def _start_combat(world: WorldState, loc: str, initiator: str) -> CombatState:
    players = [initiator] + [n for n, c in world.characters.items()
                             if c.location == loc and c.hp > 0 and n != initiator]
    monsters = [m.id for m in world.monsters.values() if m.location == loc and m.alive]
    combat = CombatState(location=loc, order=players + monsters, current=0)  # initiator acts first
    world.combats[loc] = combat
    return combat


def _advance(world: WorldState, combat: CombatState, now: float) -> list[Reply]:
    """Move to the next live combatant, resolving monster turns automatically,
    until it's a live player's turn (announced) or combat ends."""
    replies: list[Reply] = []
    for _ in range(2 * len(combat.order) + 4):     # bounded to avoid a stuck loop
        if not _live_monsters(world, combat):
            return replies + _end_combat(world, combat, victory=True)
        if not _live_players(world, combat):
            return replies + _end_combat(world, combat, victory=False)

        combat.current = (combat.current + 1) % len(combat.order)
        cid = combat.order[combat.current]
        if _is_dead(world, cid):
            continue
        if cid in world.monsters:                  # monster: resolve now, keep going
            replies += _monster_turn(world, combat, world.monsters[cid])
            continue
        # a live player's turn: set the deadline and announce it
        combat.deadline = now + world.campaign.turn_limit
        combat.reminders = 0
        char = world.characters[cid]
        replies.append(Reply("channel", combat.location,
                             vocab.TURN_ANNOUNCE.format(name=char.name, secs=world.campaign.turn_limit)))
        return replies
    return replies


def _tick_one(world: WorldState, combat: CombatState, now: float) -> list[Reply]:
    cid = combat.order[combat.current]
    if cid not in world.characters:                # only players have timed turns
        return []
    char = world.characters[cid]
    limit = world.campaign.turn_limit
    remaining = combat.deadline - now

    if remaining <= 0:
        return ([Reply("channel", combat.location, vocab.TURN_EXPIRED.format(name=char.name))]
                + _advance(world, combat, now))

    # How many thirds of the turn have elapsed (0, 1, or 2)? Derived from
    # `remaining` so a coarse tick that jumps past a threshold still fires
    # exactly one up-to-date reminder instead of getting stuck.
    level = 2 if remaining <= limit / 3 else (1 if remaining <= 2 * limit / 3 else 0)
    if level > combat.reminders:
        combat.reminders = level
        return [Reply("channel", combat.location,
                      vocab.TURN_REMIND.format(name=char.name, secs=ceil(remaining)))]
    return []


def _end_combat(world: WorldState, combat: CombatState, *, victory: bool) -> list[Reply]:
    world.combats.pop(combat.location, None)
    text = vocab.COMBAT_VICTORY if victory else vocab.COMBAT_DEFEAT
    return [Reply("channel", combat.location, text)]


# --- attack resolution -------------------------------------------------

def _player_hits_monster(world: WorldState, char: Character, monster: MonsterInstance,
                         loc: str) -> list[Reply]:
    if world.combat_roll(100) > char.hit_chance:
        return [Reply("channel", loc, vocab.ATTACK_MISS.format(attacker=char.name, target=monster.name))]
    monster.hp = max(0, monster.hp - char.attack)
    replies = [Reply("channel", loc, vocab.ATTACK_HIT.format(
        attacker=char.name, target=monster.name, damage=char.attack))]
    if not monster.alive:
        replies.append(Reply("channel", loc, vocab.MONSTER_DOWN.format(target=monster.name)))
        if monster.loot_gold:
            char.gold += monster.loot_gold
            replies.append(Reply("channel", loc, vocab.LOOT.format(
                attacker=char.name, loot=monster.loot_gold)))
    return replies


def _monster_turn(world: WorldState, combat: CombatState, monster: MonsterInstance) -> list[Reply]:
    target = _first_live_player(world, combat)
    if target is None:
        return []
    loc = combat.location
    if world.combat_roll(100) > monster.hit_chance:
        return [Reply("channel", loc, vocab.ATTACK_MISS.format(attacker=monster.name, target=target.name))]
    target.hp = max(0, target.hp - monster.damage)
    replies = [Reply("channel", loc, vocab.ATTACK_HIT.format(
        attacker=monster.name, target=target.name, damage=monster.damage))]
    if target.hp <= 0:
        replies.append(Reply("channel", loc, vocab.PLAYER_DOWN.format(name=target.name)))
    return replies


# --- helpers -----------------------------------------------------------

def _is_dead(world: WorldState, cid: str) -> bool:
    """Whether a combatant can no longer act (dead monster, or a dead/gone player)."""
    if cid in world.monsters:
        return not world.monsters[cid].alive
    char = world.characters.get(cid)
    return char is None or char.hp <= 0


def _can_act(world: WorldState, cid: str) -> bool:
    """A live player still in the fight (the single 'live combatant' predicate)."""
    char = world.characters.get(cid)
    return char is not None and char.hp > 0


def _live_monsters(world: WorldState, combat: CombatState) -> bool:
    return any(cid in world.monsters and world.monsters[cid].alive for cid in combat.order)


def _live_players(world: WorldState, combat: CombatState) -> bool:
    return any(_can_act(world, cid) for cid in combat.order)


def _first_live_player(world: WorldState, combat: CombatState) -> Character | None:
    for cid in combat.order:
        if _can_act(world, cid):
            return world.characters[cid]
    return None
