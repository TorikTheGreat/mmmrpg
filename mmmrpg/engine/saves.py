"""Save files: snapshot the runtime state, restore it, keep it on disk.

Same pattern as the transport: the game logic never talks to storage — it
works on a `WorldState` in memory, a `SaveBackend` loads at boot and saves
after each transition (host/session.py drives both). Only *runtime* is
persisted (characters, running adventures, pending flows, stock, combats,
seeds); content is reloaded from the TOML files, and the save references it
by id. That is what makes a save a portable file: bundle + save travel
together, and `restore` validates one against the other so games from
different campaigns can never mix.

Restoring is strict: a save naming a different campaign, or referencing
content that no longer exists, raises `SaveError` naming the exact reference
(errors.SaveError says why loud beats silent here).

Turn deadlines are wall-clock and are NOT persisted: by the time a crashed
node restarts they have long expired, and expiring a player's turn because
the *node* died punishes the wrong party. The host calls `combat.rearm`
after restoring, which gives the current turn a fresh deadline and
re-announces it on the channel.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import reserved_flags
from .errors import SaveError
from .loader import Content
from .model import MONSTER_NOTICINGS, STATS, Campaign
from .state import (
    CREATION_STAGES, DIALOGUE_KINDS, DIALOGUE_MODES, DIALOGUE_NPC, DIALOGUE_PARLEY,
    PENDING_CREATION, STAGE_CHOOSE_ORIGIN, STAGE_DESCRIBE, STAGE_STEP, AdventureInstance, Character,
    CombatState, MonsterInstance, PendingCreation, PendingDialogue, QuestProgress,
    RosterEntry, SecretChannelState, WorldState, initial_stock, valid_effect,
)

# Bump on breaking layout changes, so old saves can be migrated (`_migrate`).
# 1 -> 2: pending entries carry a `kind` discriminator, roster entries became
# {home, door} objects, `dialogue_counter` joined the counters, and the world
# gained `world_flags` plus per-character `quests` (objective named by id).
# 2 -> 3 (stealth, 2026-07-24): characters carry stealth/perception/initiative
# plus sneaking/noticed_by, monsters carry perception/initiative, and the world
# gained `stealth_counter`. Everything defaults to 0/hidden-nothing — a
# pre-stealth character is untrained, and a mid-save monster only picks up
# its content stats when it respawns.
# 3 -> 4: monsters carry `on_noticing` (their reaction to catching a sneaker,
# Marco's design). Migrated to "shout" — the pre-existing behavior.
# 4 -> 5 (2026-09-27): the flag names the engine reserves became English
# (`vencio.` -> `defeated.`, `visto_por.` -> `seen_by.`, ... see
# engine/reserved_flags.py): renamed on characters and in pending creations.
# 5 -> 6 (2026-09-30, items as a general mechanic): `shop_stock` is per shop
# ({shop id: {item id: n}}) — a format-5 save had ONE shop and no shop ids,
# so its flat stock is filed under LEGACY_STOCK and resolved at restore,
# item by item, to the one shop that sells it with a limited stock (loud if
# none or several do); monsters carry `loot_items` (migrated to [] — like the
# stealth stats, a mid-save creature picks its content up when it respawns).
SAVE_FORMAT = 6

# Where `_migrate` files a format-5 save's single-shop stock until `restore`
# knows the content's shops. Not a valid shop id: content ids are TOML keys
# typed by a person, and this one can't collide by accident.
LEGACY_STOCK = "<format-5 shop>"


# --- snapshot: WorldState -> plain dict --------------------------------

def snapshot(world: WorldState) -> dict:
    """The serializable half of a `WorldState`, as JSON-ready plain data.

    Everything here is either instance data or a seed/counter; anything
    derivable from content is referenced by id. Sets become sorted lists so
    two snapshots of the same state are byte-identical (handy for tests and
    for diffing a save by eye).
    """
    return {
        "save_format": SAVE_FORMAT,
        "campaign": world.campaign.id,
        "world_flags": sorted(world.flags),
        "founded": list(world.founded),
        "world_seed": world.world_seed,
        "seed_counter": world.seed_counter,
        "combat_counter": world.combat_counter,
        "dialogue_counter": world.dialogue_counter,
        "raid_counter": world.raid_counter,
        "stealth_counter": world.stealth_counter,
        "max_running": world.max_running,
        "characters": {node: _character_data(c, world) for node, c in world.characters.items()},
        "pending": {node: _pending_data(p) for node, p in world.pending.items()},
        "running": {aid: _instance_data(inst) for aid, inst in world.running.items()},
        "shop_stock": {sid: dict(sorted(stock.items()))
                       for sid, stock in sorted(world.shop_stock.items())},
        "combats": {loc: _combat_data(c) for loc, c in world.combats.items()},
        "secrets": {cid: {"psk": s.psk, "holders": sorted(s.holders)}
                    for cid, s in world.secrets.items()},
    }


def _character_data(c: Character, world: WorldState) -> dict:
    return {
        "name": c.name, "origin": c.origin, "description": c.description,
        "backstory": list(c.backstory),
        "max_hp": c.max_hp, "hp": c.hp, "gold": c.gold,
        "attack": c.attack, "hit_chance": c.hit_chance,
        "stealth": c.stealth, "perception": c.perception, "initiative": c.initiative,
        "location": c.location, "inventory": list(c.inventory),
        "equipped": dict(sorted(c.equipped.items())),
        "sneaking": c.sneaking, "noticed_by": sorted(c.noticed_by),
        "creation_seed": c.creation_seed, "adventure": c.adventure,
        "flags": sorted(c.flags),
        "faction": c.faction,
        # Progress names the objective by ID, not index: inserting an
        # objective into a quest between sessions must not silently shift
        # every mid-quest character onto a different goal.
        "quests": {qid: {"objective": _objective_id(world, qid, p), "done": p.done}
                   for qid, p in c.quests.items()},
    }


def _objective_id(world: WorldState, quest_id: str, p: QuestProgress) -> str:
    quest = world.quests.get(quest_id)
    if p.done or quest is None or not 0 <= p.objective < len(quest.objectives):
        return ""                       # finished: past the last objective
    return quest.objectives[p.objective].id


def _pending_data(p: PendingCreation | PendingDialogue) -> dict:
    # `kind` discriminates the two pending shapes; restore refuses a save
    # without it rather than guess.
    if isinstance(p, PendingDialogue):
        return {"kind": p.kind, "source": p.source, "step": p.step,
                "shown": list(p.shown), "location": p.location, "mode": p.mode}
    return {
        "kind": PENDING_CREATION,
        "name": p.name, "seed": p.seed, "stage": p.stage,
        "description": p.description, "origin": p.origin, "step": p.step,
        "shown": list(p.shown), "effects": list(p.effects),
        "backstory": list(p.backstory), "flags": list(p.flags), "items": list(p.items),
        "world_flags": list(p.world_flags), "quest_ids": list(p.quest_ids),
        "channel_ids": list(p.channel_ids), "faction": p.faction,
    }


def _instance_data(inst: AdventureInstance) -> dict:
    return {
        "current_chapter": inst.current_chapter,
        "monsters": {mid: _monster_data(m) for mid, m in inst.monsters.items()},
        "flags": sorted(inst.flags),
        "roster": {node: {"home": e.home, "door": e.door} for node, e in inst.roster.items()},
    }


def _monster_data(m: MonsterInstance) -> dict:
    return {"id": m.id, "name": m.name, "hp": m.hp, "location": m.location,
            "damage": m.damage, "hit_chance": m.hit_chance, "loot_gold": m.loot_gold,
            "perception": m.perception, "initiative": m.initiative,
            "on_noticing": m.on_noticing, "loot_items": list(m.loot_items)}


def _combat_data(c: CombatState) -> dict:
    # deadline/reminders are wall-clock state and deliberately absent:
    # `combat.rearm` rebuilds them against the clock of the *new* process.
    return {"location": c.location, "order": list(c.order), "current": c.current,
            "adventure": c.adventure}


# --- restore: dict + content -> WorldState -----------------------------

def restore(data: dict, content: Content) -> WorldState:
    """Rebuild a `WorldState` from a snapshot, validating it against content.

    `content` is the freshly (re)loaded bundle — the save only holds
    references into it. Raises `SaveError` on the first reference that no
    longer resolves — including shape corruption (a list where an object
    should be): every failure a hand-edited save can cause must come out as a
    SaveError the host renders as "fix or remove", never a raw traceback.
    """
    try:
        return _restore(data, content)
    except SaveError:
        raise
    except (TypeError, AttributeError, ValueError, KeyError) as e:
        # A container of the wrong JSON type ("shown": 12, "roster": []) fails
        # inside a coercion loop before any per-field check can name it.
        raise SaveError(f"save is malformed: {type(e).__name__}: {e}")


def _restore(data: dict, content: Content) -> WorldState:
    """The restore body. Rebuild order is load-bearing: running adventures
    first (characters validate their rooms and roster against them), then
    characters, then pending flows and combats (both reference characters).
    """
    # Only a save that went through the 5->6 step may carry LEGACY_STOCK.
    migrated = data.get("save_format") != SAVE_FORMAT
    fmt = _migrate(data)
    if fmt != SAVE_FORMAT:
        raise SaveError(f"save format {fmt!r} not supported (expected {SAVE_FORMAT})")
    campaign = content.campaign
    saved_campaign = data.get("campaign")
    if saved_campaign != campaign.id:
        raise SaveError(f"save belongs to campaign '{saved_campaign}', "
                        f"but the loaded content is '{campaign.id}'")

    world = WorldState(
        campaign=campaign, origins=content.origins, adventures=content.adventures,
        bestiary=content.bestiary, npcs=content.npcs, quests=content.quests,
        factions=content.factions,
        flags=set(_str_list(data, "world_flags", "save")),
        founded=_founded(data, campaign),
        world_seed=_require_int(data, "world_seed", "save"),
        seed_counter=_require_int(data, "seed_counter", "save"),
        combat_counter=_require_int(data, "combat_counter", "save"),
        dialogue_counter=_require_int(data, "dialogue_counter", "save"),
        # Optional: the raid stream arrived without a format bump, so a
        # format-2 save may lack it. stealth_counter is added by `_migrate`.
        raid_counter=_strict_int(data.get("raid_counter", 0), "save field 'raid_counter'"),
        stealth_counter=_require_int(data, "stealth_counter", "save"),
        max_running=_require_int(data, "max_running", "save"),
    )
    world.shop_stock = _shop_stock(data, campaign, migrated=migrated,
                                   notes=world.restore_notes)
    for aid, raw in data.get("running", {}).items():
        world.running[aid] = _restore_instance(aid, raw, world)
    for node, raw in data.get("characters", {}).items():
        world.characters[node] = _restore_character(node, raw, world)
    for node, raw in data.get("pending", {}).items():
        if raw.get("kind") not in DIALOGUE_KINDS:
            world.pending[node] = _restore_pending(node, raw, world)
            continue
        # A conversation half-way is the one thing a restore may let go
        # (Marco, 2026-09-25): content edited mid-talk — an option added, a
        # step renamed — must not keep the whole game from booting, and
        # redoing it costs one `hablar`. Everything that has value (items,
        # quests, gold, places) stays strictly validated.
        try:
            world.pending[node] = _restore_pending(node, raw, world)
        except SaveError as e:
            world.restore_notes.append(f"closed a stale conversation: {e}")
    for loc, raw in data.get("combats", {}).items():
        world.combats[loc] = _restore_combat(loc, raw, world)
    _restore_secrets(data, world)
    _fill_new_stock(world)
    return world


def _restore_secrets(data: dict, world: WorldState) -> None:
    """The keyed channels' live state. The key itself is opaque data — only
    the reference and the shape are checked. Holders may name nodes with no
    character (died, re-rolled): the key was delivered to the NODE and cannot
    be un-delivered."""
    campaign = world.campaign
    for cid, raw in data.get("secrets", {}).items():
        if cid not in campaign.secret_channels and cid not in campaign.settlements:
            raise SaveError(f"keyed channel '{cid}' is not in the loaded content")
        psk = raw.get("psk") if isinstance(raw, dict) else None
        if not isinstance(psk, str):
            raise SaveError(f"secret channel '{cid}': psk must be a string, "
                            f"got {psk!r}")
        holders = set(_str_list(raw, "holders", f"secret channel '{cid}'"))
        if holders and not psk:
            # grant() mints before adding the first holder, so this state is
            # impossible live — and restoring it would hand players a blank
            # key and make rotation silently no-op on the `not psk` guard.
            raise SaveError(f"secret channel '{cid}': has holders but no psk")
        world.secrets[cid] = SecretChannelState(psk=psk, holders=holders)


def _fill_new_stock(world: WorldState) -> None:
    """Content may have grown since the save: a shop, or an item added to
    one, has no stock entry yet (absence means "did not exist then", not
    "sold out"), so it starts at its content default — the save only
    overrides what it knew."""
    for shop in world.campaign.shops.values():
        for item, n in initial_stock(shop).items():
            world.shop_stock.setdefault(shop.id, {}).setdefault(item, n)


def _migrate(data: dict) -> object:
    """Upgrade an older save dict in place, one format step at a time.

    Returns the resulting format tag (whatever it is — the caller still
    rejects anything that isn't current, so an unknown or future format
    fails with the same clear error as before)."""
    if data.get("save_format") == 2:                       # 2 -> 3: stealth
        data.setdefault("stealth_counter", 0)
        for c in data.get("characters", {}).values():
            for stat in ("stealth", "perception", "initiative"):
                c.setdefault(stat, 0)
            c.setdefault("sneaking", False)
            c.setdefault("noticed_by", [])
        for inst in data.get("running", {}).values():
            for m in inst.get("monsters", {}).values():
                m.setdefault("perception", 0)
                m.setdefault("initiative", 0)
        data["save_format"] = 3
    if data.get("save_format") == 3:                       # 3 -> 4: on_noticing
        for inst in data.get("running", {}).values():
            for m in inst.get("monsters", {}).values():
                m.setdefault("on_noticing", "shout")
        data["save_format"] = 4
    if data.get("save_format") == 4:                       # 4 -> 5: English flag names
        def renamed(flag: str) -> str:
            for old, new in reserved_flags.LEGACY_PREFIXES.items():
                if flag.startswith(old):
                    return new + flag[len(old):]
            return flag
        holders = list(data.get("characters", {}).values()) + [
            p for p in data.get("pending", {}).values() if p.get("kind") == PENDING_CREATION]
        for holder in holders:
            if isinstance(holder.get("flags"), list):
                holder["flags"] = [renamed(f) for f in holder["flags"]]
        data["save_format"] = 5
    if data.get("save_format") == 5:                       # 5 -> 6: general items
        old = data.get("shop_stock", {})
        data["shop_stock"] = {LEGACY_STOCK: old} if old else {}
        for inst in data.get("running", {}).values():
            for m in inst.get("monsters", {}).values():
                m.setdefault("loot_items", [])
        data["save_format"] = 6
    return data.get("save_format")


def _restore_character(node: str, raw: dict, world: WorldState) -> Character:
    """One character back from the save, every reference resolved: their
    room, their items and equipment, quests and faction."""
    ctx = f"character '{node}'"
    char = Character(
        name=_require_str(raw, "name", ctx), origin=raw.get("origin", ""),
        description=raw.get("description", ""), backstory=_str_list(raw, "backstory", ctx),
        max_hp=_require_int(raw, "max_hp", ctx), hp=_require_int(raw, "hp", ctx),
        gold=_require_int(raw, "gold", ctx), attack=_require_int(raw, "attack", ctx),
        hit_chance=_require_int(raw, "hit_chance", ctx),
        stealth=_require_int(raw, "stealth", ctx), perception=_require_int(raw, "perception", ctx),
        initiative=_require_int(raw, "initiative", ctx),
        location=_require_str(raw, "location", ctx), inventory=_str_list(raw, "inventory", ctx),
        creation_seed=_require_int(raw, "creation_seed", ctx), adventure=raw.get("adventure", ""),
        flags=set(_str_list(raw, "flags", ctx)),
        faction=str(raw.get("faction", "")),
    )
    _restore_stealth(char, raw, ctx)
    if char.faction and char.faction not in world.factions:
        raise SaveError(f"{ctx}: faction '{char.faction}' is not in the loaded content")
    if char.origin and char.origin not in world.origins:
        raise SaveError(f"{ctx}: origin '{char.origin}' is not in the loaded content")
    _check_room(node, char, world, ctx)
    _check_items(char.inventory, world.campaign, f"{ctx} inventory")
    _restore_equipment(char, raw, world, ctx)
    _restore_quests(char, raw, world, ctx)
    return char


def _restore_stealth(char: Character, raw: dict, ctx: str) -> None:
    sneaking = raw.get("sneaking", False)
    if not isinstance(sneaking, bool):
        raise SaveError(f"{ctx}: field 'sneaking' must be true/false, got {sneaking!r}")
    char.sneaking = sneaking
    char.noticed_by = set(_str_list(raw, "noticed_by", ctx))
    if char.noticed_by and not char.sneaking:
        # reveal() always clears both together; a save that disagrees is corrupt.
        raise SaveError(f"{ctx}: has noticed_by but is not sneaking")


def _check_room(node: str, char: Character, world: WorldState, ctx: str) -> None:
    """The character's room exists where they are: the world, or — inside an
    adventure they are on the roster of — a room of that adventure."""
    if char.adventure:
        inst = world.running.get(char.adventure)
        if inst is None:
            raise SaveError(f"{ctx}: is inside adventure '{char.adventure}', "
                            f"which the save does not have running")
        if node not in inst.roster:
            raise SaveError(f"{ctx}: is inside adventure '{char.adventure}' "
                            f"but is not on its roster")
        # A live member stands in the current chapter; a dead one may be
        # stranded in an earlier chapter's room — transitions only relocate
        # the living — so the dead validate against the whole adventure.
        rooms = inst.locations() if char.alive else list(inst.adventure.locations)
    else:
        rooms = world.world_locations
    if char.location and char.location not in rooms:
        raise SaveError(f"{ctx}: location '{char.location}' does not exist "
                        f"(known here: {sorted(rooms)})")


def _restore_equipment(char: Character, raw: dict, world: WorldState, ctx: str) -> None:
    # Optional (saves before 2026-09-24 had no equipment): absent = nothing on.
    equipped = raw.get("equipped", {})
    if not isinstance(equipped, dict):
        raise SaveError(f"{ctx}: field 'equipped' must be a table, got {equipped!r}")
    catalog = world.campaign.items
    for slot, item in equipped.items():
        if slot not in world.campaign.equipment_slots:
            raise SaveError(f"{ctx}: wears '{item}' in slot '{slot}', which the campaign "
                            f"does not declare ({world.campaign.equipment_slots})")
        if item not in char.inventory:
            raise SaveError(f"{ctx}: equips '{item}', which it does not carry")
        if catalog[item].slot != slot:
            raise SaveError(f"{ctx}: '{item}' is not worn in slot '{slot}'")
    char.equipped = {str(k): str(v) for k, v in equipped.items()}


def _restore_quests(char: Character, raw: dict, world: WorldState, ctx: str) -> None:
    for qid, raw_p in raw.get("quests", {}).items():
        quest = world.quests.get(qid)
        if quest is None:
            raise SaveError(f"{ctx}: quest '{qid}' is not in the loaded content")
        done = raw_p.get("done", False)
        if not isinstance(done, bool):
            # bool(...) would silently turn "false" (a truthy string) into a
            # completed quest — the same paranoia as _strict_int, for the same reason.
            raise SaveError(f"{ctx}: quest '{qid}' field 'done' must be true/false, "
                            f"got {done!r}")
        if done:
            char.quests[qid] = QuestProgress(objective=len(quest.objectives), done=True)
            continue
        # An unfinished quest names its current objective by id; resolving it
        # against the (possibly edited) content is what makes drift loud.
        oid = _require_str(raw_p, "objective", f"{ctx} quest '{qid}'")
        ids = [o.id for o in quest.objectives]
        if oid not in ids:
            raise SaveError(f"{ctx}: quest '{qid}' is on objective '{oid}', which is "
                            f"no longer one of its objectives {ids}")
        char.quests[qid] = QuestProgress(objective=ids.index(oid), done=False)


def _restore_pending(node: str, raw: dict,
                     world: WorldState) -> PendingCreation | PendingDialogue:
    kind = raw.get("kind")
    if kind in DIALOGUE_KINDS:
        return _restore_dialogue(node, kind, raw, world)
    if kind != PENDING_CREATION:
        raise SaveError(f"pending '{node}': unknown kind {kind!r}")
    ctx = f"pending creation '{node}'"
    p = PendingCreation(
        name=_require_str(raw, "name", ctx), seed=_require_int(raw, "seed", ctx),
        stage=raw.get("stage", STAGE_CHOOSE_ORIGIN), description=raw.get("description", ""),
        origin=raw.get("origin"), step=raw.get("step"),
        shown=[_strict_int(i, f"{ctx} shown") for i in raw.get("shown", [])],
        effects=[dict(e) for e in raw.get("effects", [])],
        backstory=_str_list(raw, "backstory", ctx),
        flags=_str_list(raw, "flags", ctx),
        items=_str_list(raw, "items", ctx),
        world_flags=_str_list(raw, "world_flags", ctx),
        quest_ids=_str_list(raw, "quest_ids", ctx),
        channel_ids=_str_list(raw, "channel_ids", ctx),
        faction=str(raw.get("faction", "")),
    )
    for qid in p.quest_ids:
        if qid not in world.quests:
            raise SaveError(f"{ctx}: pending quest '{qid}' is not in the loaded content")
    for cid in p.channel_ids:
        if cid not in world.campaign.secret_channels:
            raise SaveError(f"{ctx}: pending channel '{cid}' is not in the loaded content")
    if p.faction and p.faction not in world.factions:
        raise SaveError(f"{ctx}: pending faction '{p.faction}' is not in the loaded content")
    if p.stage not in CREATION_STAGES:
        raise SaveError(f"{ctx}: unknown stage '{p.stage}'")
    # Past choose_origin, an origin (and, mid-walk, a step) must exist: the
    # flow would otherwise KeyError on the player's very next DM — and since
    # the save still holds the bad pending, crash the node again on relaunch.
    if p.stage in (STAGE_STEP, STAGE_DESCRIBE) and p.origin is None:
        raise SaveError(f"{ctx}: stage '{p.stage}' but no origin chosen")
    if p.stage == STAGE_STEP and p.step is None:
        raise SaveError(f"{ctx}: stage 'step' but no current step")
    if p.origin is not None:
        origin = world.origins.get(p.origin)
        if origin is None:
            raise SaveError(f"{ctx}: origin '{p.origin}' is not in the loaded content")
        if p.step is not None and p.step not in origin.graph.steps:
            raise SaveError(f"{ctx}: step '{p.step}' is not in origin '{p.origin}'")
        if p.stage == STAGE_STEP:
            # The player's next answer indexes options via `shown`; unchecked,
            # a corrupt save turns their "1" into an IndexError that kills the
            # node — and again on every relaunch. Empty `shown` is just as bad:
            # an unanswerable prompt with no escape (creation keeps every DM).
            _check_shown(p.shown, len(origin.graph.steps[p.step].options), ctx)
    _check_items(p.items, world.campaign, f"{ctx} pending items")
    for effects in p.effects:
        for stat, expr in effects.items():
            if stat not in STATS:
                raise SaveError(f"{ctx}: effect on unknown stat '{stat}' "
                                f"(valid: {list(STATS)})")
            if not isinstance(expr, str):
                raise SaveError(f"{ctx}: effect '{stat}={expr!r}' must be a string "
                                f"(use \"+2\", \"-1\", \"+1d4\")")
            if not valid_effect(expr):
                raise SaveError(f"{ctx}: malformed effect '{stat}={expr}'")
    return p


def _restore_dialogue(node: str, kind: str, raw: dict, world: WorldState) -> PendingDialogue:
    ctx = f"pending dialogue '{node}'"
    p = PendingDialogue(
        kind=kind, source=_require_str(raw, "source", ctx), step=_require_str(raw, "step", ctx),
        shown=[_strict_int(i, f"{ctx} shown") for i in raw.get("shown", [])],
        location=raw.get("location", ""), mode=raw.get("mode", ""),
    )
    if p.mode not in DIALOGUE_MODES:
        modes = ", ".join(repr(m) for m in DIALOGUE_MODES[:-1])
        raise SaveError(f"{ctx}: mode must be {modes} or {DIALOGUE_MODES[-1]!r}, "
                        f"got {p.mode!r}")
    if kind == DIALOGUE_NPC:
        npc = world.npcs.get(p.source)
        if npc is None:
            raise SaveError(f"{ctx}: npc '{p.source}' is not in the loaded content")
        graph = npc.dialogue
    elif kind == DIALOGUE_PARLEY:
        inst = world.instance_with_parley(p.source)
        if inst is None:
            raise SaveError(f"{ctx}: no running adventure has a parley with '{p.source}'")
        graph = inst.adventure.parleys[p.source]
    else:
        adventure = world.adventures.get(p.source)
        if adventure is None or adventure.prologue is None:
            raise SaveError(f"{ctx}: adventure '{p.source}' has no prologue "
                            f"in the loaded content")
        graph = adventure.prologue
    if p.step not in graph.steps:
        raise SaveError(f"{ctx}: step '{p.step}' is not in the dialogue of '{p.source}'")
    _check_shown(p.shown, len(graph.steps[p.step].options), ctx)
    return p


def _check_shown(shown: list, count: int, ctx: str) -> None:
    """A pending flow's shown-option indices must be answerable and in range."""
    if not shown:
        raise SaveError(f"{ctx}: no shown options — the player could never answer")
    for i in shown:
        if not 0 <= i < count:
            raise SaveError(f"{ctx}: shown option index {i} is outside the step's "
                            f"{count} options")


