"""Runtime game state and the rules that mutate it.

Unlike `model.py` (immutable content loaded from TOML), these structures
change during play. Randomness is *seeded* and reproducible: every roll
comes from a character's `creation_seed` (or, later, a world seed), so a
given state plus seed always produces the same result — never a bare
`random()`.
"""

from __future__ import annotations

import base64
import random
import re
import secrets as _secrets
from dataclasses import dataclass, field

from .model import (
    STATS, Adventure, Campaign, Chapter, CharacterStart, Faction, Location, Monster,
    Npc, NpcPlacement, Origin, Quest, Settlement,
)

# An effect is "<sign><value>", value being an integer or NdM dice.
# Groups: sign, dice count (may be empty => 1), dice faces, flat integer.
_EFFECT_RE = re.compile(r"^([+-]?)(?:(\d*)d(\d+)|(\d+))$")


# --- Character ---------------------------------------------------------

@dataclass
class Character:
    """A player's character: runtime state, mutated during play.

    `max_hp`/`gold`/`attack`/`hit_chance` are the live stats. `backstory`
    accumulates the events chosen during creation; `description` is the
    player's own words. `creation_seed` makes creation rolls reproducible.
    """
    name: str
    origin: str = ""
    description: str = ""
    backstory: list[str] = field(default_factory=list)
    max_hp: int = 0
    hp: int = 0
    gold: int = 0
    attack: int = 0
    hit_chance: int = 0
    stealth: int = 0
    perception: int = 0
    initiative: int = 0
    location: str = ""
    inventory: list[str] = field(default_factory=list)
    creation_seed: int = 0
    adventure: str = ""            # id of the adventure they were admitted to ("" = in the world)
    flags: set[str] = field(default_factory=set)
    #  Earned markers, set by content (a prologue, an NPC, an interaction) and read by
    #  `flag.<name>` conditions. The engine never decides *how* a flag is earned — that
    #  is exactly what lets each adventure design its own idiosyncratic hook.
    #  Reputation is a naming convention on these, not a separate system: a
    #  `rep.*` flag is raised/cleared by content and read by content; the
    #  engine only remembers.
    quests: dict[str, "QuestProgress"] = field(default_factory=dict)
    #  Sidequest tracking, by quest id. Progress is per character; a group
    #  quest reads `world.*` flags, whose state everyone shares.
    faction: str = ""
    #  The one faction this character belongs to ("" = none). Exclusive by
    #  design (§6: one settlement slot forces choosing); joined, left and
    #  switched only through content (`join_faction`/`leave_faction` options,
    #  gated by whatever conditions the designer wrote).
    equipped: dict[str, str] = field(default_factory=dict)
    #  slot -> item id (see model.EQUIPMENT_SLOTS). Equipping never removes
    #  the item from the inventory: it stays carried, marked as in use.
    sneaking: bool = False
    noticed_by: set[str] = field(default_factory=set)
    #  The awareness layer, soft by design: sneaking hides you from broadcasts,
    #  `mirar` and monster targeting — never from authorization (you ARE in the
    #  room and may act). `noticed_by` holds the entity ids (player nodes and
    #  npc ids; a monster that notices discovers you outright instead) whose
    #  perception beat your stealth at entry. Acting in public, or being hit,
    #  reveals you.

    @property
    def alive(self) -> bool:
        return self.hp > 0

    def drop_stealth(self) -> None:
        """Silently stop hiding. For engine relocations (chapter transitions,
        being sent home, admission) where hiding can't meaningfully carry
        over; the announced path is `stealth.reveal`, which broadcasts."""
        self.sneaking = False
        self.noticed_by = set()


def new_character(name: str, start: CharacterStart, *, seed: int) -> Character:
    """Build a character from the campaign's starting values, at full hp.

    The description defaults to the campaign fallback; the creation flow may
    replace it with the player's own text.
    """
    return Character(
        name=name,
        description=start.default_description,
        max_hp=start.max_hp, hp=start.max_hp,
        gold=start.gold, attack=start.attack, hit_chance=start.hit_chance,
        stealth=start.stealth, perception=start.perception,
        initiative=start.initiative,
        creation_seed=seed,
    )


