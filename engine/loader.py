"""Load and validate content (campaign + origins) from TOML.

Rule: validate on load and fail with a readable `ContentError`, instead of
blowing up later. The checks are the ones we were doing by hand: connected
graph, existing ids, well-formed effects.
"""

from __future__ import annotations

import random
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path

from .errors import ContentError
from .delivery import HEADER_RESERVE, PACKET_BUDGET
from . import reserved_flags, vocab
from .interaction import LEAVE_CHOICE, MAX_OPTIONS, option_label
from .quests import completion_text
from .render import item_refs
from .state import roll_effect
from .model import (
    ADVENTURE_FREQUENCIES, EQUIPMENT_SLOTS, STATS, Adventure, Campaign, Chapter,
    CharacterStart, Edge, Encounter, Faction, FactionStance, Interaction, InteractionOption,
    InteractionStep, Location, Monster, Npc, NpcPlacement, Origin, Quest, QuestObjective,
    Raid, RaidRule, RaidStance, SecretChannel, Settlement, Shop, ShopItem, StanceRule,
    World,
)

# Meshtastic caps a channel name at 11 usable bytes; a longer name would be
# silently truncated on the radio, the hash (name+key) would never match, and
# the channel would be undiscoverably dead. Location ids double as channel
# names, so they are held to the same cap.
MAX_CHANNEL_NAME_BYTES = 11

@dataclass
class Content:
    """Everything a campaign directory loads to — the one boot artifact.

    `world_kwargs` feeds `WorldState.new(campaign, origins, **world_kwargs)`
    and `store.restore(...)` alike, so adding a content type (the planned
    item registry) touches this class and its loader call, not every entry
    point in the repo."""
    campaign: Campaign
    origins: dict[str, Origin]
    adventures: dict[str, Adventure]
    bestiary: dict[str, Monster]
    npcs: dict[str, Npc]
    quests: dict[str, Quest]
    factions: dict[str, Faction]

    def world_kwargs(self) -> dict:
        return {"adventures": self.adventures, "bestiary": self.bestiary,
                "npcs": self.npcs, "quests": self.quests, "factions": self.factions}

    def warnings(self) -> list[str]:
        return content_warnings(self.campaign, self.adventures, self.npcs,
                                self.origins, self.quests, self.factions)


def load_content(campaign_path, *, validate: bool = True) -> Content:
    """Load a whole campaign directory (the file plus its sibling folders).

    THE boot sequence — every entry point (host, sim, scripts, tests) calls
    this instead of hand-assembling the seven loaders, so none can drift."""
    campaign_path = Path(campaign_path)
    content = campaign_path.parent
    campaign = load_campaign(campaign_path)
    bestiary = load_bestiary(content / "bestiary")
    adventures = load_adventures(content / "adventures", bestiary)
    origins = load_origins(content / "origins")
    npcs = load_npcs(content / "npcs")
    quests = load_quests(content / "quests")
    factions = load_factions(content / "factions")
    if validate:
        validate_content(campaign, adventures, npcs, origins, quests, factions)
    return Content(campaign=campaign, origins=origins, adventures=adventures,
                   bestiary=bestiary, npcs=npcs, quests=quests, factions=factions)


def _all_interactions(npcs, origins, adventures) -> list:
    """Every interaction graph the content declares, labeled for messages —
    the one list validation and hygiene both walk (a new interaction source,
    e.g. the planned tutorial, is added here once)."""
    out = [(f"npc '{nid}'", n.dialogue) for nid, n in npcs.items()]
    out += [(f"origin '{oid}'", o.graph) for oid, o in origins.items()]
    out += [(f"adventure '{aid}' prologue", a.prologue)
            for aid, a in adventures.items() if a.prologue]
    out += [(f"adventure '{aid}' parley '{mid}'", graph)
            for aid, a in adventures.items() for mid, graph in a.parleys.items()]
    return out


def _valid_expr(expr: str) -> bool:
    """Whether the real parser accepts one effect/dice expression."""
    try:
        roll_effect(expr, random.Random(0))
        return True
    except (ValueError, AttributeError):
        return False


def _check_effects(effects: dict, ctx: str) -> None:
    """Validate an effect block by asking the REAL parser (state.roll_effect)
    — one grammar, one implementation, no validator/runtime drift. The store
    already validates the same way ("the real parser is the validator")."""
    for stat, e in effects.items():
        if stat not in STATS:
            raise ContentError(f"{ctx}: effect on unknown stat '{stat}' "
                               f"(valid: {list(STATS)})")
        if not _valid_expr(str(e)):
            raise ContentError(f"{ctx}: malformed effect '{stat}={e}' "
                               f"(use +2, -1, +1d4)")


# --- helpers -----------------------------------------------------------