def _restore_instance(aid: str, raw: dict, world: WorldState) -> AdventureInstance:
    ctx = f"running adventure '{aid}'"
    adventure = world.adventures.get(aid)
    if adventure is None:
        raise SaveError(f"{ctx}: not in the loaded content "
                        f"(available: {sorted(world.adventures)})")
    chapter = _require_str(raw, "current_chapter", ctx)
    if chapter not in adventure.chapters:
        raise SaveError(f"{ctx}: chapter '{chapter}' is not in the adventure "
                        f"(available: {sorted(adventure.chapters)})")
    roster: dict[str, RosterEntry] = {}
    for n, e in raw.get("roster", {}).items():
        if not isinstance(e, dict):
            raise SaveError(f"{ctx}: roster entry for '{n}' must be an object "
                            f"with home/door, got {e!r}")
        roster[str(n)] = RosterEntry(home=str(e.get("home", "")), door=str(e.get("door", "")))
    inst = AdventureInstance(
        adventure=adventure, current_chapter=chapter,
        flags=set(_str_list(raw, "flags", ctx)),
        roster=roster,
    )
    rooms = set(inst.locations())
    for mid, m in raw.get("monsters", {}).items():
        mctx = f"{ctx} monster '{mid}'"
        monster = MonsterInstance(
            id=mid, name=_require_str(m, "name", mctx), hp=_require_int(m, "hp", mctx),
            location=_require_str(m, "location", mctx), damage=_require_int(m, "damage", mctx),
            hit_chance=_require_int(m, "hit_chance", mctx), loot_gold=_require_int(m, "loot_gold", mctx),
            perception=_require_int(m, "perception", mctx), initiative=_require_int(m, "initiative", mctx),
            on_noticing=_noticing_value(m, mctx),
            loot_items=_str_list(m, "loot_items", mctx))
        _check_items(monster.loot_items, world.campaign, f"{mctx} loot_items")
        if monster.location not in rooms:
            raise SaveError(f"{mctx}: stands in '{monster.location}', not a room of "
                            f"chapter '{chapter}' ({sorted(rooms)})")
        inst.monsters[mid] = monster
    for node, entry in inst.roster.items():
        if entry.home and entry.home not in world.campaign.world.locations:
            raise SaveError(f"{ctx}: roster sends '{node}' home to '{entry.home}', "
                            f"which is not a world room")
    return inst