def full_heal(character: Character) -> None:
    """Set current hp back to max_hp."""
    character.hp = character.max_hp


def character_rng(character: Character) -> random.Random:
    """A deterministic RNG seeded from the character's creation seed."""
    return random.Random(character.creation_seed)


# --- Effects -----------------------------------------------------------

def roll_effect(expr: str, rng: random.Random) -> int:
    """Evaluate an effect expression to a signed integer delta.

    "+2" -> 2, "-1" -> -1, "+1d4" -> 1..4, "2d6" -> 2..12. Dice are rolled
    with `rng`, so a given seed always yields the same result. Raises
    ValueError on a malformed expression.
    """
    m = _EFFECT_RE.match(expr.strip())
    if not m:
        raise ValueError(f"malformed effect expression: {expr!r}")
    sign, dice_count, dice_faces, flat = m.groups()
    if flat is not None:
        value = int(flat)
    else:
        count = int(dice_count) if dice_count else 1
        faces = int(dice_faces)
        value = sum(rng.randint(1, faces) for _ in range(count))
    return -value if sign == "-" else value


def roll_effects(effects: dict[str, str], rng: random.Random) -> dict[str, int]:
    """Evaluate every effect expression to its concrete delta, in one pass.

    Rolling BEFORE applying lets a payment be checked against the purse and
    refused whole (Marco's rule: no transaction may take more than you have —
    it fails and you try again). A refused attempt still consumed its dice
    draw; that's fine — the stream position is state, and a retry is a new
    attempt, not a replay. Sorted order keeps a given seed reproducible."""
    return {stat: roll_effect(effects[stat], rng) for stat in sorted(effects)}


def apply_rolled(character: Character, rolled: dict[str, int]) -> None:
    """Apply concrete deltas (already rolled) to a character's stats."""
    for stat, delta in rolled.items():
        if stat not in STATS:
            raise ValueError(f"unknown stat: {stat}")
        setattr(character, stat, getattr(character, stat) + delta)


def apply_effects(character: Character, effects: dict[str, str], rng: random.Random) -> None:
    """Roll and apply stat effects in one go — literally the composition of
    `roll_effects` + `apply_rolled` (same sorted draw order, same unknown-stat
    ValueError), for callers with no purse check to make in between."""
    apply_rolled(character, roll_effects(effects, rng))


# --- Pending interactions ---------------------------------------------

@dataclass
class PendingCreation:
    """A character being built through the guided origin flow.

    Only serializable data is kept — no live RNG. The rolls are replayed
    from `seed` over the chosen options' `effects` when creation finalizes,
    so the whole character is reproducible from the seed and the choices.
    `shown` maps the player's numbered answer onto the options actually
    displayed (options may be condition-hidden); `flags`/`items` accumulate
    the non-stat consequences to grant at finalize.
    """
    name: str
    seed: int
    stage: str = "choose_origin"   # choose_origin -> step -> describe -> (finalize)
    description: str = ""
    origin: str | None = None
    step: str | None = None
    shown: list[int] = field(default_factory=list)      # displayed option indices at `step`
    effects: list[dict] = field(default_factory=list)   # chosen options' effects, in order
    backstory: list[str] = field(default_factory=list)  # chosen options' lore, in order
    flags: list[str] = field(default_factory=list)      # chosen options' set_flags, in order
    items: list[str] = field(default_factory=list)      # chosen options' give_items, in order
    world_flags: list[str] = field(default_factory=list)   # chosen options' set_world_flags
    quest_ids: list[str] = field(default_factory=list)  # chosen options' give_quest grants
    channel_ids: list[str] = field(default_factory=list)   # chosen options' give_channel grants