def _read_toml(path) -> dict:
    p = Path(path)
    try:
        with p.open("rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        raise ContentError(f"content file not found: {p}")
    except OSError as e:
        raise ContentError(f"cannot read content file {p}: {e}")
    except tomllib.TOMLDecodeError as e:
        raise ContentError(f"{p}: invalid TOML — {e}")


def _require(d: dict, key: str, ctx: str):
    """Return `d[key]`, or raise a ContentError naming the missing field."""
    if key not in d:
        raise ContentError(f"{ctx}: missing required field '{key}'")
    return d[key]


def _as_int(value, key: str, ctx: str) -> int:
    """Coerce a content value to int, or raise a readable ContentError."""
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ContentError(f"{ctx}: field '{key}' must be an integer, got {value!r}")


def _require_int(d: dict, key: str, ctx: str) -> int:
    """Require `key` and coerce its value to int."""
    return _as_int(_require(d, key, ctx), key, ctx)


def _str_list(d: dict, key: str, ctx: str) -> list[str]:
    """`d[key]` as a list of strings ([] when absent).

    A bare string is refused, not iterated: `done_when = "has.espada"` (the
    natural forgot-the-brackets mistake) would otherwise explode into
    per-character conditions — each an unknown verb, each silently false —
    and the field would be dead with no diagnostics anywhere.
    """
    value = d.get(key, [])
    if not isinstance(value, list):
        raise ContentError(f"{ctx}: field '{key}' must be a list, got {value!r}")
    return [str(v) for v in value]


def _load_dir(directory, parse_file: Callable[[Path], dict], what: str) -> dict:
    """Load and merge every `*.toml` in a directory.

    `parse_file` returns the file's contributions as an id-keyed dict (one
    bundle for adventures/origins/NPCs, many creatures for a bestiary file);
    an id appearing twice across files is a content error. One loop for every
    content directory, so they can never drift apart — and the next content
    type (the planned item registry) is a one-liner."""
    d = Path(directory)
    out: dict = {}
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.toml")):
        for iid, item in parse_file(f).items():
            if iid in out:
                raise ContentError(f"duplicate {what} id '{iid}' in {f}")
            out[iid] = item
    return out


def _keyed(item) -> dict:
    """A single loaded bundle as the id-keyed dict `_load_dir` merges."""
    return {item.id: item}


def _reachable(start: str, successors: Callable[[str], list[str]]) -> set[str]:
    """Nodes reachable from `start`; `successors(node)` yields its out-neighbors."""
    seen: set[str] = set()
    frontier = [start]
    while frontier:
        n = frontier.pop()
        if n in seen:
            continue
        seen.add(n)
        frontier += successors(n)
    return seen


# --- shared pieces -----------------------------------------------------

def _locations_from(raw: dict) -> dict[str, Location]:
    return {
        lid: Location(id=lid, name=l.get("name", lid), description=l.get("description", ""))
        for lid, l in raw.get("locations", {}).items()
    }


def _monsters_from(raw: dict, ctx: str) -> dict[str, Monster]:
    """Creature *definitions* — no placement: that belongs to an Encounter."""
    out: dict[str, Monster] = {}
    for m in raw.get("monsters", []):
        mid = _require(m, "id", f"{ctx} [[monsters]]")
        mctx = f"{ctx} monster '{mid}'"
        if mid in out:
            raise ContentError(f"{ctx}: duplicate monster id '{mid}'")
        out[mid] = Monster(
            id=mid, name=m.get("name", mid),
            hp=_require_int(m, "hp", mctx), damage=_require_int(m, "damage", mctx),
            hit_chance=_require_int(m, "hit_chance", mctx),
            loot_gold=_as_int(m.get("loot_gold", 0), "loot_gold", mctx),
            perception=_as_int(m.get("perception", 0), "perception", mctx),
            initiative=_as_int(m.get("initiative", 0), "initiative", mctx),
            on_noticing=_noticing(m, mctx, allowed=("shout", "quiet", "attack"),
                                  default="shout"),
            description=m.get("description", ""),
        )
    return out


def _noticing(raw: dict, ctx: str, *, allowed: tuple, default: str) -> str:
    """The `on_noticing` reaction enum, validated: a typo here would silently
    fall back to a default reaction and the designer would never know why
    their guard doesn't raise the alarm."""
    value = raw.get("on_noticing", default)
    if value not in allowed:
        raise ContentError(f"{ctx}: on_noticing must be one of {'/'.join(allowed)}, "
                           f"got {value!r}")
    return value


# --- The interaction graph (shared by origins, NPCs and prologues) -----

def _option_from(opt: dict, ctx: str, *, text_required: bool = True) -> InteractionOption:
    """One option in the shared vocabulary (dialogue options, and blocks that
    speak it: an adventure's `[abandon]`)."""
    return InteractionOption(
        text=_require(opt, "text", f"{ctx} option") if text_required else opt.get("text", ""),
        lore=opt.get("lore", ""),
        effects=dict(opt.get("effects", {})),
        conditions=_str_list(opt, "conditions", ctx),
        set_flags=_str_list(opt, "set_flags", ctx),
        clear_flags=_str_list(opt, "clear_flags", ctx),
        set_world_flags=_str_list(opt, "set_world_flags", ctx),
        give_items=_str_list(opt, "give_items", ctx),
        give_quest=opt.get("give_quest", ""),
        give_channel=opt.get("give_channel", ""),
        rotate_channel=opt.get("rotate_channel", ""),
        found_settlement=opt.get("found_settlement", ""),
        join_faction=opt.get("join_faction", ""),
        leave_faction=bool(opt.get("leave_faction", False)),
        announce=opt.get("announce", ""),
        next=opt.get("next"),
        enter=opt.get("enter", ""), at=opt.get("at", ""),
        prologue=opt.get("prologue", ""),
        move_to=str(opt.get("move_to", "")),
        set_adventure_flags=_str_list(opt, "set_adventure_flags", ctx),
        creature=str(opt.get("creature", "")),
        check_you=_check_of(opt, "you", ctx),
        check_vs=_check_of(opt, "vs", ctx),
        fail_lore=str(opt.get("fail_lore", "")),
        fail_next=opt.get("fail_next"),
        fail_creature=str(opt.get("fail_creature", "")),
    )


PLAYER_CHECK_STATS = ("attack", "hit_chance", "stealth", "perception", "initiative")
CREATURE_CHECK_STATS = ("damage", "hit_chance", "perception", "initiative")
CREATURE_OUTCOMES = ("", "retreats", "attacks")


def _check_of(opt: dict, side: str, ctx: str) -> str:
    """One side of an option's `check = { you = "stealth", vs = "perception" }`."""
    check = opt.get("check")
    if check is None:
        return ""
    if not isinstance(check, dict) or set(check) != {"you", "vs"}:
        raise ContentError(f"{ctx}: `check` is {{ you = <your stat>, vs = <its stat> }}")
    return str(check[side])


def _interaction_from(steps_raw: dict, start: str, ctx: str) -> Interaction:
    """Parse a `[steps.*]` table into an Interaction graph."""
    steps: dict[str, InteractionStep] = {}
    for sid, s in steps_raw.items():
        options = [_option_from(opt, f"{ctx} [steps.{sid}]") for opt in s.get("options", [])]
        steps[sid] = InteractionStep(id=sid, prompt=s.get("prompt", ""), options=options,
                                     decision=bool(s.get("decision", False)),
                                     private_choice=bool(s.get("private_choice", False)))
    return Interaction(start=start, steps=steps)


def _validate_interaction(inter: Interaction, ctx: str, *, parley: bool = False) -> None:
    """Check an interaction graph: the start step exists, every option's `next`
    resolves, effects are well-formed, ending fields are consistent, every step
    is reachable, and at least one *ending* is reachable (a graph with none
    would trap the player in the flow forever)."""
    if inter.start not in inter.steps:
        raise ContentError(
            f"{ctx}: start '{inter.start}' is not a step (available: {sorted(inter.steps)})")

    for sid, st in inter.steps.items():
        if not st.options:
            raise ContentError(f"{ctx} [steps.{sid}]: has no options")
        if len(st.options) > MAX_OPTIONS:
            raise ContentError(f"{ctx} [steps.{sid}]: {len(st.options)} options; at most "
                               f"{MAX_OPTIONS} — «{LEAVE_CHOICE}) Terminar» is the engine's")
        for opt in st.options:
            if opt.next is not None and opt.next not in inter.steps:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option jumps to '{opt.next}', which does not exist")
            if opt.next is not None and (opt.enter or opt.prologue or opt.at):
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option has `next` and an ending "
                    f"(enter/at/prologue) — it must either continue or end")
            if opt.enter and opt.prologue:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option has both `enter` and `prologue`; "
                    f"pick one ending")
            if opt.prologue and (opt.give_items or opt.effects):
                # Chaining only *starts* the prologue — entry is not assured
                # (the player may walk out and re-chain), so a grant here would
                # be collectible again and again. `enter` endings are safe: the
                # engine grants only after the door is known to open.
                raise ContentError(
                    f"{ctx} [steps.{sid}]: a `prologue` option cannot carry "
                    f"give_items/effects — put the reward inside the prologue, "
                    f"on its `enter` endings")
            if opt.at and not opt.enter:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option has `at` without `enter` — "
                    f"`at` chooses the room of the adventure being entered")
            _check_effects(opt.effects, f"{ctx} [steps.{sid}]")
            _validate_parley_fields(opt, f"{ctx} [steps.{sid}]", inter, parley)

    reachable = _reachable(
        inter.start, lambda n: [s for o in inter.steps[n].options
                                for s in (o.next, o.fail_next) if s])
    orphans = sorted(set(inter.steps) - reachable)
    if orphans:
        raise ContentError(f"{ctx}: steps unreachable from '{inter.start}': {orphans}")
    if not any(o.next is None for sid in reachable for o in inter.steps[sid].options):
        raise ContentError(
            f"{ctx}: no reachable ending (every option has `next`) — "
            f"the player could never leave this interaction")


def _placements_from(raw: dict, ctx: str) -> list[NpcPlacement]:
    """Parse a `[[npcs]]` placement list (who stands where)."""
    return [
        NpcPlacement(npc=_require(p, "npc", f"{ctx} [[npcs]]"),
                     location=_require(p, "location", f"{ctx} [[npcs]]"))
        for p in raw.get("npcs", [])
    ]


# --- Campaign: the persistent world ------------------------------------