def _noticing_value(raw: dict, ctx: str) -> str:
    """The persisted on_noticing reaction, validated against the same enum the
    loader enforces — a corrupt value would make sneak_in silently treat the
    creature as neither quiet, shout nor attack."""
    value = raw.get("on_noticing")
    if value not in MONSTER_NOTICINGS:
        raise SaveError(f"{ctx}: on_noticing must be {'/'.join(MONSTER_NOTICINGS)}, "
                        f"got {value!r}")
    return value


def _restore_combat(loc: str, raw: dict, world: WorldState) -> CombatState:
    ctx = f"combat at '{loc}'"
    combat = CombatState(
        location=_require_str(raw, "location", ctx), order=_str_list(raw, "order", ctx),
        current=_require_int(raw, "current", ctx), adventure=raw.get("adventure", ""),
    )
    if combat.location != loc:
        # Everything looks a fight up by its dict key; a mismatch would make it
        # unreachable to commands yet still ticked — an immortal combat.
        raise SaveError(f"{ctx}: is filed under '{loc}' but says its location "
                        f"is '{combat.location}'")
    inst = world.running.get(combat.adventure)
    if inst is None:
        raise SaveError(f"{ctx}: belongs to adventure '{combat.adventure}', "
                        f"which the save does not have running")
    if combat.location not in inst.locations():
        raise SaveError(f"{ctx}: room '{combat.location}' is not active in "
                        f"chapter '{inst.current_chapter}'")
    if not combat.order:
        raise SaveError(f"{ctx}: has an empty turn order")
    if not 0 <= combat.current < len(combat.order):
        raise SaveError(f"{ctx}: turn index {combat.current} is outside its "
                        f"order of {len(combat.order)}")
    for cid in combat.order:
        if cid not in world.characters and cid not in inst.monsters:
            raise SaveError(f"{ctx}: combatant '{cid}' is neither a character "
                            f"nor one of the adventure's creatures")
        char = world.characters.get(cid)
        if char is not None and char.sneaking:
            # Hidden <=> out of every order (engine/stealth.py): a sneaking
            # combatant would be publicly named by the next turn announcement.
            raise SaveError(f"{ctx}: combatant '{cid}' is sneaking — a hidden "
                            f"character cannot be in a turn order")
    return combat