@dataclass
class SecretChannelState:
    """A secret channel's living half: the key currently in force and the node
    ids it was delivered to. `psk` is minted with REAL entropy (`secrets`) —
    the one deliberate exception to the seeded-RNG rule: gameplay dice must be
    reproducible from the world seed, but a key derivable from the seed would
    be no secret. The key never affects a game-logic outcome, so determinism
    of play is untouched. Only serializable data."""
    psk: str = ""
    holders: set[str] = field(default_factory=set)


def mint_psk() -> str:
    """A fresh 32-byte (AES256) channel key, base64 — what the player pastes
    into the radio app. Real entropy on purpose; see SecretChannelState."""
    return base64.b64encode(_secrets.token_bytes(32)).decode()


@dataclass
class QuestProgress:
    """Where a character stands in one sidequest: the index of the objective
    they are on, and whether the quest is finished. Only serializable data."""
    objective: int = 0
    done: bool = False


@dataclass
class PendingDialogue:
    """A dialogue interaction in progress: an NPC conversation or an adventure
    prologue, walked one DM at a time.

    `shown` holds the indices (into the step's full option list) that were
    displayed — options may be hidden by conditions, and the state can shift
    between prompt and answer (a channel action may grant an item), so the
    player's number must map onto what they actually *saw*, not onto a fresh
    evaluation. `location` binds the dialogue to the room it began in — NPC
    talks and prologues alike: walking away ends it ("" = unbound; nothing
    uses that today, it exists for DM-only flows like the tutorial). Only
    serializable data.
    """
    kind: str                        # "npc" | "prologue"
    source: str                      # npc id, or adventure id for a prologue
    step: str
    shown: list[int] = field(default_factory=list)
    location: str = ""
    mode: str = ""
    #  "" = private (by DM, the default); "scene" = a public scene this player
    #  is voicing (narration on the room's channel); "decision" = this player's
    #  own answer to a scene's decision point (Marco, playtest 2026-09-24).


@dataclass
class MonsterInstance:
    """A monster in play: its live hp and location, plus the combat stats
    copied from its definition."""
    id: str
    name: str
    hp: int
    location: str
    damage: int
    hit_chance: int
    loot_gold: int
    perception: int = 0
    initiative: int = 0
    on_noticing: str = "shout"

    @property
    def alive(self) -> bool:
        return self.hp > 0


@dataclass
class CombatState:
    """A turn-based combat in a location. `order` lists combatant ids (player
    node ids and monster ids); `current` indexes whose turn it is. `deadline`
    is when the current player's turn expires; `reminders` counts the staggered
    re-announcements already sent (0..2). Only serializable data."""
    location: str
    order: list[str]
    current: int = 0
    deadline: float = 0.0
    reminders: int = 0
    adventure: str = ""
    #  The instance this fight belongs to. Rooms are named per-adventure, so two
    #  bundles can both call a room "cripta"; resolving creatures by room id alone
    #  would let a blow in one adventure kill the other's monster.


# --- Running adventures ------------------------------------------------

def monsters_for_chapter(adventure: Adventure, chapter_id: str,
                         bestiary: dict[str, Monster]) -> dict[str, MonsterInstance]:
    """Instantiate the creatures a chapter places.

    The *definition* comes from the bestiary (or the adventure's own inline
    overrides); the *placement* comes from the chapter's encounters. Placing the
    same creature id twice in one chapter is not supported yet — the second
    placement would collapse onto the first.
    """
    out: dict[str, MonsterInstance] = {}
    for e in adventure.chapters[chapter_id].encounters:
        defn = adventure.monsters.get(e.monster) or bestiary.get(e.monster)
        if defn is None:
            continue                      # the loader validates this; be defensive at runtime
        out[e.monster] = MonsterInstance(
            id=e.monster, name=defn.name, hp=defn.hp, location=e.location,
            damage=defn.damage, hit_chance=defn.hit_chance, loot_gold=defn.loot_gold,
            perception=defn.perception, initiative=defn.initiative,
            on_noticing=defn.on_noticing)
    return out