def load_campaign(path) -> Campaign:
    """Load the campaign: its persistent world (a flat map — no story graph),
    the starting values and the shop. Adventures live in their own files."""
    raw = _read_toml(path)
    ctx = str(path)

    camp = _require(raw, "campaign", ctx)
    cid = _require(camp, "id", f"{ctx} [campaign]")
    name = _require(camp, "name", f"{ctx} [campaign]")
    key_phrase = _require(camp, "key_phrase", f"{ctx} [campaign]")
    language = str(camp.get("language", vocab.DEFAULT_LANGUAGE))
    if language not in vocab.LANGUAGES:
        raise ContentError(f"{ctx} [campaign]: language '{language}' has no vocabulary "
                           f"(available: {', '.join(vocab.LANGUAGES)})")
    # Before anything else is read: the loader measures option lists and
    # messages in the words the engine will actually send.
    vocab.use(language)

    locations = _locations_from(raw)
    wraw = _require(raw, "world", ctx)
    world = World(locations=_str_list(wraw, "locations", "[world]"), spawn=wraw.get("spawn", ""))

    cs = _require(raw, "character_start", ctx)
    csctx = f"{ctx} [character_start]"
    character_start = CharacterStart(
        max_hp=_require_int(cs, "max_hp", csctx),
        gold=_require_int(cs, "gold", csctx),
        attack=_require_int(cs, "attack", csctx),
        hit_chance=_require_int(cs, "hit_chance", csctx),
        stealth=_as_int(cs.get("stealth", 0), "stealth", csctx),
        perception=_as_int(cs.get("perception", 0), "perception", csctx),
        initiative=_as_int(cs.get("initiative", 0), "initiative", csctx),
        default_description=cs.get("default_description", ""),
    )

    shop = None
    if "shop" in raw:
        s = raw["shop"]
        items = []
        for it in s.get("items", []):
            iid = _require(it, "id", f"{ctx} [[shop.items]]")
            props = {k: v for k, v in it.items() if k not in ("id", "name", "price", "stock")}
            if "heal" in props:
                # `usar` applies it: validate now, not mid-fight.
                heal = _as_int(props["heal"], "heal", f"{ctx} shop item '{iid}'")
                if heal <= 0:
                    raise ContentError(f"{ctx} shop item '{iid}': heal must be positive")
                props["heal"] = heal
            _check_equipment(props, f"{ctx} shop item '{iid}'")
            stock = (_as_int(it["stock"], "stock", f"{ctx} shop item '{iid}'")
                     if "stock" in it else None)
            items.append(ShopItem(
                id=iid, name=it.get("name", iid),
                price=_require_int(it, "price", f"{ctx} shop item '{iid}'"),
                stock=stock, props=props,
            ))
        shop = Shop(location=_require(s, "location", f"{ctx} [shop]"), items=items)

    turn_limit = (_as_int(camp["turn_limit"], "turn_limit", f"{ctx} [campaign]")
                  if "turn_limit" in camp else 120)
    secret_channels = {}
    for scid, sc in raw.get("secret_channels", {}).items():
        scctx = f"{ctx} [secret_channels.{scid}]"
        secret_channels[scid] = SecretChannel(
            id=scid, name=_require(sc, "name", scctx),
            description=sc.get("description", ""),
            keep=_str_list(sc, "keep", scctx),
        )
        _check_channel_name(secret_channels[scid].name, scctx)
    names = [sc.name for sc in secret_channels.values()]
    for dup in {n for n in names if names.count(n) > 1}:
        # Two secrets sharing a radio name: deliveries and `canales` lines
        # become indistinguishable, and someone WILL paste the wrong key.
        raise ContentError(f"{ctx}: two secret channels share the name '{dup}'")

    settlements = {}
    for stid, st in raw.get("settlements", {}).items():
        stctx = f"{ctx} [settlements.{stid}]"
        settlements[stid] = Settlement(
            id=stid, name=_require(st, "name", stctx),
            description=st.get("description", ""),
            region=_require(st, "region", stctx),
            faction=_require(st, "faction", stctx),
            found_when=_str_list(st, "found_when", stctx),
            keep=_str_list(st, "keep", stctx),
        )
        # The id doubles as the room id AND the provisioned channel name
        # (rooms are named by id on the radio), so both id and display name
        # must fit the radio cap.
        _check_channel_name(stid, stctx)
        _check_channel_name(settlements[stid].name, stctx)
        if not settlements[stid].found_when:
            raise ContentError(f"{stctx}: needs `found_when` — a settlement is "
                               f"the PRIZE of a chain, never free")
        if stid in secret_channels:
            # Both systems keep their live state in world.secrets by id: a
            # shared id would silently alias PSK, holders and rotation.
            raise ContentError(f"{stctx}: its id collides with a secret channel")
    # Radio names must be unique across everything keyed: secret channels go
    # by display name, settlements by id (the room convention).
    keyed_names = names + list(settlements)
    for dup in {n for n in keyed_names if keyed_names.count(n) > 1}:
        raise ContentError(f"{ctx}: two keyed channels share the name '{dup}'")

    campaign = Campaign(
        id=cid, name=name, description=camp.get("description", ""), key_phrase=key_phrase,
        world=world, locations=locations, character_start=character_start,
        shop=shop, npcs=_placements_from(raw, ctx), raids=_raids_from(raw, ctx),
        secret_channels=secret_channels, settlements=settlements,
        turn_limit=turn_limit, welcome=str(camp.get("welcome", "")), language=language,
        adventure_channel=str(camp.get("adventure_channel", "aventura")),
    )
    base = campaign.adventure_channel
    if not re.fullmatch(r"[a-z0-9]+", base):
        raise ContentError(f"{ctx} [campaign]: adventure_channel '{base}' must be lowercase "
                           f"letters and digits only — players type it into their radio app")
    _check_channel_name(f"{base}9", f"{ctx} [campaign] adventure_channel (+ number)")
    _validate_campaign(campaign, ctx)
    return campaign


def _check_equipment(props: dict, ctx: str) -> None:
    """Equipment (`slot`) and usables (`heal`) are distinct kinds (Marco,
    2026-09-24): an item is one or the other, and a slot's bonus prop is only
    meaningful on an item worn in that slot."""
    slot = props.get("slot")
    if slot is None:
        stray = [p for p in EQUIPMENT_SLOTS.values() if p in props]
        if stray:
            raise ContentError(f"{ctx}: `{stray[0]}` only works on equipment — add "
                               f"`slot` ({sorted(EQUIPMENT_SLOTS)})")
        return
    if slot not in EQUIPMENT_SLOTS:
        raise ContentError(f"{ctx}: unknown slot '{slot}' (known: {sorted(EQUIPMENT_SLOTS)})")
    if "heal" in props:
        raise ContentError(f"{ctx}: an item is equipment (`slot`) or usable (`heal`), "
                           f"not both")
    bonus = EQUIPMENT_SLOTS[slot]
    if bonus in props:
        value = _as_int(props[bonus], bonus, ctx)
        if value <= 0:
            raise ContentError(f"{ctx}: {bonus} must be positive")
        props[bonus] = value
    for other_slot, other in EQUIPMENT_SLOTS.items():
        if other_slot != slot and other in props:
            raise ContentError(f"{ctx}: `{other}` belongs to slot '{other_slot}', not '{slot}'")


def _check_channel_name(name, ctx: str) -> None:
    """Anything that becomes a radio channel name must be a real, typeable name
    that fits Meshtastic's cap — an empty or truncated name means a channel
    hash that never matches: an undiscoverably dead channel."""
    if not isinstance(name, str) or not name:
        raise ContentError(f"{ctx}: channel name must be a non-empty string, "
                           f"got {name!r}")
    if len(name.encode("utf-8")) > MAX_CHANNEL_NAME_BYTES:
        raise ContentError(
            f"{ctx}: channel name '{name}' is over {MAX_CHANNEL_NAME_BYTES} bytes — "
            f"the radio would truncate it and the channel hash would never match")


def _validate_parley_fields(opt: InteractionOption, ctx: str, inter: Interaction,
                            parley: bool) -> None:
    """Checks and creature outcomes only make sense facing a creature."""
    uses = opt.creature or opt.check_you or opt.fail_creature or opt.fail_next or opt.fail_lore
    if uses and not parley:
        raise ContentError(f"{ctx}: `creature`, `check` and `fail_*` are for a `[parley]` "
                           f"(talking to a creature), not this dialogue")
    for field_name, value in (("creature", opt.creature), ("fail_creature", opt.fail_creature)):
        if value not in CREATURE_OUTCOMES:
            raise ContentError(f"{ctx}: {field_name} must be 'retreats' or 'attacks', "
                               f"got '{value}'")
    if opt.check_you:
        if opt.check_you not in PLAYER_CHECK_STATS:
            raise ContentError(f"{ctx}: check you = '{opt.check_you}' — use one of "
                               f"{list(PLAYER_CHECK_STATS)}")
        if opt.check_vs not in CREATURE_CHECK_STATS:
            raise ContentError(f"{ctx}: check vs = '{opt.check_vs}' — use one of "
                               f"{list(CREATURE_CHECK_STATS)}")
    elif opt.fail_next or opt.fail_creature or opt.fail_lore:
        raise ContentError(f"{ctx}: `fail_*` needs a `check` (nothing can fail without one)")
    if opt.fail_next is not None and opt.fail_next not in inter.steps:
        raise ContentError(f"{ctx}: fail_next '{opt.fail_next}' does not exist")
    if opt.creature and opt.next is not None:
        raise ContentError(f"{ctx}: once the creature {opt.creature[:-1]}s, the talk is "
                           f"over — `creature` goes on an ending (no `next`)")
    if opt.fail_creature and opt.fail_next is not None:
        raise ContentError(f"{ctx}: `fail_creature` ends the talk — drop `fail_next`")