def _founded(data: dict, campaign: Campaign) -> list[str]:
    """The founded-settlements list, order preserved (order IS the physical
    slot assignment, so shuffling it would silently remap radios)."""
    founded = _str_list(data, "founded", "save")
    for stid in founded:
        if stid not in campaign.settlements:
            raise SaveError(f"founded settlement '{stid}' is not in the loaded content")
    if len(set(founded)) != len(founded):
        raise SaveError("the founded list repeats a settlement")
    return founded


def _check_items(items: list[str], campaign: Campaign, ctx: str) -> None:
    """Every item id a save holds is in the content's registry."""
    known = campaign.item_ids()
    for item in items:
        if item not in known:
            raise SaveError(f"{ctx}: item '{item}' is not in the loaded content's items/")


def _shop_stock(data: dict, campaign: Campaign, *, migrated: bool,
                notes: list[str]) -> dict[str, dict[str, int]]:
    """The shops' live stock, every shop and item resolved against content.

    A migrated format-5 save names no shop (LEGACY_STOCK): each of its items
    goes to the one shop that sells it with a limited stock — the only
    place a count means anything. None or several such shops is refused:
    guessing would silently restock or empty the wrong shelf. A count for
    what its shop no longer sells with a limited stock (content changed)
    means nothing any more: it is dropped, and said in `notes`."""
    raw = data.get("shop_stock", {})
    if not isinstance(raw, dict):
        raise SaveError(f"shop_stock must be a table, got {raw!r}")
    out: dict[str, dict[str, int]] = {}
    for sid, stock in raw.items():
        if not isinstance(stock, dict):
            raise SaveError(f"shop_stock['{sid}'] must be a table, got {stock!r}")
        if sid == LEGACY_STOCK and not migrated:
            raise SaveError(f"shop_stock: '{LEGACY_STOCK}' is only the format-5 migration's "
                            f"placeholder — a format-{SAVE_FORMAT} save names each shop")
        for item, n in stock.items():
            count = _strict_int(n, f"shop_stock['{sid}']['{item}']")
            if count < 0:
                raise SaveError(f"shop_stock['{sid}']['{item}']: a stock can't be "
                                f"negative, got {count}")
            _check_items([item], campaign, f"shop_stock['{sid}']")
            shop_id = _legacy_shop(item, campaign) if sid == LEGACY_STOCK else sid
            if shop_id not in campaign.shops:
                raise SaveError(f"shop_stock: shop '{shop_id}' is not in the loaded content")
            offer = campaign.shops[shop_id].selling().get(item)
            if offer is None or offer.stock is None:
                notes.append(f"dropped the stock of '{item}' in shop '{shop_id}' "
                             f"({count}): it no longer sells it with a limited stock")
                continue
            out.setdefault(shop_id, {})[item] = count
    return out