@dataclass
class RosterEntry:
    """One admitted member's membership record: where in the world they came
    from (`home` — where the adventure puts them back when it ends) and which
    door the hook let them in by (`door` — the room their prologue chose;
    content can later read it: the two doors are two dramatic approaches)."""
    home: str
    door: str = ""


@dataclass
class AdventureInstance:
    """A running adventure: which bundle, where its story stands, the creatures
    it has in play, and who was admitted through its hook.

    Membership is per-player and *earned*: holding the channel key only lets you
    **hear** the adventure — only passing the hook puts you on this roster, which
    is what the engine checks before placing you or giving you a turn.
    """
    adventure: Adventure
    current_chapter: str
    monsters: dict[str, MonsterInstance] = field(default_factory=dict)
    flags: set[str] = field(default_factory=set)
    #  This adventure's own state ("the goblin is dead", "the timer ran out"), raised by
    #  engine events the content declared (`on_death`, `on_all_down`) and read by the
    #  chapters' `flag.<name>` conditions. Distinct from a Character's personal flags,
    #  which are what open an adventure's entry hook.
    roster: dict[str, RosterEntry] = field(default_factory=dict)
    #  node id -> membership record. Its keys are the membership.

    @property
    def id(self) -> str:
        return self.adventure.id

    @property
    def members(self) -> list[str]:
        """Node ids admitted through the hook."""
        return list(self.roster)

    def chapter(self) -> Chapter:
        return self.adventure.chapters[self.current_chapter]

    def locations(self) -> list[str]:
        """The rooms active in this adventure's current chapter."""
        return list(self.chapter().locations)


# --- World state -------------------------------------------------------