def _validate_campaign(c: Campaign, ctx: str) -> None:
    """Check the world: it has rooms, they all resolve, and the shop stands in
    one of them. There is no graph to check — the world is a flat, persistent
    map; story graphs belong to adventures."""
    if not c.world.locations:
        raise ContentError(f"{ctx} [world]: needs at least one location")
    for loc in c.world.locations:
        if loc not in c.locations:
            raise ContentError(f"{ctx} [world]: location '{loc}' is not in [locations]")
        _check_channel_name(loc, f"{ctx} [world]")
    if c.world.spawn and c.world.spawn not in c.world.locations:
        raise ContentError(
            f"{ctx} [world]: spawn '{c.world.spawn}' is not one of the world's locations")
    if c.shop and c.shop.location not in c.world.locations:
        raise ContentError(
            f"{ctx} [shop]: location '{c.shop.location}' is not one of the world's locations")
    for p in c.npcs:
        if p.location not in c.world.locations:
            raise ContentError(
                f"{ctx} [[npcs]]: '{p.npc}' placed in '{p.location}', which is not one "
                f"of the world's locations")
    for r in c.raids:
        for loc in r.locations:
            if loc not in c.world.locations:
                raise ContentError(
                    f"{ctx} raid '{r.id}': passes through '{loc}', which is not one "
                    f"of the world's locations")
        if not r.locations:
            raise ContentError(f"{ctx} raid '{r.id}': needs at least one location")
    for stid, st in c.settlements.items():
        if st.region not in c.world.locations:
            raise ContentError(f"{ctx} [settlements.{stid}]: region '{st.region}' is "
                               f"not one of the world's locations")
        if stid in c.locations:
            raise ContentError(f"{ctx} [settlements.{stid}]: its id collides with an "
                               f"existing world room — the founded room could never "
                               f"be told apart")


# --- Bestiary: what exists in the setting ------------------------------

def load_bestiary(directory) -> dict[str, Monster]:
    """Load and merge every `*.toml` in a bestiary directory.

    The bestiary is the setting's library of *what exists*; an adventure places
    those creatures with `Encounter`s. Keeping them apart is what lets the same
    stories be reskinned — swap the bestiary, keep the adventures."""
    return _load_dir(directory, lambda f: _monsters_from(_read_toml(f), str(f)), "monster")


# --- Adventures: the close-ended, instanced stories --------------------

def load_adventures(directory, bestiary: dict[str, Monster] | None = None) -> dict[str, Adventure]:
    """Load every `*.toml` in an adventures directory."""
    return _load_dir(directory, lambda f: _keyed(load_adventure(f, bestiary)), "adventure")


def load_adventure(path, bestiary: dict[str, Monster] | None = None) -> Adventure:
    """Load and validate one adventure bundle: its chapter graph, its own rooms,
    the creatures it places, and the hook that opens it."""
    raw = _read_toml(path)
    ctx = str(path)

    ad = _require(raw, "adventure", ctx)
    aid = _require(ad, "id", f"{ctx} [adventure]")
    actx = f"{ctx} [adventure]"

    chapters: dict[str, Chapter] = {}
    for cid, c in _require(raw, "chapters", ctx).items():
        cctx = f"{ctx} [chapters.{cid}]"
        paths = [
            Edge(to=_require(p, "to", f"{cctx} path"),
                 conditions=_str_list(p, "conditions", f"{cctx} path"))
            for p in c.get("paths", [])
        ]
        encounters = [
            Encounter(monster=_require(e, "monster", f"{cctx} encounter"),
                      location=_require(e, "location", f"{cctx} encounter"),
                      on_death=e.get("on_death", ""),
                      factions=_stances_from(e, f"{cctx} encounter"),
                      stances=_stance_rules(e, f"{cctx} encounter"))
            for e in c.get("encounters", [])
        ]
        chapters[cid] = Chapter(
            id=cid, title=c.get("title", cid), description=c.get("description", ""),
            announce=str(c.get("announce", "")),
            locations=_str_list(c, "locations", cctx), paths=paths, encounters=encounters,
            npcs=_placements_from(c, cctx),
            set_world_flags=_str_list(c, "set_world_flags", cctx),
            terminal=bool(c.get("terminal", False)), return_to=c.get("return_to", ""),
        )

    prologue = None
    if "prologue" in raw:
        pr = raw["prologue"]
        pctx = f"{ctx} [prologue]"
        prologue = _interaction_from(_require(pr, "steps", pctx),
                                     _require(pr, "start", pctx), pctx)
        _validate_interaction(prologue, pctx)

    parleys = {}
    for mid, pr in raw.get("parley", {}).items():
        pctx = f"{ctx} [parley.{mid}]"
        parleys[mid] = _interaction_from(_require(pr, "steps", pctx),
                                         _require(pr, "start", pctx), pctx)
        _validate_interaction(parleys[mid], pctx, parley=True)

    if "channel_base" in ad:
        # Said loudly, not ignored: the pre-2026-09-24 spelling.
        raise ContentError(f"{actx}: `channel_base` is gone — name the adventure's own "
                           f"frequencies with `channels = [...]`, or omit it to play on "
                           f"the campaign's generic ones")
    channels = _str_list(ad, "channels", actx)
    key_phrase = str(ad.get("key_phrase", ""))
    if channels:
        if len(channels) != ADVENTURE_FREQUENCIES:
            raise ContentError(f"{actx}: `channels` names {len(channels)} frequencies; "
                               f"it must name exactly {ADVENTURE_FREQUENCIES}")
        if len(set(channels)) != len(channels):
            raise ContentError(f"{actx}: `channels` repeats a name")
        for name in channels:
            _check_channel_name(name, f"{actx} channels")
    elif key_phrase:
        # Own key on the generic names: two channels called `aventura1` with
        # different keys — the radio can't tell which one it holds.
        raise ContentError(f"{actx}: an own `key_phrase` needs own `channels` names")
    on_abandon = None
    if "abandon" in raw:
        abctx = f"{ctx} [abandon]"
        on_abandon = _option_from(raw["abandon"], abctx, text_required=False)
        unsupported = [k for k in raw["abandon"]
                       if k not in ("lore", "effects", "set_flags", "clear_flags",
                                    "set_world_flags", "announce")]
        if unsupported:
            raise ContentError(f"{abctx}: unsupported field(s) {sorted(unsupported)} — "
                               f"an abandon block takes lore, effects, set_flags, "
                               f"clear_flags, set_world_flags, announce")
        _check_effects(on_abandon.effects, abctx)

    adventure = Adventure(
        id=aid, title=ad.get("title", aid), description=ad.get("description", ""),
        channels=channels, key_phrase=key_phrase, entry=_str_list(ad, "entry", actx),
        prologue=prologue, parleys=parleys,
        on_all_down=ad.get("on_all_down", ""), on_abandon=on_abandon,
        start_chapter=_require(ad, "start_chapter", actx), chapters=chapters,
        locations=_locations_from(raw), monsters=_monsters_from(raw, ctx),
    )
    _validate_adventure(adventure, ctx, bestiary or {})
    return adventure


