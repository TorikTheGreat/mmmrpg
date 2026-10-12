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
reproducible from the world seed — with one deliberate exception: the flee
attempt is a stealth opposition, so it rides `world.stealth_roll` (a fight
replayed from combat_counter alone must skip flee outcomes).
"""

from __future__ import annotations

from math import ceil

from . import names, render, reserved_flags, stealth, vocab
from .commands import Command
from .model import TARGETING_PREFER, FactionStance, StanceRule
from .reply import Reply
from .state import AdventureInstance, Character, CombatState, MonsterInstance, WorldState


# --- public entry points ----------------------------------------------

def player_attack(world: WorldState, node: str, char: Character, cmd: Command,
                  now: float) -> list[Reply]:
    """Resolve a player's `atacar <target>` and advance the turn.

    The caller guarantees `char` is alive (dead characters are gated out in the
    dispatcher), so no hp check is needed here."""
    loc = char.location
    # Attacking is public — even a whiff at a wrong name was shouted on the
    # room's channel — so the hidden step out BEFORE anything resolves.
    was_hidden = char.sneaking
    revealed = stealth.reveal(world, node, char)

    inst = world.instance_for(char)
    here = _monsters_in(inst, loc)
    target_id = names.find(cmd.arg_text, [(mid, m.name) for mid, m in here.items()
                                          if m.alive])
    monster = here.get(target_id) if target_id else None
    if monster is None or not monster.alive:
        # Now visible, they stand in the fight like anyone else who is — a
        # whiffed reveal must not leave an untargetable bystander.
        return revealed + join_if_fighting(world, node, char) + \
            [Reply("channel", loc, vocab.ATTACK_NO_TARGET.format(target=cmd.arg_text))]

    combat = world.combats.get(loc)
    if combat is None:
        # An ambush drafts only the victim: creatures that never noticed the
        # attacker join the fight when someone attacks THEM (the surprise).
        # The free opening strike is structural: initiator acts first, and
        # the victim never got a turn against someone it couldn't see.
        only = monster.id if was_hidden else None
        combat = _start_combat(world, loc, node, char.adventure, only_monster=only)
    elif node not in combat.order:
        return revealed + _join_by_attacking(world, combat, node, char, monster, inst,
                                             was_hidden)
    elif combat.order[combat.current] != node:
        return revealed + [Reply("dm", node, vocab.NOT_YOUR_TURN)]
    _enlist(combat, monster.id)                   # a bystander creature, now in it
    replies = revealed + _player_hits_monster(world, char, monster, loc, inst)
    replies += advance(world, combat, now)
    return replies


def _join_by_attacking(world: WorldState, combat: CombatState, node: str, char: Character,
                       monster: MonsterInstance, inst: AdventureInstance | None,
                       was_hidden: bool) -> list[Reply]:
    """An attack from someone not yet in the running fight: they join it at
    the back of the order. Out in the open that is all — their turn comes.
    From hiding, the ambush edge survives: the opening strike resolves now,
    out of order, and the round goes on from whoever was already up (their
    pending turn is not stolen)."""
    _enlist(combat, node)
    if not was_hidden:
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]
    _enlist(combat, monster.id)
    replies = _player_hits_monster(world, char, monster, combat.location, inst)
    if not _live_monsters(world, combat):
        replies += _end_combat(world, combat, victory=True)
    return replies


def fight_of(world: WorldState, node: str, char: Character) -> CombatState | None:
    """The fight this character is IN (in its turn order, in its room), or
    None — being in a fighting room while hidden is not being in the fight."""
    fight = world.combats.get(char.location)
    return fight if fight is not None and node in fight.order else None


def join_if_fighting(world: WorldState, node: str, char: Character) -> list[Reply]:
    """A character who walks into a room where a fight is under way joins it.

    Entering the room *is* entering the fight: they become targetable and get a
    turn, instead of staying invisible to the combat until they choose to attack.
    They go in at the back of the cycle, so they never jump ahead of someone who
    was already waiting their turn.
    """
    combat = world.combats.get(char.location)
    if combat is None or node in combat.order or char.sneaking:
        return []                      # the unnoticed slip past a running fight
    combat.order.append(node)
    return [Reply("channel", char.location, vocab.JOINS_FIGHT.format(name=char.name))]


def leave_fight(world: WorldState, combat: CombatState, node: str,
                now: float) -> list[Reply]:
    """Take a player out of a fight they are in — by fleeing, or by the GM's
    teleport — and settle what that leaves behind: the fight's ending, or,
    when the leaver held the turn, the turn handed on (otherwise the fight
    would freeze pointing at someone who is gone)."""
    was_current = combat.order[combat.current] == node
    _remove_combatant(combat, node)
    ended = _player_left(world, combat)
    if ended is not None:
        return ended
    return advance(world, combat, now) if was_current else []


def _player_left(world: WorldState, combat: CombatState) -> list[Reply] | None:
    """The endings a departure can force, or None if the fight goes on.

    A downed teammate left behind at the monsters' mercy is the defeat
    ending, exactly as if the last blow had landed; truly nobody left means
    the fight simply stops existing — no exit path may leave a zombie fight
    ticking forever."""
    if _live_players(world, combat):
        return None
    if any(cid in world.characters for cid in combat.order):
        return _end_combat(world, combat, victory=False)
    world.combats.pop(combat.location, None)
    return [Reply("channel", combat.location, vocab.FIGHT_DISSOLVES)]


def _remove_combatant(combat: CombatState, cid: str) -> None:
    """Take one combatant out of the order, keeping the turn pointer on the
    same combatant."""
    i = combat.order.index(cid)
    combat.order.remove(cid)
    if i <= combat.current:
        combat.current -= 1


def expire_turn(world: WorldState, loc: str, now: float) -> list[Reply]:
    """The GM's unstick lever: end the current turn as if its clock ran out
    (same announce + advance as a natural expiry)."""
    combat = world.combats.get(loc)
    if combat is None:
        raise ValueError(f"no fight at '{loc}'")
    combat.deadline = now                  # remaining <= 0: _tick_one expires it
    return _tick_one(world, combat, now)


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
            replies.append(_start_turn(world, combat, char, now))
        else:
            replies += advance(world, combat, now)
    return replies


# --- combat lifecycle --------------------------------------------------

def _monsters_in(inst: AdventureInstance | None, loc: str) -> dict[str, MonsterInstance]:
    """The creatures an instance has standing in one of its rooms, by id."""
    if inst is None:
        return {}
    return {mid: m for mid, m in inst.monsters.items() if m.location == loc}


def _combat_monsters(world: WorldState, combat: CombatState) -> dict[str, MonsterInstance]:
    """The creatures of the fight, resolved through the instance it belongs to."""
    return _monsters_in(world.running.get(combat.adventure), combat.location)


def _raise_death_flag(inst: AdventureInstance | None, monster_id: str) -> None:
    """Report the mechanical fact upwards as the flag the content named, so the
    story graph can decide what a creature's death *means* (or ignore it)."""
    if inst is None:
        return
    for e in inst.chapter().encounters:
        if e.monster == monster_id and e.on_death:
            inst.flags.add(e.on_death)