def _legacy_shop(item: str, campaign: Campaign) -> str:
    """The shop a format-5 stock count of `item` belongs to."""
    shops = [s.id for s in campaign.shops.values()
             if (o := s.selling().get(item)) is not None and o.stock is not None]
    if not shops:
        # Nowhere it could belong: the count is meaningless, not misfiled.
        raise SaveError(f"shop_stock: the old save counts '{item}' in its one shop, but "
                        f"0 shops of the loaded content sell it with a limited stock — "
                        f"delete \"{item}\" from the save's shop_stock by hand")
    if len(shops) > 1:
        raise SaveError(f"shop_stock: the old save counts '{item}' in its one shop, but "
                        f"{len(shops)} shops of the loaded content sell it with a limited "
                        f"stock ({shops}) — fix shop_stock by hand: "
                        f"{{\"<shop id>\": {{\"{item}\": n}}}}")
    return shops[0]


# --- typed extraction helpers ------------------------------------------
# Strict on purpose, unlike the loader's (engine/loader/fields.py), which
# coerces: content is typed by a person in TOML, a save is written by the
# engine — a save value of the wrong type is corruption, not a slip.

def _require_str(d: dict, key: str, ctx: str) -> str:
    if key not in d:
        raise SaveError(f"{ctx}: missing field '{key}'")
    return str(d[key])