def _validate_adventure(a: Adventure, ctx: str, bestiary: dict[str, Monster]) -> None:
    """Check the adventure's graph: the start chapter exists, every edge and
    location reference resolves, every chapter is reachable, and each encounter
    places a known creature in a room of that same chapter."""
    ids = set(a.chapters)
    if a.start_chapter not in ids:
        raise ContentError(
            f"{ctx}: start_chapter '{a.start_chapter}' is not a chapter (available: {sorted(ids)})")

    known = set(bestiary) | set(a.monsters)     # bestiary, plus this adventure's own definitions
    for cid, ch in a.chapters.items():
        for p in ch.paths:
            if p.to not in ids:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: path points to '{p.to}', which does not exist")
        for loc in ch.locations:
            if loc not in a.locations:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: location '{loc}' is not in [locations]")
            _check_channel_name(loc, f"{ctx} [chapters.{cid}]")
        placed: set[str] = set()
        for e in ch.encounters:
            if e.monster in placed:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: places '{e.monster}' twice; one creature id can "
                    f"only be placed once per chapter (the second would silently vanish)")
            placed.add(e.monster)
            if e.monster not in known:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: encounter uses unknown monster '{e.monster}' "
                    f"(not in the bestiary nor defined here)")
            if e.location not in ch.locations:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: encounter places '{e.monster}' in '{e.location}', "
                    f"which is not active in this chapter")
        for p in ch.npcs:
            if p.location not in ch.locations:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: places npc '{p.npc}' in '{p.location}', "
                    f"which is not active in this chapter")

        if len(ch.locations) > ADVENTURE_FREQUENCIES:
            # One frequency per room, and the radios carry exactly this many
            # adventure slots: a third room would be announced on a
            # frequency no one has (`<base>3`).
            raise ContentError(
                f"{ctx} [chapters.{cid}]: {len(ch.locations)} rooms, but an adventure "
                f"has only {ADVENTURE_FREQUENCIES} radio frequencies per chapter")
        if not ch.terminal and not ch.locations:
            raise ContentError(
                f"{ctx} [chapters.{cid}]: a non-terminal chapter needs at least one room "
                f"(its members would have nowhere to stand)")

    if not a.entry:
        raise ContentError(
            f"{ctx} [adventure]: needs an `entry` hook — without one the engine can never "
            f"admit anyone and the adventure is unreachable")
    if a.chapters[a.start_chapter].terminal:
        raise ContentError(
            f"{ctx} [adventure]: start_chapter '{a.start_chapter}' is terminal, so the "
            f"adventure would end before anyone could play it (and never free its slots)")

    placed_anywhere = {e.monster for ch in a.chapters.values() for e in ch.encounters}
    for mid in a.parleys:
        if mid not in placed_anywhere:
            raise ContentError(f"{ctx} [parley.{mid}]: no chapter places a creature "
                               f"'{mid}' — nobody to talk to")

    reachable = _reachable(a.start_chapter, lambda n: [p.to for p in a.chapters[n].paths])
    orphans = sorted(ids - reachable)
    if orphans:
        raise ContentError(f"{ctx}: chapters unreachable from '{a.start_chapter}': {orphans}")


def validate_content(campaign: Campaign, adventures: dict[str, Adventure],
                     npcs: dict[str, Npc] | None = None,
                     origins: dict[str, Origin] | None = None,
                     quests: dict[str, Quest] | None = None,
                     factions: dict[str, Faction] | None = None) -> None:
    """Cross-bundle checks that need several halves of the content at once.

    An adventure is loaded on its own (it is a portable bundle), so it cannot
    know the world's rooms; NPCs and origins likewise cannot know which
    adventures exist. Everything that references *across* bundles is checked
    here: `return_to` names a world room, a placement names a real NPC, an
    interaction ending (`enter`/`at`/`prologue`) names a real adventure/room,
    a `give_quest` names a real quest, and a quest's rewards exist.
    """
    npcs = npcs or {}
    quests = quests or {}
    factions = factions or {}
    # Walking out of an adventure or a quest leaves the same engine flag,
    # `abandoned.<id>`: sharing an id would make one read as the other (a
    # quest would stop auto-starting because its namesake adventure was left).
    for shared in sorted(set(adventures) & set(quests)):
        raise ContentError(f"quest '{shared}' and adventure '{shared}' share an id — "
                           f"`abandoned.{shared}` would mean both; rename one")
    for aid, a in adventures.items():
        for cid, ch in a.chapters.items():
            if ch.return_to and ch.return_to not in campaign.world.locations:
                raise ContentError(
                    f"adventure '{aid}' [chapters.{cid}]: return_to '{ch.return_to}' is not one "
                    f"of the world's rooms {sorted(campaign.world.locations)}")
            for p in ch.npcs:
                if p.npc not in npcs:
                    raise ContentError(
                        f"adventure '{aid}' [chapters.{cid}]: places unknown npc '{p.npc}'")
            for e in ch.encounters:
                for fid in e.factions:
                    if fid not in factions:
                        raise ContentError(
                            f"adventure '{aid}' [chapters.{cid}]: encounter "
                            f"'{e.monster}' has a stance for unknown faction '{fid}'")
    for p in campaign.npcs:
        if p.npc not in npcs:
            raise ContentError(f"campaign [[npcs]]: unknown npc '{p.npc}'")
    for r in campaign.raids:
        for fid in r.factions:
            if fid not in factions:
                raise ContentError(f"raid '{r.id}': has a stance for unknown "
                                   f"faction '{fid}'")

    # Every radio name must be unique: two channels sharing a name (with
    # different keys) look identical in the stock app, and the wrong key WILL
    # get pasted.
    taken = {loc: "world room" for loc in campaign.world.locations}
    taken.update({st: "settlement" for st in campaign.settlements})
    taken.update({sc.name: "secret channel" for sc in campaign.secret_channels.values()})
    for i in range(ADVENTURE_FREQUENCIES):
        freq = campaign.frequency(i)
        if freq in taken:
            raise ContentError(
                f"campaign: adventure frequency '{freq}' clashes with {taken[freq]} "
                f"'{freq}' — choose another `adventure_channel`")
        taken[freq] = "the campaign's adventure frequency"
    for aid, a in sorted(adventures.items()):
        for freq in a.channels:
            if freq in taken:
                raise ContentError(
                    f"adventure '{aid}': frequency '{freq}' clashes with {taken[freq]} "
                    f"'{freq}'")
            taken[freq] = f"adventure '{aid}'"

    keyed = set(campaign.secret_channels) | set(campaign.settlements)
    known_rooms = (set(campaign.world.locations) | set(campaign.settlements)
                   | {loc for a in adventures.values() for loc in a.locations})
    interactions = _all_interactions(npcs, origins or {}, adventures)
    for what, inter in interactions:
        _validate_endings(what, inter, campaign, adventures)
        for sid, st in inter.steps.items():
            for opt in st.options:
                if opt.give_quest and opt.give_quest not in quests:
                    raise ContentError(
                        f"{what} [steps.{sid}]: gives unknown quest '{opt.give_quest}' "
                        f"(available: {sorted(quests)})")
                if opt.join_faction and opt.join_faction not in factions:
                    raise ContentError(
                        f"{what} [steps.{sid}]: joins unknown faction "
                        f"'{opt.join_faction}' (available: {sorted(factions)})")
                for ch_ref in (opt.give_channel, opt.rotate_channel):
                    if ch_ref and ch_ref not in keyed:
                        raise ContentError(
                            f"{what} [steps.{sid}]: references unknown keyed channel "
                            f"'{ch_ref}' (available: {sorted(keyed)})")
                if opt.move_to and opt.next is not None:
                    raise ContentError(
                        f"{what} [steps.{sid}]: option has `move_to` and `next` — "
                        f"a conversation can't follow you to another room; "
                        f"move on an ending")
                if opt.move_to and opt.move_to not in known_rooms:
                    raise ContentError(
                        f"{what} [steps.{sid}]: moves to unknown room '{opt.move_to}'")
                if opt.found_settlement and opt.found_settlement not in campaign.settlements:
                    raise ContentError(
                        f"{what} [steps.{sid}]: founds unknown settlement "
                        f"'{opt.found_settlement}' (available: {sorted(campaign.settlements)})")

    for qid, quest in quests.items():
        for item in quest.complete_give_items:
            if item not in campaign.item_ids():
                raise ContentError(
                    f"quest '{qid}' [complete]: gives unknown item '{item}' "
                    f"(known: {sorted(campaign.item_ids())})")
        target = quest.complete_found_settlement
        if target and target not in campaign.settlements:
            raise ContentError(f"quest '{qid}' [complete]: founds unknown settlement "
                               f"'{target}' (available: {sorted(campaign.settlements)})")
    for stid, st in campaign.settlements.items():
        if st.faction not in factions:
            raise ContentError(f"[settlements.{stid}]: belongs to unknown faction "
                               f"'{st.faction}' (available: {sorted(factions)})")
        for a in adventures.values():
            if stid in a.locations:
                raise ContentError(f"[settlements.{stid}]: its id collides with a room "
                                   f"of adventure '{a.id}'")