def _start_combat(world: WorldState, loc: str, initiator: str, adventure: str,
                  only_monster: str | None = None) -> CombatState:
    """Open a fight: everyone present is in it, ordered by initiative.

    Bystanders are drafted on purpose — standing in the room means standing in
    the fight (they are targetable, so they must also get turns). Each
    combatant rolls d20 + initiative once, at the start; the opening strike
    already happened outside any order (that is the attacker's edge), so the
    round proceeds from the initiator's slot onward. `only_monster` narrows
    the creature side to the ambushed victim — a hidden attacker's opening
    does not wake the whole room."""
    inst = world.running.get(adventure)
    players = [initiator] + [n for n, c in world.characters.items()
                             if c.location == loc and c.alive and n != initiator
                             and not c.sneaking]   # the unseen are not drafted
    monsters = [m.id for m in _monsters_in(inst, loc).values() if m.alive
                and (only_monster is None or m.id == only_monster)]

    def rolled(cid: str) -> int:
        char = world.characters.get(cid)
        stat = (world.stat_of(char, "initiative") if char is not None
                else inst.monsters[cid].initiative)
        return world.combat_roll(20) + stat

    scores = {cid: rolled(cid) for cid in players + monsters}   # one roll each, in a fixed order
    order = sorted(scores, key=lambda cid: -scores[cid])        # stable: ties keep roll order
    combat = CombatState(location=loc, order=order, current=order.index(initiator),
                         adventure=adventure)
    world.combats[loc] = combat
    return combat


def advance(world: WorldState, combat: CombatState, now: float) -> list[Reply]:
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
        replies.append(_start_turn(world, combat, world.characters[cid], now))
        return replies
    return replies


def _start_turn(world: WorldState, combat: CombatState, char: Character,
                now: float) -> Reply:
    """Hand the turn to a live player: a fresh deadline, no reminders sent
    yet, and the room told whose turn it is."""
    combat.deadline = now + world.campaign.turn_limit
    combat.reminders = 0
    return Reply("channel", combat.location, vocab.TURN_ANNOUNCE.format(
        name=char.name, secs=world.campaign.turn_limit))