def _require_int(d: dict, key: str, ctx: str) -> int:
    if key not in d:
        raise SaveError(f"{ctx}: missing field '{key}'")
    return _strict_int(d[key], f"{ctx} field '{key}'")


def _strict_int(value, what: str) -> int:
    # bool is an int subclass; a save holding `true` for hp is corrupt, not 1.
    if isinstance(value, bool) or not isinstance(value, int):
        raise SaveError(f"{what} must be an integer, got {value!r}")
    return value


def _str_list(d: dict, key: str, what: str) -> list[str]:
    """`d[key]` as a list of strings ([] when absent), refusing a bare string.

    Iterating `"abc"` yields `'a','b','c'` without an exception, so a corrupt
    save would silently garble a flag set — and flags now gate story edges,
    hooks and quests. Loud beats silent, same as everywhere else here."""
    value = d.get(key, [])
    if not isinstance(value, list):
        raise SaveError(f"{what}: field '{key}' must be a list, got {value!r}")
    return [str(v) for v in value]


# --- storage backends ---------------------------------------------------

class SaveBackend:
    """Where snapshots live. Interface + swappable backend, like `Transport`:
    JSON on disk now, SQLite later, without the game logic noticing."""

    def load(self) -> dict | None:
        """The last saved snapshot, or None if there has never been one."""
        raise NotImplementedError

    def save(self, data: dict) -> None:
        """Persist a snapshot, atomically: a crash mid-save must leave the
        previous save intact, never a half-written file."""
        raise NotImplementedError


class JsonSaveFile(SaveBackend):
    """Atomic JSON snapshot on disk (write to a temp file + `os.replace`).

    A single writer (the DM node) and a small structured state make this
    enough for the alpha — and the file stays readable and hand-editable,
    which the strict `restore` errors count on.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> dict | None:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as e:
            raise SaveError(f"cannot read save {self.path}: {e}")
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise SaveError(f"{self.path} is not valid JSON: {e}")

    def save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())    # a field node dies without warning; make it hit disk
        os.replace(tmp, self.path)
