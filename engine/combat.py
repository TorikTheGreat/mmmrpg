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
    inst = _instance_of(world, char)
    monster = _monsters_in(inst, loc).get(cmd.args[0])
    if monster is None or not monster.alive:
        return [Reply("channel", loc, vocab.ATTACK_NO_TARGET.format(target=cmd.args[0]))]

    combat = world.combats.get(loc)
    if combat is None:
        combat = _start_combat(world, loc, node, char.adventure)
    elif node not in combat.order:
        combat.order.append(node)                 # joined mid-fight; wait for your turn
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]
    elif combat.order[combat.current] != node:
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]

    replies = _player_hits_monster(world, char, monster, loc, inst)
    replies += _advance(world, combat, now)
    return replies


def join_if_fighting(world: WorldState, node: str, char: Character) -> list[Reply]:
    """A character who walks into a room where a fight is under way joins it.

    Entering the room *is* entering the fight: they become targetable and get a
    turn, instead of staying invisible to the combat until they choose to attack.
    They go in at the back of the cycle, so they never jump ahead of someone who
    was already waiting their turn.
    """
    combat = world.combats.get(char.location)
    if combat is None or node in combat.order:
        return []
    combat.order.append(node)
    return [Reply("channel", char.location, vocab.JOINS_FIGHT.format(name=char.name))]


def tick(world: WorldState, now: float) -> list[Reply]:
    """Drive time forward: emit staggered reminders and expire stale turns."""
    replies: list[Reply] = []
    for combat in list(world.combats.values()):
        replies += _tick_one(world, combat, now)
    return replies


def rearm(world: WorldState, now: float) -> list[Reply]:
    """Give every restored combat's current turn a fresh deadline and
    re-announce it.

    Called once after loading a save. Turn deadlines are wall-clock and are
    not persisted: by the time a crashed node restarts they have long expired,
    and expiring a player's turn because the *node* died punishes the wrong
    party. So the pending turn restarts at the full limit, announced on the
    channel as any turn is.

    A save normally leaves `current` on a live player (monster turns resolve
    synchronously); if a hand-edited save doesn't, `_advance` walks on to the
    next live player — or ends the combat — exactly as in play.
    """
    replies: list[Reply] = []
    for combat in list(world.combats.values()):
        cid = combat.order[combat.current]
        char = world.characters.get(cid)
        if char is not None and char.alive:
            combat.deadline = now + world.campaign.turn_limit
            combat.reminders = 0
            replies.append(Reply("channel", combat.location, vocab.TURN_ANNOUNCE.format(
                name=char.name, secs=world.campaign.turn_limit)))
        else:
            replies += _advance(world, combat, now)
    return replies


# --- combat lifecycle --------------------------------------------------

def _instance_of(world: WorldState, char: Character):
    """The adventure a character is inside — the only safe way to resolve their
    room, since room ids are local to each bundle."""
    return world.running.get(char.adventure) if char.adventure else None


def _monsters_in(inst, loc: str) -> dict[str, MonsterInstance]:
    """The creatures an instance has standing in one of its rooms, by id."""
    if inst is None:
        return {}
    return {mid: m for mid, m in inst.monsters.items() if m.location == loc}


def _combat_monsters(world: WorldState, combat: CombatState) -> dict[str, MonsterInstance]:
    """The creatures of the fight, resolved through the instance it belongs to."""
    return _monsters_in(world.running.get(combat.adventure), combat.location)


def _raise_death_flag(inst, monster_id: str) -> None:
    """Report the mechanical fact upwards as the flag the content named, so the
    story graph can decide what a creature's death *means* (or ignore it)."""
    if inst is None:
        return
    for e in inst.chapter().encounters:
        if e.monster == monster_id and e.on_death:
            inst.flags.add(e.on_death)


def _start_combat(world: WorldState, loc: str, initiator: str, adventure: str) -> CombatState:
    """Open a fight: everyone present is in it, the one who struck acts first.

    Bystanders are drafted on purpose — standing in the room means standing in
    the fight (they are targetable, so they must also get turns)."""
    players = [initiator] + [n for n, c in world.characters.items()
                             if c.location == loc and c.hp > 0 and n != initiator]
    monsters = [m.id for m in _monsters_in(world.running.get(adventure), loc).values() if m.alive]
    combat = CombatState(location=loc, order=players + monsters, current=0,
                         adventure=adventure)                    # initiator acts first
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
        if _is_dead(world, combat, cid):
            continue
        monsters = _combat_monsters(world, combat)
        if cid in monsters:                        # monster: resolve now, keep going
            replies += _monster_turn(world, combat, monsters[cid])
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
    """Tear the fight down and tell the room which way it went."""
    world.combats.pop(combat.location, None)
    text = vocab.COMBAT_VICTORY if victory else vocab.COMBAT_DEFEAT
    return [Reply("channel", combat.location, text)]