@dataclass
class WorldState:
    """The mutable state of a running game.

    Two halves, mirroring the content: the **world** is always active (a flat
    map that never ends), and zero or more **adventures** run on top of it, each
    an instance with its own chapter cursor, creatures and roster. A character
    is in the world unless it was admitted to an adventure.

    `world_seed` + `seed_counter` deterministically mint a fresh per-character
    creation seed, so a whole session is reproducible from the world seed.
    """
    campaign: Campaign
    characters: dict[str, Character] = field(default_factory=dict)
    origins: dict[str, Origin] = field(default_factory=dict)
    adventures: dict[str, Adventure] = field(default_factory=dict)   # bundles available to run
    bestiary: dict[str, Monster] = field(default_factory=dict)       # creature definitions
    npcs: dict[str, Npc] = field(default_factory=dict)               # people definitions
    quests: dict[str, Quest] = field(default_factory=dict)           # sidequest definitions
    factions: dict[str, Faction] = field(default_factory=dict)       # faction registry
    secrets: dict[str, SecretChannelState] = field(default_factory=dict)
    #  Live secret-channel state by channel id (see SecretChannelState); the
    #  declarations live in campaign.secret_channels — and founded settlements
    #  keep their channel state here too, keyed by settlement id.
    founded: list[str] = field(default_factory=list)
    #  Settlement ids activated by play, in founding order (order IS the slot
    #  assignment, so it must survive a restart deterministically). This is
    #  the world's mutable topology: these rooms exist because players made
    #  them exist.
    running: dict[str, AdventureInstance] = field(default_factory=dict)   # live instances by id
    pending: dict[str, "PendingCreation | PendingDialogue"] = field(default_factory=dict)
    shop_stock: dict[str, int] = field(default_factory=dict)      # live count of finite-stock items
    combats: dict[str, CombatState] = field(default_factory=dict)        # active combats by location
    flags: set[str] = field(default_factory=set)
    #  WORLD flags: the persistent, shared state of the world itself, read by
    #  `world.<name>` conditions anywhere (options, entry hooks, story edges,
    #  quest objectives) and raised by content (`set_world_flags` on options
    #  and chapters). This — not a graph — is how the overarching story is
    #  recorded: the sequence of adventures that ran leaves its marks here.
    world_seed: int = 0
    seed_counter: int = 0
    combat_counter: int = 0
    dialogue_counter: int = 0
    raid_counter: int = 0
    stealth_counter: int = 0
    raid_next: dict[str, float] = field(default_factory=dict)
    #  When each raid next passes (host clock). NOT persisted — like turn
    #  deadlines, wall-clock schedules are re-armed by the new process after
    #  a restart; only `raid_counter` (the seeded stream position) survives.
    max_running: int = 1
    #  How many adventures may run at once. It is a plain number, not a channel
    #  import, so the engine stays transport-agnostic — the host sets it from its
    #  own slot budget. Beyond it, two adventures would be handed the same
    #  physical channels and one's commands would vanish.

    # --- host-provided operational config, NOT game state -----------------
    # These two are set by the host at runtime and are deliberately excluded
    # from the save: they describe the *deployment* (this node, these radios),
    # not the world, so they travel with the node rather than with the game.
    blocked: set[str] = field(default_factory=set)
    #  Node ids whose messages the engine ignores entirely. The list lives in a
    #  host config file; the *check* lives in the engine so the game state is
    #  protected no matter which transport delivered the message.
    location_labels: dict[str, str] = field(default_factory=dict)
    #  location id -> the radio-channel name currently carrying that room. The
    #  engine treats labels as opaque text to show next to a room's name (the
    #  stock app has no idea which channel a room rides, so the DM says it);
    #  only the host knows real channels, and refreshes this on every remap.

    # --- conversational memory, NOT game state (a restart losing it is fine) ---
    last_burst: dict[str, list[str]] = field(default_factory=dict)
    #  node -> the packets of the last DM burst sent to it, for `repetir`.
    last_command: dict[tuple[str, str], str] = field(default_factory=dict)
    #  (node, medium) -> the last command text it sent that way, for `!!`.
    scene_deadlines: dict[str, float] = field(default_factory=dict)
    #  room -> when its public scene's voice lapses (then anyone may answer).
    #  Wall-clock, so never saved: a restored scene gets a fresh clock.
    scene_lapsed: set[str] = field(default_factory=set)
    #  rooms whose lapse was already announced (said once, not every second).

    @classmethod
    def new(cls, campaign: Campaign, origins: dict[str, Origin] | None = None, *,
            adventures: dict[str, Adventure] | None = None,
            bestiary: dict[str, Monster] | None = None,
            npcs: dict[str, Npc] | None = None,
            quests: dict[str, Quest] | None = None,
            factions: dict[str, Faction] | None = None,
            world_seed: int = 0) -> "WorldState":
        """Start a fresh game: the world is live, no adventure is running yet."""
        stock: dict[str, int] = {}
        if campaign.shop:
            stock = {it.id: it.stock for it in campaign.shop.items if it.stock is not None}
        return cls(campaign=campaign, origins=origins or {}, adventures=adventures or {},
                   bestiary=bestiary or {}, npcs=npcs or {}, quests=quests or {},
                   factions=factions or {}, shop_stock=stock, world_seed=world_seed)

    # --- adventures ----------------------------------------------------
    def start_adventure(self, adventure_id: str) -> AdventureInstance | None:
        """Instantiate an adventure at its start chapter (idempotent).

        Returns None when every slot is already taken — see `max_running`."""
        if adventure_id in self.running:
            return self.running[adventure_id]
        if len(self.running) >= self.max_running:
            return None                # no free slot: refuse rather than share channels
        adventure = self.adventures[adventure_id]
        inst = AdventureInstance(
            adventure=adventure, current_chapter=adventure.start_chapter,
            monsters=monsters_for_chapter(adventure, adventure.start_chapter, self.bestiary))
        self.running[adventure_id] = inst
        return inst

    def condition_met(self, char: Character | None, cond: str) -> bool:
        """THE condition evaluator — options, entry hooks, quest objectives and
        (for `world.*`) story edges all resolve through here, so a condition
        means exactly one thing everywhere content can write one.

        The DSL: `flag.<name>` reads the character's flags, `has.<item>` their
        inventory, `world.<name>` the world's shared flags, `quest.<id>` whether
        they finished that sidequest, `faction.<id>` their affiliation
        (`faction.none` = unaffiliated), and `hitos.<category>.<n>` whether
        they hold at least n milestone flags (`hito.<category>.*` — Marco's
        braided-progression design: content declares milestones freely, and
        the world reacts to accumulated WEIGHT per category, so thresholds
        tier content by stage: 3 reads "novice", 20 reads "veteran"). An
        unknown verb is false, so content may carry aspirational conditions
        (`settlement.*` before settlements exist) that simply never fire.

        `not.<condition>` negates any of them (`not.flag.acepte_el_encargo`):
        the playtest needed "offer the job only to who hasn't taken it" and
        "play the main adventure once". Note the asymmetry: an unknown verb is
        false, so `not.<unknown>` is TRUE — the loader warns on both."""
        verb, _, arg = cond.partition(".")
        if verb == "not":
            return not self.condition_met(char, arg)
        if verb == "world":
            return arg in self.flags
        if char is None:
            return False
        if verb == "flag":
            return arg in char.flags
        if verb == "has":
            return arg in char.inventory
        if verb == "quest":
            progress = char.quests.get(arg)
            return progress is not None and progress.done
        if verb == "faction":
            # `faction.none` reads "belongs to no faction" — the DSL has no
            # negation, and recruitment options need a way to show themselves
            # only to the unaffiliated.
            return char.faction == ("" if arg == "none" else arg)
        if verb == "settlement":
            return arg in self.founded
        if verb == "hitos":
            category, _, count = arg.rpartition(".")
            if not category or not count.isdecimal():
                # isdecimal, not isdigit: '²'.isdigit() is True but int('²')
                # raises — a pasted superscript must read false, not crash.
                return False               # malformed reads as unknown: false
            prefix = f"hito.{category}."
            return sum(1 for f in char.flags if f.startswith(prefix)) >= int(count)
        return False

    def may_enter(self, node: str, adventure_id: str) -> bool:
        """Whether this player has earned an adventure's hook.

        Content sets the state however it likes — a prologue, an NPC,
        witnessing a theft — and the engine only checks the declared
        conditions. That is what lets every adventure design its own
        idiosyncratic entry without the engine knowing anything about it.
        """
        char = self.characters.get(node)
        adventure = self.adventures.get(adventure_id)
        if char is None or adventure is None or not adventure.entry:
            return False
        return all(self.condition_met(char, c) for c in adventure.entry)

    def admit(self, node: str, adventure_id: str, *, at: str | None = None,
              force: bool = False) -> AdventureInstance | None:
        """Put a player into an adventure — **only if they earned its hook**.

        This is the gate the whole entry design rests on: holding the channel key
        lets you *hear* an adventure, but the engine places you, gives you a turn
        and counts you as a member only from this roster. Returns None when the
        hook has not been earned. `force` is for a GM/admin override, never for
        the normal path. `at` is the entry point the prologue chose — recorded on
        the roster as the member's door, so content can later ask who came in
        which way.
        """
        if not force and not self.may_enter(node, adventure_id):
            return None
        char = self.characters[node]
        if char.adventure and char.adventure != adventure_id:
            return None       # membership is exclusive: leave one adventure before another
        inst = self.start_adventure(adventure_id)
        if inst is None:
            return None                              # no free adventure slot right now
        # On a re-admission (content may run a member through another door) the
        # original home is kept: char.location is an adventure room by then,
        # and recording it as home would strand them there when the adventure
        # ends — and poison the save (home must be a world room).
        prior = inst.roster.get(node)
        home = prior.home if prior else char.location
        char.adventure = adventure_id
        rooms = inst.locations()
        char.location = at if at in rooms else (rooms[0] if rooms else char.location)
        char.drop_stealth()             # you walk in through a door, seen
        inst.roster[node] = RosterEntry(home=home, door=char.location)
        return inst

    def leave_adventure(self, node: str) -> str:
        """One member walks out of their adventure (`abandonar`): off the
        roster, back to the world room they entered from. The instance is
        torn down if nobody is left in it. Returns that home room."""
        char = self.characters[node]
        inst = self.running.get(char.adventure)
        entry = inst.roster.pop(node, None) if inst else None
        home = entry.home if entry and entry.home else self.spawn
        char.adventure = ""
        char.location = home
        char.drop_stealth()
        if inst is not None and not inst.roster:
            self.running.pop(inst.id, None)
        return home

    def send_home(self, inst: AdventureInstance, *, to: str = "") -> None:
        """End an adventure: its members return to the world and the instance is
        torn down (freeing its channel slots).

        `to` is the room this particular ending stages them in — victory can leave
        them in the plaza as heroes while defeat dumps them in the tavern. If it
        names no real world room, each member returns to where they entered from.
        """
        dest = to if to in self.campaign.world.locations else ""
        for node, entry in inst.roster.items():
            char = self.characters.get(node)
            if char is not None:
                char.adventure = ""
                char.location = dest or entry.home
                char.drop_stealth()     # the ending stages everyone openly
        self.running.pop(inst.id, None)

    def instance_of(self, node: str) -> AdventureInstance | None:
        """The adventure a player was admitted to, if any."""
        char = self.characters.get(node)
        if char is None or not char.adventure:
            return None
        return self.running.get(char.adventure)

    def channel_label(self, location: str) -> str | None:
        """The radio name a player must use to act in `location`.

        An active adventure room rides the frequency matching its position in
        the current chapter (the same order the host allocates slots in), named
        `<adventure_channel><n>`: derivable from content alone, so it can never disagree
        with what the radios were provisioned with. Everything else (world
        rooms, settlements) keeps the host-provided label."""
        for inst in self.running.values():
            rooms = inst.locations()
            if location in rooms:
                return self.campaign.frequency(rooms.index(location), inst.adventure)
        return self.location_labels.get(location)

    def instance_for(self, char: Character) -> AdventureInstance | None:
        """The adventure a character is inside — the only safe way to resolve
        their rooms, since room ids are local to each bundle."""
        return self.running.get(char.adventure) if char.adventure else None

    def instance_at(self, location: str) -> AdventureInstance | None:
        """The running adventure whose current chapter holds this location."""
        for inst in self.running.values():
            if location in inst.locations():
                return inst
        return None

    def monsters_at(self, location: str) -> list[MonsterInstance]:
        """Creatures standing in a location (only adventures place creatures)."""
        inst = self.instance_at(location)
        return [m for m in inst.monsters.values() if m.location == location] if inst else []

    def _stream(self, tag: str, counter_attr: str) -> random.Random:
        """One draw's worth of seeded randomness from a named stream.

        THE determinism mechanism, in one place: seed string `seed:tag:n`,
        counter bumped exactly once per draw. Each stream's counter is its
        own persisted field, so the save format doesn't care that the
        mechanism is shared."""
        n = getattr(self, counter_attr)
        setattr(self, counter_attr, n + 1)
        return random.Random(f"{self.world_seed}:{tag}:{n}")

    def equipped_item(self, char: Character, slot: str):
        """The shop item `char` has on in `slot`, or None. Only while still
        carried: an item that left the inventory stops counting, whatever
        took it."""
        item_id = char.equipped.get(slot)
        if not item_id or item_id not in char.inventory or not self.campaign.shop:
            return None
        return self.campaign.shop.by_id().get(item_id)

    def attack_of(self, char: Character) -> int:
        """The damage a blow deals: ATQ plus the equipped weapon's `damage`."""
        weapon = self.equipped_item(char, "arma")
        return char.attack + (int(weapon.props.get("damage", 0)) if weapon else 0)

    def combat_roll(self, sides: int) -> int:
        """A deterministic combat die roll (1..sides), advancing the combat stream."""
        return self._stream("combat", "combat_counter").randint(1, sides)

    def stealth_roll(self, sides: int) -> int:
        """A deterministic perception-contest die (1..sides), advancing the
        stealth stream — one draw per observer, reproducible from the seed."""
        return self._stream("stealth", "stealth_counter").randint(1, sides)

    def dialogue_rng(self) -> random.Random:
        """A fresh deterministic RNG for one dialogue choice's effects.

        Dialogue effects apply immediately (unlike creation, which replays its
        rolls from the character seed at finalize), so each choice draws from
        its own seeded stream — the persisted counter makes a session
        reproducible from the world seed, same as combat."""
        return self._stream("dialogue", "dialogue_counter")

    def raid_rng(self) -> random.Random:
        """One raid decision's worth of randomness (jitter, victims, dice)."""
        return self._stream("raid", "raid_counter")

    def npcs_for(self, char: Character) -> list[Npc]:
        """The NPCs this character can see and talk to.

        Resolved through the character's own context — the adventure they are
        inside, or the world — because room ids may collide across bundles
        (the same reason CombatState carries its adventure): a bare room-id
        lookup could surface a world NPC inside an adventure room of the same
        name."""
        if char.adventure:
            inst = self.running.get(char.adventure)
            placements: list[NpcPlacement] = inst.chapter().npcs if inst else []
        else:
            placements = self.campaign.npcs
        return [self.npcs[p.npc] for p in placements
                if p.location == char.location and p.npc in self.npcs]

    def next_seed(self) -> int:
        """Mint a fresh, deterministic per-character creation seed."""
        seed = random.Random(f"{self.world_seed}:{self.seed_counter}").randrange(2 ** 31)
        self.seed_counter += 1
        return seed

    def location(self, location_id: str) -> Location | None:
        """Resolve a room by id, wherever it lives: the world's map, or the rooms
        a running adventure brought with it. Rendering must not care which half
        of the content a room came from."""
        loc = self.campaign.locations.get(location_id)
        if loc is not None:
            return loc
        if location_id in self.founded:
            s = self.campaign.settlements.get(location_id)
            if s is not None:
                return Location(id=s.id, name=s.name, description=s.description)
        for inst in self.running.values():
            loc = inst.adventure.locations.get(location_id)
            if loc is not None:
                return loc
        return None

    def forget(self, node: str) -> None:
        """Drop a node from every adventure roster.

        Called when a character is replaced. It must clear **both** the roster and
        any turn order: a reborn character left in `combat.order` still reads as a
        live combatant, so the fight would announce turns for someone standing in
        another room and `_live_players` would never go false — the very stranding
        this is here to prevent.
        """
        for inst in self.running.values():
            inst.roster.pop(node, None)
        for char in self.characters.values():
            char.noticed_by.discard(node)   # the successor never rolled perception
        for combat in self.combats.values():
            if node not in combat.order:
                continue
            i = combat.order.index(node)
            combat.order.remove(node)
            if not combat.order:
                continue
            if i < combat.current:          # keep the turn pointer on the same combatant
                combat.current -= 1
            combat.current %= len(combat.order)

    def occupants(self, location: str) -> list[Character]:
        """Characters currently present in a location."""
        return [c for c in self.characters.values() if c.location == location]

    @property
    def world_locations(self) -> list[str]:
        """The persistent world's rooms — always active, for everyone.

        Static content first, then the settlements play has founded, in
        founding order: the world's topology is additive, and the order is
        part of the state (it decides physical slot assignment)."""
        return list(self.campaign.world.locations) + list(self.founded)

    @property
    def spawn(self) -> str:
        """Where a new character is born: the world's declared spawn, or its first room."""
        world = self.campaign.world
        return world.spawn or (world.locations[0] if world.locations else "")

    def locations_for(self, char: Character) -> list[str]:
        """Where this character may currently move: their adventure's active
        rooms while they are inside one, the persistent world otherwise."""
        inst = self.running.get(char.adventure) if char.adventure else None
        return inst.locations() if inst else self.world_locations