def _validate_endings(what: str, inter: Interaction, campaign: Campaign,
                      adventures: dict[str, Adventure]) -> None:
    """An ending that admits (`enter`/`at`) or chains (`prologue`) must point at
    a real adventure — and `prologue` at one that actually has a prologue. A
    `give_items` must name items the campaign defines (today: the shop — the
    only item registry there is), or a save holding the granted item would be
    refused on restore."""
    known_items = campaign.item_ids()
    for sid, st in inter.steps.items():
        for opt in st.options:
            for item in opt.give_items:
                if item not in known_items:
                    raise ContentError(
                        f"{what} [steps.{sid}]: gives unknown item '{item}' "
                        f"(known: {sorted(known_items)})")
            for aid in (opt.enter, opt.prologue):
                if aid and aid not in adventures:
                    raise ContentError(
                        f"{what} [steps.{sid}]: ending names unknown adventure '{aid}' "
                        f"(available: {sorted(adventures)})")
            if opt.prologue and adventures[opt.prologue].prologue is None:
                raise ContentError(
                    f"{what} [steps.{sid}]: chains to the prologue of '{opt.prologue}', "
                    f"but that adventure has none")
            if opt.at:
                target = adventures[opt.enter]
                start_rooms = target.chapters[target.start_chapter].locations
                # Validate against the *start chapter*, not the whole bundle:
                # admit only honors rooms active in the current chapter and
                # silently falls back otherwise — a bundle-wide check would
                # bless doors the runtime can never open, and the prologue's
                # two-door choice would collapse with no error anywhere.
                if opt.at not in start_rooms:
                    raise ContentError(
                        f"{what} [steps.{sid}]: enters '{opt.enter}' at '{opt.at}', which "
                        f"is not a room of its start chapter ({sorted(start_rooms)}) — "
                        f"the door would silently fall back to the first room")


# --- Factions and raids ------------------------------------------------

def _stances_from(raw: dict, ctx: str) -> dict[str, FactionStance]:
    """Parse a `[<parent>.factions.<id>]` stance table."""
    out: dict[str, FactionStance] = {}
    for fid, st in raw.get("factions", {}).items():
        targeting = st.get("targeting", "")
        if targeting not in ("", "avoid", "prefer"):
            raise ContentError(f"{ctx} [factions.{fid}]: targeting must be "
                               f"'avoid' or 'prefer', got {targeting!r}")
        out[fid] = FactionStance(hit_mod=_as_int(st.get("hit_mod", 0), "hit_mod",
                                                 f"{ctx} [factions.{fid}]"),
                                 targeting=targeting)
    return out


def _stance_rules(raw: dict, ctx: str) -> list[StanceRule]:
    """Conditional stances (`[[...stances]]` with `when` + the stance fields)."""
    rules = []
    for i, st in enumerate(raw.get("stances", [])):
        rctx = f"{ctx} [stances #{i + 1}]"
        when = _str_list(st, "when", rctx)
        if not when:
            raise ContentError(f"{rctx}: needs `when` conditions — an "
                               f"unconditional stance belongs in [factions]")
        targeting = st.get("targeting", "")
        if targeting not in ("", "avoid", "prefer"):
            raise ContentError(f"{rctx}: targeting must be 'avoid' or 'prefer', "
                               f"got {targeting!r}")
        rules.append(StanceRule(when=when, targeting=targeting,
                                hit_mod=_as_int(st.get("hit_mod", 0), "hit_mod", rctx)))
    return rules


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


def _raids_from(raw: dict, ctx: str) -> list[Raid]:
    """Parse the campaign's `[[raids]]` — bands that pass through the world."""
    out: list[Raid] = []
    seen: set[str] = set()
    for r in raw.get("raids", []):
        rid = _require(r, "id", f"{ctx} [[raids]]")
        rctx = f"{ctx} raid '{rid}'"
        if rid in seen:
            # The runtime schedule is keyed by id: a duplicate would silently
            # never fire (the twins fight over one next-pass slot).
            raise ContentError(f"{ctx}: duplicate raid id '{rid}'")
        seen.add(rid)
        amount = str(r.get("amount", "1d6"))
        if not _valid_expr(amount):
            raise ContentError(f"{rctx}: malformed amount '{amount}' (use 3, 1d6, 2d4)")
        stances = {fid: RaidStance(chance_mod=_as_int(st.get("chance_mod", 0),
                                                     "chance_mod", f"{rctx} [factions.{fid}]"))
                   for fid, st in r.get("factions", {}).items()}
        rules = [RaidRule(when=_str_list(st, "when", f"{rctx} [stances #{i + 1}]"),
                          chance_mod=_as_int(st.get("chance_mod", 0), "chance_mod",
                                             f"{rctx} [stances #{i + 1}]"))
                 for i, st in enumerate(r.get("stances", []))]
        for i, rule in enumerate(rules):
            if not rule.when:
                raise ContentError(f"{rctx} [stances #{i + 1}]: needs `when` — an "
                                   f"unconditional attitude belongs in [factions]")
        every = _require_int(r, "every", rctx)
        if every <= 0:
            # `every = 0` would fire on every poll tick: an airtime flood and
            # a total gold drain from one typo.
            raise ContentError(f"{rctx}: 'every' must be positive seconds, got {every}")
        out.append(Raid(
            id=rid, description=_require(r, "description", rctx),
            locations=_str_list(r, "locations", rctx),
            every=every,
            chance=_as_int(r.get("chance", 50), "chance", rctx),
            amount=amount, factions=stances, stances=rules,
        ))
    return out


# --- Flag hygiene ------------------------------------------------------