# --- attack resolution -------------------------------------------------

def _player_hits_monster(world: WorldState, char: Character, monster: MonsterInstance,
                         loc: str, inst=None) -> list[Reply]:
    """Resolve one player blow: seeded d100 vs hit_chance, then damage, then —
    on a kill — the death flag (how the story graph learns of it) and loot.
    Faction stances do NOT apply here: they shape how creatures treat players,
    never the player's own aim (14.2 reads "te roben o te ataquen")."""
    if world.combat_roll(100) > char.hit_chance:
        return [Reply("channel", loc, vocab.ATTACK_MISS.format(attacker=char.name, target=monster.name))]
    monster.hp = max(0, monster.hp - char.attack)
    replies = [Reply("channel", loc, vocab.ATTACK_HIT.format(
        attacker=char.name, target=monster.name, damage=char.attack))]
    if not monster.alive:
        _raise_death_flag(inst, monster.id)
        replies.append(Reply("channel", loc, vocab.MONSTER_DOWN.format(target=monster.name)))
        if monster.loot_gold:
            char.gold += monster.loot_gold
            replies.append(Reply("channel", loc, vocab.LOOT.format(
                attacker=char.name, loot=monster.loot_gold)))
    return replies


def _stance_of(world: WorldState, combat: CombatState, monster_id: str, faction: str):
    """The placed encounter's stance toward one faction (None = no opinion)."""
    if not faction:
        return None
    inst = world.running.get(combat.adventure)
    if inst is None:
        return None
    for e in inst.chapter().encounters:
        if e.monster == monster_id:
            return e.factions.get(faction)
    return None


def _pick_target(world: WorldState, combat: CombatState,
                 monster: MonsterInstance) -> Character | None:
    """Who the creature goes for: affiliation shapes the order.

    "prefer"-faction members are struck first, "avoid"-faction members only
    when nobody else stands — the mechanical reading of rivalry and complicity
    that makes belonging matter (the content declares which is which)."""
    live = [world.characters[cid] for cid in combat.order if _can_act(world, cid)]
    if not live:
        return None

    def rank(char: Character) -> int:
        stance = _stance_of(world, combat, monster.id, char.faction)
        if stance is None or not stance.targeting:
            return 1
        return 0 if stance.targeting == "prefer" else 2
    return min(live, key=rank)      # stable: order position breaks ties, as before


def _monster_turn(world: WorldState, combat: CombatState, monster: MonsterInstance) -> list[Reply]:
    """A creature's automatic action: pick a target (affiliation-aware) and
    swing, with its hit chance shifted by its stance toward that target's
    faction. Resolved synchronously inside whichever command advanced the
    turn — monsters never wait on the clock."""
    target = _pick_target(world, combat, monster)
    if target is None:
        return []
    loc = combat.location
    stance = _stance_of(world, combat, monster.id, target.faction)
    hit_chance = monster.hit_chance + (stance.hit_mod if stance else 0)
    if world.combat_roll(100) > hit_chance:
        return [Reply("channel", loc, vocab.ATTACK_MISS.format(attacker=monster.name, target=target.name))]
    target.hp = max(0, target.hp - monster.damage)
    replies = [Reply("channel", loc, vocab.ATTACK_HIT.format(
        attacker=monster.name, target=target.name, damage=monster.damage))]
    if target.hp <= 0:
        replies.append(Reply("channel", loc, vocab.PLAYER_DOWN.format(name=target.name)))
    return replies


# --- helpers -----------------------------------------------------------

def _is_dead(world: WorldState, combat: CombatState, cid: str) -> bool:
    """Whether a combatant can no longer act (dead monster, or a dead/gone player)."""
    monsters = _combat_monsters(world, combat)
    if cid in monsters:
        return not monsters[cid].alive
    char = world.characters.get(cid)
    return char is None or char.hp <= 0


def _can_act(world: WorldState, cid: str) -> bool:
    """A live player still in the fight (the single 'live combatant' predicate)."""
    char = world.characters.get(cid)
    return char is not None and char.hp > 0


def _live_monsters(world: WorldState, combat: CombatState) -> bool:
    """Any creature of this fight still standing (victory check)."""
    monsters = _combat_monsters(world, combat)
    return any(cid in monsters and monsters[cid].alive for cid in combat.order)


def _live_players(world: WorldState, combat: CombatState) -> bool:
    """Any player of this fight still able to act (defeat check)."""
    return any(_can_act(world, cid) for cid in combat.order)