def _tick_one(world: WorldState, combat: CombatState, now: float) -> list[Reply]:
    cid = combat.order[combat.current]
    if cid not in world.characters:                # only players have timed turns
        return []
    char = world.characters[cid]
    limit = world.campaign.turn_limit
    remaining = combat.deadline - now

    if remaining <= 0:
        return ([Reply("channel", combat.location, vocab.TURN_EXPIRED.format(name=char.name))]
                + advance(world, combat, now))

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
                         loc: str, inst: AdventureInstance | None = None) -> list[Reply]:
    """Resolve one player blow: seeded d100 vs hit_chance, then damage (ATQ),
    both with what the player wears; then — on a kill — the death flag (how
    the story graph learns of it) and the loot, gold and items alike, for
    whoever landed the blow. Faction stances do NOT apply here: belonging
    decides whether you get robbed or attacked, never how well you aim."""
    if world.combat_roll(100) > world.stat_of(char, "hit_chance"):
        return [Reply("channel", loc, vocab.ATTACK_MISS.format(attacker=char.name, target=monster.name))]
    damage = world.stat_of(char, "attack")
    monster.hp = max(0, monster.hp - damage)
    replies = [Reply("channel", loc, vocab.ATTACK_HIT.format(
        attacker=char.name, target=monster.name, damage=damage))]
    if not monster.alive:
        _raise_death_flag(inst, monster.id)
        _grant_first_defeat(world, loc, monster.id,
                            adventure=inst.id if inst else "")
        replies.append(Reply("channel", loc, vocab.MONSTER_DOWN.format(target=monster.name)))
        if monster.loot_gold:
            char.gold += monster.loot_gold
            replies.append(Reply("channel", loc, vocab.LOOT.format(
                attacker=char.name, loot=monster.loot_gold)))
        if monster.loot_items:
            char.inventory.extend(monster.loot_items)
            got = ", ".join(render.item_refs(world.campaign.items, monster.loot_items))
            replies.append(Reply("channel", loc, vocab.LOOT_ITEMS.format(
                attacker=char.name, items=got)))
    return replies


def _grant_first_defeat(world: WorldState, loc: str, monster_id: str,
                        adventure: str) -> None:
    """The engine's first-time event for a kill: every combatant in the fight
    earns `defeated.<creature>` — INCLUDING the downed (Marco's recorded rule:
    participation is the credit; falling in the fight is participating).
    Silent, like `seen_by.*`: the flag is the fact; what defeating your
    first goblin MEANS (a milestone, a recognition quest, nothing) is the
    content's decision. A set can't be earned twice, so this is grind-proof
    by construction. The adventure check guards the room-id collision: a
    fight keyed at the same room id but belonging to another bundle must not
    have its combatants credited for this bundle's creature."""
    combat = world.combats.get(loc)
    if combat is None or combat.adventure != adventure:
        return
    for cid in combat.order:
        char = world.characters.get(cid)
        if char is not None:
            char.flags.add(reserved_flags.DEFEATED + monster_id)


def _stance_of(world: WorldState, combat: CombatState, monster_id: str,
               char: Character) -> FactionStance | StanceRule | None:
    """The placed encounter's stance toward one character (None = no opinion)."""
    inst = world.running.get(combat.adventure)
    if inst is None:
        return None
    encounter = next((e for e in inst.chapter().encounters if e.monster == monster_id), None)
    if encounter is None:
        return None
    return world.stance_toward(char, encounter.stances, encounter.factions)


def _pick_target(world: WorldState, combat: CombatState,
                 monster: MonsterInstance) -> Character | None:
    """Who the creature goes for: affiliation shapes the order.

    "prefer"-faction members are struck first, "avoid"-faction members only
    when nobody else stands — the mechanical reading of rivalry and complicity
    that makes belonging matter (the content declares which is which)."""
    # No sneaking check needed: hidden characters are never in the order
    # (a monster noticing one reveals it on the spot — see engine/stealth.py).
    live = [world.characters[cid] for cid in combat.order if _can_act(world, cid)]
    if not live:
        return None

    def rank(char: Character) -> int:
        stance = _stance_of(world, combat, monster.id, char)
        if stance is None or not stance.targeting:
            return 1
        return 0 if stance.targeting == TARGETING_PREFER else 2
    return min(live, key=rank)      # stable: order position breaks ties


def _monster_turn(world: WorldState, combat: CombatState, monster: MonsterInstance) -> list[Reply]:
    """A creature's automatic action: pick a target (affiliation-aware) and
    swing, with its hit chance shifted by its stance toward that target's
    faction. Resolved synchronously inside whichever command advanced the
    turn — monsters never wait on the clock."""
    target = _pick_target(world, combat, monster)
    if target is None:
        return []
    stance = _stance_of(world, combat, monster.id, target)
    hit_chance = monster.hit_chance + (stance.hit_mod if stance else 0)
    return _monster_strike(world, monster, target, combat.location, hit_chance)