def content_warnings(campaign: Campaign, adventures: dict[str, Adventure],
                     npcs: dict[str, Npc] | None = None,
                     origins: dict[str, Origin] | None = None,
                     quests: dict[str, Quest] | None = None,
                     factions: dict[str, Faction] | None = None) -> list[str]:
    """Suspicious-but-legal content: conditions that can never fire.

    The condition DSL treats an unknown condition as false BY DESIGN (so
    content may aspire to mechanics the engine lacks) — which makes a typo'd
    flag indistinguishable from an aspirational one: it never fires, silently.
    This is the countermeasure: WARN (never fail) about every `flag.*` /
    `world.*` read that no content can raise, every `has.*` no item satisfies,
    and every clear of a flag nothing sets. Unknown verbs (`faction.*`) stay
    silent — those are the aspirational mechanism working as intended.
    """
    npcs, origins, quests = npcs or {}, origins or {}, quests or {}
    factions = factions or {}
    interactions = _all_interactions(npcs, origins, adventures)
    warnings = _length_warnings(campaign, interactions, quests, npcs, adventures)
    warnings += _charset_warnings(campaign, adventures, npcs, origins, quests, factions)

    # Every flag content can raise, by scope.
    char_flags: set[str] = {reserved_flags.DEBTOR}     # the engine raises this one
    world_flags: set[str] = set()
    for _, inter in interactions:
        for st in inter.steps.values():
            for opt in st.options:
                char_flags.update(opt.set_flags)
                world_flags.update(opt.set_world_flags)
    for q in quests.values():
        char_flags.update(q.complete_set_flags)
        world_flags.update(q.complete_set_world_flags)
    for a in adventures.values():
        for ch in a.chapters.values():
            world_flags.update(ch.set_world_flags)
        if a.on_abandon:
            char_flags.update(a.on_abandon.set_flags)
            world_flags.update(a.on_abandon.set_world_flags)

    #  Milestone flags any content grants (`milestone.<category>.<id>`,
    #  Marco's braided-progression convention). Category matching mirrors the
    #  RUNTIME's prefix semantics — a flag `milestone.a.b.c` counts for both
    #  `milestones.a.N` and `milestones.a.b.N` — so hygiene must test prefixes
    #  too, not first-segment equality (a multi-segment category would
    #  false-warn).
    granted_milestones = [f for f in char_flags if f.startswith(reserved_flags.MILESTONE)]
    #  Flags the ENGINE raises at runtime (engine/flags.py: no content sets
    #  them). Reads of these are the system working — but the id AFTER the
    #  namespace must name something that can actually raise it, or the
    #  typo'd read never fires, silently (the very thing this hunts).
    abandonable = set(adventures) | set(quests)
    beatable = {e.monster for a in adventures.values()
                for ch in a.chapters.values() for e in ch.encounters}
    noticers = beatable | set(npcs)

    def check(where: str, cond: str) -> None:
        verb, _, arg = cond.partition(".")
        if verb == "not":
            check(where, arg)          # the negated read must itself be able to fire
            return
        if verb == "flag":
            if arg.startswith(reserved_flags.DEFEATED):
                if arg[len(reserved_flags.DEFEATED):] not in beatable:
                    warnings.append(f"{where}: reads '{cond}' but no encounter "
                                    f"places that creature — it can never fire (typo?)")
            elif arg.startswith(reserved_flags.ABANDONED):
                if arg[len(reserved_flags.ABANDONED):] not in abandonable:
                    warnings.append(f"{where}: reads '{cond}' but no adventure or quest "
                                    f"has that id — it can never fire (typo?)")
            elif arg.startswith(reserved_flags.SEEN_BY):
                if arg[len(reserved_flags.SEEN_BY):] not in noticers:
                    warnings.append(f"{where}: reads '{cond}' but no NPC or placed "
                                    f"creature has that id — it can never fire (typo?)")
            elif arg not in char_flags:
                warnings.append(f"{where}: reads '{cond}' but nothing sets that "
                                f"character flag — it can never fire (typo?)")
        elif verb == "world" and arg not in world_flags:
            warnings.append(f"{where}: reads '{cond}' but nothing sets that "
                            f"world flag — it can never fire (typo?)")
        elif verb == "has" and arg not in campaign.item_ids():
            warnings.append(f"{where}: reads '{cond}' but no such item exists "
                            f"— it can never fire")
        elif verb == "faction" and arg != "none" and arg not in factions:
            warnings.append(f"{where}: reads '{cond}' but no such faction is "
                            f"registered — it can never fire (typo?)")
        elif verb == "settlement" and arg not in campaign.settlements:
            warnings.append(f"{where}: reads '{cond}' but no such settlement is "
                            f"declared — it can never fire (typo?)")
        elif verb == reserved_flags.MILESTONES:
            category, _, count = arg.rpartition(".")
            if not category or not count.isdecimal():
                warnings.append(f"{where}: '{cond}' is malformed — the shape is "
                                f"milestones.<category>.<n> (e.g. milestones.combat.3)")
            elif count == "0":
                warnings.append(f"{where}: '{cond}' is vacuously TRUE for everyone "
                                f"(a threshold of 0) — dropped digit?")
            elif not any(f.startswith(f"{reserved_flags.MILESTONE}{category}.")
                         for f in granted_milestones):
                warnings.append(f"{where}: reads '{cond}' but nothing grants any "
                                f"'{reserved_flags.MILESTONE}{category}.*' milestone — it can never fire")

    for what, inter in interactions:
        for sid, st in inter.steps.items():
            for opt in st.options:
                for c in opt.conditions:
                    check(f"{what} [steps.{sid}]", c)
                for f in opt.clear_flags:
                    if f not in char_flags and not f.startswith(reserved_flags.ENGINE_RAISED):
                        warnings.append(f"{what} [steps.{sid}]: clears flag '{f}' "
                                        f"but nothing ever sets it")
    for aid, a in adventures.items():
        for c in a.entry:
            check(f"adventure '{aid}' entry", c)
        for cid, ch in a.chapters.items():
            for e in ch.encounters:
                for rule in e.stances:
                    for c in rule.when:
                        check(f"adventure '{aid}' [chapters.{cid}] stance", c)
        # Edge `flag.*` conditions read the INSTANCE, whose only setters are
        # this same adventure's engine events (on_death / on_all_down).
        instance_flags = {a.on_all_down} if a.on_all_down else set()
        for ch in a.chapters.values():
            instance_flags.update(e.on_death for e in ch.encounters if e.on_death)
        # ...and whatever a conversation raises on the instance (a bribed
        # guard, a turned bandit): `set_adventure_flags` anywhere in content.
        for _, inter in _all_interactions(npcs, origins, adventures):
            for st in inter.steps.values():
                for o in st.options:
                    instance_flags.update(o.set_adventure_flags)
        for cid, ch in a.chapters.items():
            for edge in ch.paths:
                for c in edge.conditions:
                    inner = c
                    while inner.startswith("not."):
                        inner = inner[len("not."):]
                    verb, _, arg = inner.partition(".")
                    if verb == "flag" and arg not in instance_flags:
                        warnings.append(
                            f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}' but "
                            f"no encounter/on_all_down of this adventure raises it")
                    elif verb == "world" and arg not in world_flags:
                        warnings.append(
                            f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}' but "
                            f"nothing sets that world flag")
                    elif verb in ("has", "quest", "faction", "settlement", reserved_flags.MILESTONES):
                        warnings.append(
                            f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}', but "
                            f"edges only understand flag.* (instance) and world.* — "
                            f"it can never fire")
    for r in campaign.raids:
        for rule in r.stances:
            for c in rule.when:
                check(f"raid '{r.id}' stance", c)

    given: set[str] = set()
    for _, inter in interactions:
        for st in inter.steps.values():
            for opt in st.options:
                if opt.give_channel:
                    given.add(opt.give_channel)
    founders: set[str] = set()
    for _, inter in interactions:
        for st in inter.steps.values():
            for opt in st.options:
                if opt.found_settlement:
                    founders.add(opt.found_settlement)
    for q in quests.values():
        if q.complete_found_settlement:
            founders.add(q.complete_found_settlement)
    for stid, st in campaign.settlements.items():
        if stid not in founders:
            warnings.append(f"[settlements.{stid}]: declared but nothing ever founds "
                            f"it — a prize nobody can win")
        for c in st.found_when:
            check(f"[settlements.{stid}] found_when", c)
        for c in st.keep:
            check(f"[settlements.{stid}] keep", c)

    room_names = set(campaign.world.locations)
    for a in adventures.values():
        room_names |= set(a.locations)
    for scid, sc in campaign.secret_channels.items():
        if scid not in given:
            warnings.append(f"[secret_channels.{scid}]: declared but nothing ever "
                            f"gives it — a secret nobody can receive")
        if sc.name in room_names:
            warnings.append(f"[secret_channels.{scid}]: its radio name '{sc.name}' "
                            f"is also a room's channel name — players configure by "
                            f"typing names, and two channels named alike invite "
                            f"pasting the wrong key")
        for c in sc.keep:
            check(f"[secret_channels.{scid}] keep", c)

    for qid, q in quests.items():
        for c in q.start_when:
            check(f"quest '{qid}' start_when", c)
        for o in q.objectives:
            for c in o.done_when:
                check(f"quest '{qid}' objective '{o.id}'", c)
        for f in q.complete_clear_flags:
            if f not in char_flags and not f.startswith(reserved_flags.ENGINE_RAISED):
                warnings.append(f"quest '{qid}' [complete]: clears flag '{f}' "
                                f"but nothing ever sets it")
    return warnings


# What fits in one LoRa packet, roughly (DESIGN §3: design for brevity, don't
# depend on fragmentation). The transport chunks longer texts rather than
# crash, but every extra packet is airtime and a fresh chance to be lost —
# a message the medium has to split is a message worth rewriting shorter.
MESSAGE_BYTES_BUDGET = PACKET_BUDGET