def _monster_strike(world: WorldState, monster: MonsterInstance, target: Character,
                    loc: str, hit_chance: int) -> list[Reply]:
    """One creature blow against a known target: seeded d100, damage, down."""
    if world.combat_roll(100) > hit_chance:
        return [Reply("channel", loc, vocab.ATTACK_MISS.format(attacker=monster.name, target=target.name))]
    target.hp = max(0, target.hp - monster.damage)
    replies = [Reply("channel", loc, vocab.ATTACK_HIT.format(
        attacker=monster.name, target=target.name, damage=monster.damage))]
    if not target.alive:
        replies.append(Reply("channel", loc, vocab.PLAYER_DOWN.format(name=target.name)))
    return replies


def attempt_flee(world: WorldState, node: str, char: Character,
                 now: float) -> tuple[bool, list[Reply]]:
    """`ir` while in a fight is an escape attempt (Marco's design): only on
    your turn, and the try consumes it, succeed or fail. The roll is the
    stealth opposition reused — slipping out past the sharpest watcher:
    caught if roll <= 50 + max live-creature perception - your SIG.

    Returns (fled, replies); on success the caller performs the move."""
    combat = world.combats[char.location]
    if combat.order[combat.current] != node:
        return False, [Reply("dm", node, vocab.NOT_YOUR_TURN)]
    watchers = [m.perception for m in _combat_monsters(world, combat).values() if m.alive]
    if stealth.noticed(world, char, max(watchers, default=0)):
        replies = [Reply("channel", combat.location, vocab.FLEE_FAIL.format(name=char.name))]
        return False, replies + advance(world, combat, now)
    fled = [Reply("channel", combat.location, vocab.FLEE_OK.format(name=char.name))]
    return True, fled + leave_fight(world, combat, node, now)


def pounce(world: WorldState, node: str, char: Character, monster_id: str,
           now: float) -> list[Reply]:
    """A creature whose `on_noticing` is "attack" caught a sneaker: the
    reverse ambush. The discovery broadcast already went out (sneak_in);
    here the mechanics land — the fight starts (or is joined) and the
    pouncer takes its free surprise strike, symmetric with the hidden
    player's opening blow. Stances don't shift the strike: a pounce is
    reflex, not faction politics."""
    inst = world.instance_for(char)
    monster = inst.monsters.get(monster_id) if inst else None
    if monster is None or not monster.alive:
        return []
    loc = char.location
    combat = world.combats.get(loc)
    if combat is not None and combat.adventure != char.adventure:
        combat = None      # a room-id collision: that fight is another bundle's
    if combat is None:
        # The ambush-drafting rule mirrored: the pounce wakes only the
        # pouncer; other creatures join when someone attacks them.
        combat = _start_combat(world, loc, node, char.adventure,
                               only_monster=monster.id)
        replies = _monster_strike(world, monster, char, loc, monster.hit_chance)
        # The free strike was the pouncer's opening: the round proceeds from
        # its slot, so it doesn't act twice back-to-back.
        combat.current = combat.order.index(monster.id)
        replies += advance(world, combat, now)
        return replies
    _enlist(combat, node)
    _enlist(combat, monster.id)
    replies = _monster_strike(world, monster, char, loc, monster.hit_chance)
    if not _live_players(world, combat):
        replies += _end_combat(world, combat, victory=False)
    return replies


# --- helpers -----------------------------------------------------------

def _enlist(combat: CombatState, cid: str) -> None:
    """Put a combatant in the fight at the back of the order, once."""
    if cid not in combat.order:
        combat.order.append(cid)


def _is_dead(world: WorldState, combat: CombatState, cid: str) -> bool:
    """Whether a combatant can no longer act (dead monster, or a dead/gone player)."""
    monsters = _combat_monsters(world, combat)
    if cid in monsters:
        return not monsters[cid].alive
    return not _can_act(world, cid)


def _can_act(world: WorldState, cid: str) -> bool:
    """A live player still in the fight (the single 'live combatant' predicate)."""
    char = world.characters.get(cid)
    return char is not None and char.alive


def _live_monsters(world: WorldState, combat: CombatState) -> bool:
    """Any creature of this fight still standing (victory check)."""
    monsters = _combat_monsters(world, combat)
    return any(cid in monsters and monsters[cid].alive for cid in combat.order)


def _live_players(world: WorldState, combat: CombatState) -> bool:
    """Any player of this fight still able to act (defeat check)."""
    return any(_can_act(world, cid) for cid in combat.order)