def _length_warnings(campaign: Campaign, interactions, quests: dict[str, Quest],
                     npcs: dict[str, Npc], adventures: dict) -> list[str]:
    """Composed player-facing messages that won't fit the way they are sent.

    Delivery (engine/delivery.py) sends a dialogue step as the narrative (the
    NPC's introduction on the opening step, then the prompt) followed by the
    option list as ONE block that is never split. So the rules are: the
    option list MUST fit a packet (with room for a `[n/N]` number) — it can't
    be cut, and a player must see every option or none; a narrative that
    doesn't fit is merely split (worth shortening)."""
    def size(text: str) -> int:
        return len(text.encode("utf-8"))

    options_budget = MESSAGE_BYTES_BUDGET - HEADER_RESERVE
    intros = {f"npc '{nid}'": (n.dialogue.start, f"{n.name}: {n.description}"
                               if n.description else n.name)
              for nid, n in npcs.items()}
    warnings = []
    for what, inter in interactions:
        for sid, st in inter.steps.items():
            options = "\n".join([f"{i}) {option_label(o)}" for i, o in enumerate(st.options, 1)]
                                 + [f"{LEAVE_CHOICE}) {vocab.OPTION_LEAVE}"])
            if size(options) > options_budget:
                warnings.append(f"{what} [steps.{sid}]: the option list is "
                                f"{size(options)} bytes; it is never split, so it "
                                f"must fit {options_budget} (shorten the options)")
            narrative = st.prompt
            start, intro = intros.get(what, (None, ""))
            if sid == start and intro:
                narrative = f"{intro}\n{st.prompt}"
            if size(narrative) > MESSAGE_BYTES_BUDGET:
                warnings.append(f"{what} [steps.{sid}]: the narrative (intro+prompt) is "
                                f"{size(narrative)} bytes, over the "
                                f"~{MESSAGE_BYTES_BUDGET}-byte packet; it will be split "
                                f"(worth shortening)")
            for o in st.options:
                if size(o.lore) > MESSAGE_BYTES_BUDGET:
                    warnings.append(f"{what} [steps.{sid}]: a lore line is "
                                    f"{size(o.lore)} bytes, over the packet budget")
    for lid, loc in campaign.locations.items():
        if size(f"{loc.name}: {loc.description}") > MESSAGE_BYTES_BUDGET:
            warnings.append(f"[locations.{lid}]: name+description exceed the "
                            f"packet budget")
    if size(campaign.welcome) > MESSAGE_BYTES_BUDGET:
        warnings.append("[campaign] welcome: exceeds the packet budget")
    for aid, a in adventures.items():
        for cid, ch in a.chapters.items():
            # The arrival news: the narration plus where each room is played
            # (a frequency name per room, ~30 bytes each).
            banner = ch.announce or f"{ch.title}: {ch.description}"
            where = sum(len(loc) + 20 for loc in ch.locations)
            if ch.locations and size(banner) + where > MESSAGE_BYTES_BUDGET:
                warnings.append(f"adventure '{aid}' [chapters.{cid}]: the arrival news "
                                f"(announce + where each room is played) likely "
                                f"exceeds the packet budget")
    for qid, q in quests.items():
        first = q.objectives[0].description if q.objectives else ""
        composed = vocab.QUEST_STARTED.format(name=q.name, description=q.description,
                                              objective=first)
        if size(composed) > MESSAGE_BYTES_BUDGET:
            warnings.append(f"quest '{qid}': the start message (name+description+"
                            f"first objective) exceeds the packet budget")
        # The completion DM (bench run 2026-09-24: the reward spilled into a
        # packet of its own, «[5/5] +25)»). A DM's budget leaves room for [n/N].
        catalog = campaign.shop.by_id() if campaign.shop else {}
        items = item_refs(catalog, q.complete_give_items)
        if size(completion_text(q, items)) > MESSAGE_BYTES_BUDGET - HEADER_RESERVE:
            warnings.append(f"quest '{qid}' [complete]: the completion message (lore + "
                            f"rewards) exceeds one packet — shorten the lore")
    return warnings


def _charset_warnings(*content) -> list[str]:
    """Player-facing text outside Latin-1.

    The 2026-09-24 radio playtest: the T-Deck's font has no em dash (—) —
    Latin-1 (accents, ñ, «», ·) renders, the rest may not. The lowest common
    screen sets the rule, so every string any content carries is checked
    (ids included: they are shown too, as channel names and in `mirar`)."""
    found: dict[str, set[str]] = {}
    reserved: dict[str, set[str]] = {}

    def walk(value, path: str) -> None:
        if isinstance(value, str):
            bad = {c for c in value if ord(c) > 0xFF}
            if bad:
                found.setdefault(path, set()).update(bad)
            marks = {c for c in value if c in "[]{}"}
            if marks:
                reserved.setdefault(path, set()).update(marks)
        elif is_dataclass(value):
            for f in fields(value):
                walk(getattr(value, f.name), f"{path}.{f.name}")
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{path}[{k}]")
        elif isinstance(value, (list, tuple)):
            for i, v in enumerate(value):
                walk(v, f"{path}[{i}]")

    for i, root in enumerate(content):
        walk(root, "")
    return ([f"text at {path.lstrip('.')} uses {''.join(sorted(chars))!r}, outside "
             f"Latin-1 — some radios (the T-Deck) can't show it"
             for path, chars in sorted(found.items())]
            + [f"text at {path.lstrip('.')} uses {''.join(sorted(chars))!r} — [ ] and "
               f"{{ }} are the engine's signals (system codes, quests)"
               for path, chars in sorted(reserved.items())])


# --- Sidequests --------------------------------------------------------

def load_quests(directory) -> dict[str, Quest]:
    """Load every `*.toml` in a quests directory."""
    return _load_dir(directory, lambda f: _keyed(load_quest(f)), "quest")


def load_quest(path) -> Quest:
    """Load and validate a single sidequest file.

    `done_when`/`start_when` conditions are free strings (unknown = false, so
    a quest may aspirationally wait on a mechanic that doesn't exist yet);
    everything the completion *grants* is validated strictly — a reward must
    exist to be granted."""
    raw = _read_toml(path)
    ctx = str(path)
    q = _require(raw, "quest", ctx)
    qid = _require(q, "id", f"{ctx} [quest]")

    objectives = []
    seen_ids: set[str] = set()
    for i, o in enumerate(raw.get("objectives", [])):
        octx = f"{ctx} objective #{i + 1}"
        _require(o, "done_when", octx)
        oid = o.get("id", f"objective_{i + 1}")
        if oid in seen_ids:
            # Objective ids are the persistence key (saves name the current
            # objective by id): a duplicate — including an explicit id
            # colliding with a later auto-generated one — would silently
            # rewind restored progress onto the first match.
            raise ContentError(f"{ctx}: duplicate objective id '{oid}'")
        seen_ids.add(oid)
        objectives.append(QuestObjective(
            id=oid,
            description=_require(o, "description", octx),
            done_when=_str_list(o, "done_when", octx),
        ))
    if not objectives:
        raise ContentError(f"{ctx}: a quest needs at least one [[objectives]]")

    comp = raw.get("complete", {})
    quest = Quest(
        id=qid, name=q.get("name", qid), description=q.get("description", ""),
        start_when=_str_list(q, "start_when", f"{ctx} [quest]"),
        objectives=objectives,
        complete_lore=comp.get("lore", ""),
        complete_effects=dict(comp.get("effects", {})),
        complete_set_flags=_str_list(comp, "set_flags", f"{ctx} [complete]"),
        complete_clear_flags=_str_list(comp, "clear_flags", f"{ctx} [complete]"),
        complete_set_world_flags=_str_list(comp, "set_world_flags", f"{ctx} [complete]"),
        complete_give_items=_str_list(comp, "give_items", f"{ctx} [complete]"),
        complete_found_settlement=comp.get("found_settlement", ""),
        complete_announce=comp.get("announce", ""),
    )
    _check_effects(quest.complete_effects, f"{ctx} [complete]")
    return quest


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
