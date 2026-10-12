"""The content schema: the fixed shape of everything a campaign declares.

Concrete values live in the TOML files under content/; engine/loader turns
them into these dataclasses, and every engine module reads them. Content
does not change during play — runtime state (characters, running
adventures, pending conversations, turns) lives in engine/state.py and
refers to content by id.

The classes are plain data; the few methods here only derive a value from
the content itself (a frequency's radio name, the shop in a room), never
touch runtime state.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Numeric character stats — the single source of truth shared by the schema,
# the loader's validation, and the runtime effect system. stealth/perception/
# initiative joined on 2026-07-24 (the one planned opening of the character
# model); being here makes them tradeable by origins/options/quests for free.
STATS = ("max_hp", "gold", "attack", "hit_chance", "stealth", "perception",
         "initiative")

# The stats a parley's opposed roll (`check = { you, vs }`) may pit against
# each other: the player's fighting stats (their pools, hp and gold, are not
# skills), and the creature's (engine/interaction.py reads them by name).
PLAYER_CHECK_STATS = tuple(s for s in STATS if s not in ("max_hp", "gold"))
CREATURE_CHECK_STATS = ("damage", "hit_chance", "perception", "initiative")

# The channel budget is a game rule, not a radio detail: a scarce few rooms
# concentrate the players (DESIGN: the world holds 3, an adventure's chapter
# 2, a faction's settlement 1). The engine knows the COUNTS; which physical
# slot carries each is the host's and the radio's business.
WORLD_ROOMS = 3
ADVENTURE_FREQUENCIES = 2

# How a creature's stance shifts who it goes for (`FactionStance.targeting`,
# `StanceRule.targeting`): struck first, struck only when nobody else stands,
# or the plain initiative order.
TARGETING_NORMAL = ""
TARGETING_PREFER = "prefer"
TARGETING_AVOID = "avoid"
TARGETINGS = (TARGETING_NORMAL, TARGETING_AVOID, TARGETING_PREFER)

# What an observer does on catching a sneaker (`Monster.on_noticing`,
# `Npc.on_noticing`): keep it to itself, raise the alarm, or pounce.
# NPCs don't fight, so they only get the first two.
NOTICING_QUIET = "quiet"
NOTICING_SHOUT = "shout"
NOTICING_ATTACK = "attack"
MONSTER_NOTICINGS = (NOTICING_SHOUT, NOTICING_QUIET, NOTICING_ATTACK)
NPC_NOTICINGS = (NOTICING_SHOUT, NOTICING_QUIET)

# What a creature does when a parley ends (`InteractionOption.creature`,
# `.fail_creature`): leaves the room, or strikes first. "" = nothing.
CREATURE_STAYS = ""
CREATURE_RETREATS = "retreats"
CREATURE_ATTACKS = "attacks"
CREATURE_OUTCOMES = (CREATURE_STAYS, CREATURE_RETREATS, CREATURE_ATTACKS)

# Effects may also name `hp` — the CURRENT hit points, not a stat a
# character is built from (Marco, 2026-09-30: a potion, or an NPC healer).
# Applying it never goes past max_hp, and outside a fight never below 1
# (engine/grants.py): a conversation does not kill.
HP = "hp"
EFFECT_STATS = STATS + (HP,)

# What equipment may add to while it is worn (`[[items]] bonus = { attack = 4 }`).
# Every game-logic read of them goes through `WorldState.stat_of`, so a bonus
# counts everywhere at once. Today the same stats a parley check rolls, but
# its own list on purpose: widening what a check may roll must not quietly
# widen what equipment may add to (or the reverse, e.g. a defence stat).
BONUS_STATS = ("attack", "hit_chance", "stealth", "perception", "initiative")

# Defaults for what content may leave out — here once, read by the
# dataclasses below and by the loader alike.
DEFAULT_TURN_LIMIT = 120              # seconds a combat turn lasts
DEFAULT_ADVENTURE_CHANNEL = "aventura"
DEFAULT_LANGUAGE = "es"                # the alpha runs in Costa Rica (engine/vocab.py)
DEFAULT_RAID_CHANCE = 50              # % per present character
DEFAULT_RAID_AMOUNT = "1d6"           # gold taken


# --- World and campaign ------------------------------------------------

@dataclass
class Location:
    """A place in the world. A location *is* a shared channel: the players
    present there hear and coordinate with each other. `id` is the machine
    key; `name`/`description` are shown to players."""
    id: str
    name: str
    description: str = ""


@dataclass
class World:
    """The **open-ended** half: a flat, persistent map of locations that always
    exist. No story graph, no chapters, no victory condition — the graph belongs
    to adventures. Its size is bounded by the world channel pool: each location
    is a channel that every player keeps configured."""
    locations: list[str] = field(default_factory=list)
    spawn: str = ""        # where new characters are born; empty = the first location

    @property
    def spawn_room(self) -> str:
        """Where a new character is born: the declared spawn, or the first room."""
        return self.spawn or (self.locations[0] if self.locations else "")


@dataclass
class CharacterStart:
    """The campaign's starting values: base stats shared by every character,
    plus a fallback description used when the player doesn't write their own.
    Per-player data (name, current hp, inventory…) is not here — it lives in
    runtime state."""
    max_hp: int
    gold: int
    attack: int
    hit_chance: int
    stealth: int = 0        # slipping in unseen (opposed by perception)
    perception: int = 0     # noticing who slips in
    initiative: int = 0     # a fight's turn order (engine/combat.py rolls d20 + this)
    default_description: str = ""


@dataclass
class Item:
    """An entry of the campaign's item registry (`items/*.toml`): everything
    a character can carry. Every place content names an item — a gift, a
    trade, a shop, loot, a raid — names one of these ids; an item may exist
    without being sold anywhere (a trophy).

    Two optional natures (Marco, 2026-09-24/30), never both: EQUIPMENT has a
    `slot` (one of the campaign's `[equipment] slots`) and adds its `bonus`
    to the wearer's stats while worn (`equipar`); a USABLE has a `use` block
    — the option vocabulary, gated by its `conditions` — applied by `usar`,
    and spent unless `consumed` is false."""
    id: str
    name: str
    description: str = ""
    slot: str = ""                                        # "" = not equipment
    bonus: dict[str, int] = field(default_factory=dict)   # BONUS_STATS -> amount
    use: InteractionOption | None = None
    consumed: bool = True


@dataclass
class ShopOffer:
    """One line of a shop: an item it sells (at `price`, `stock` copies in
    content — the live count is runtime state; None = unlimited) or buys
    (at `price`; `stock` unused)."""
    item: str
    price: int
    stock: int | None = None


@dataclass
class Shop:
    """A shop, standing in one room (a world room, a settlement or an
    adventure room): what it sells (`comprar`) and what it buys (`vender`).
    A shop that declares no `buys` buys nothing."""
    id: str
    location: str
    sells: list[ShopOffer] = field(default_factory=list)
    buys: list[ShopOffer] = field(default_factory=list)

    def selling(self) -> dict[str, ShopOffer]:
        """What it sells, by item id."""
        return {o.item: o for o in self.sells}

    def buying(self) -> dict[str, ShopOffer]:
        """What it buys, by item id."""
        return {o.item: o for o in self.buys}


@dataclass
class Campaign:
    """A whole campaign: the persistent world and its locations, the starting
    values, the item registry (its `items/` folder, loaded with it), the
    equipment slots and the shops, and what lives in the world (people,
    raids, keyed channels, settlements). Adventures, NPC definitions, quests
    and factions are separate files, loaded next to it (engine/loader.Content).

    `id` is the machine key a save file names to declare which campaign it
    belongs to. It is deliberately separate from `name` (human text, freely
    editable) and from the file name (renaming the file must not orphan
    saves)."""
    id: str
    name: str
    description: str
    key_phrase: str                   # -> the readable PSK of the public channels
    world: World
    locations: dict[str, Location]    # the world's rooms
    character_start: CharacterStart
    items: dict[str, Item] = field(default_factory=dict)       # the item registry
    # The kinds of equipment this campaign has (`[equipment] slots`): one
    # worn item per slot. None declared = no equipment at all.
    equipment_slots: list[str] = field(default_factory=list)
    shops: dict[str, Shop] = field(default_factory=dict)
    npcs: list[NpcPlacement] = field(default_factory=list)   # who stands where in the world
    raids: list[Raid] = field(default_factory=list)          # bands that pass through
    secret_channels: dict[str, SecretChannel] = field(default_factory=dict)
    settlements: dict[str, Settlement] = field(default_factory=dict)
    turn_limit: int = DEFAULT_TURN_LIMIT   # seconds a combat turn lasts before it expires
    # Said to every character at birth, after the sheet: where to start (the
    # 2026-09-24 playtest: nothing told a new player the tutorial existed).
    welcome: str = ""
    language: str = DEFAULT_LANGUAGE   # the player-facing words the engine speaks (engine/vocab.py)
    # The adventure slots' radio names are `<adventure_channel>1`, `…2`,
    # shared by EVERY adventure and keyed with the campaign's own key (Marco,
    # 2026-09-24): a radio is provisioned once and plays any adventure. Never
    # named after a room (slots are recycled per chapter: `patio` would carry
    # the guarida and lie) nor after an adventure (`cuervo1` means nothing
    # in the next quest). The cost, accepted: a past party can listen in.
    adventure_channel: str = DEFAULT_ADVENTURE_CHANNEL

    def frequency(self, index: int, adventure: Adventure | None = None) -> str:
        """The radio name of the `index`-th adventure frequency (0-based):
        the adventure's own if it names them, else the campaign's generic."""
        if adventure is not None and adventure.channels:
            return adventure.channels[index]
        return f"{self.adventure_channel}{index + 1}"

    def adventure_key(self, adventure: Adventure | None = None) -> str:
        """The key phrase the adventure frequencies are provisioned with."""
        if adventure is not None and adventure.key_phrase:
            return adventure.key_phrase
        return self.key_phrase

    def item_ids(self) -> set[str]:
        """Every item id that exists in this campaign — what the loader and
        the save validation resolve "does this item exist" through."""
        return set(self.items)

    def shop_at(self, location: str) -> Shop | None:
        """The shop standing in `location`, if any (the loader allows one
        per room)."""
        return next((s for s in self.shops.values() if s.location == location), None)


# --- Adventures: creatures, stances, the chapter graph -----------------

@dataclass
class Monster:
    """What a creature **is** — its combat definition. Reusable across
    adventures: the bestiary says a goblin has 10 hp, an adventure's
    `Encounter` says where one stands. Swapping the bestiary reskins a setting
    without touching the stories told in it."""
    id: str
    name: str
    hp: int
    damage: int
    hit_chance: int
    loot_gold: int = 0
    # Items dropped for whoever lands the killing blow, like the gold.
    loot_items: list[str] = field(default_factory=list)
    perception: int = 0     # noticing a sneaking character
    initiative: int = 0
    # How this creature reacts when its perception beats a sneaker (Marco's
    # design: the reaction is content vocabulary, like `on_death`):
    # "shout" (default: a beast shrieks — public discovery), "quiet" (it saw
    # you and keeps it to itself: only the seen_by flag), "attack" (it
    # pounces: public discovery + combat, with the free surprise strike).
    on_noticing: str = NOTICING_SHOUT
    description: str = ""


@dataclass
class FactionStance:
    """How a creature treats members of one faction — the per-encounter,
    content-defined reading of affiliation (the whole point of factions
    having mechanical weight).

    `hit_mod` shifts the creature's hit chance against those members;
    `targeting` shifts who it goes for: "avoid" (attacked only when nobody
    else stands) or "prefer" (attacked first). Empty = normal order."""
    hit_mod: int = 0
    targeting: str = TARGETING_NORMAL


@dataclass
class StanceRule:
    """A CONDITIONAL stance: how a creature treats any character matching
    `when` (the shared DSL, AND) — Marco's braided progression closing the
    loop: standing earned anywhere becomes treatment here ("a common bandit
    won't touch someone with political weight"). Checked before the faction
    table (the specific beats the general); first matching rule wins."""
    when: list[str] = field(default_factory=list)
    hit_mod: int = 0
    targeting: str = TARGETING_NORMAL


@dataclass
class Encounter:
    """A monster *placed* somewhere in a chapter. Definition and placement are
    separate concerns: what a goblin **is** lives in the bestiary (reusable
    across adventures), where one **stands** lives here.

    `on_death` is the instance flag the engine raises when this creature dies.
    The engine reports the mechanical event; the content decides what it *means*
    — which is what lets an adventure end in something other than a battle.
    `factions` gives this placement its stance toward each faction — the same
    goblin can fear the militia in one adventure and serve it in another."""
    monster: str
    location: str
    on_death: str = ""
    factions: dict[str, FactionStance] = field(default_factory=dict)
    stances: list[StanceRule] = field(default_factory=list)


@dataclass
class Edge:
    """An edge of the story graph: which chapter it jumps to and under what
    conditions (a list means AND)."""
    to: str
    conditions: list[str] = field(default_factory=list)


@dataclass
class Chapter:
    """A story node. Declares the locations active during this chapter, what is
    placed in them, and the edges out of it. `terminal` marks an ending."""
    id: str
    title: str
    description: str = ""
    locations: list[str] = field(default_factory=list)
    paths: list[Edge] = field(default_factory=list)
    encounters: list[Encounter] = field(default_factory=list)
    npcs: list[NpcPlacement] = field(default_factory=list)
    # The narration heard when the story ARRIVES here (Marco, playtest
    # 2026-09-24: beating the bandit moved everyone to the lair in near
    # silence). Broadcast on the adventure's frequencies and DMed to members,
    # followed by where each room is now played. Empty = title + description.
    announce: str = ""
    # World flags raised when this chapter is entered — the event function
    # that lets an adventure's outcome mark the persistent world (a victory
    # chapter raising `cripta_limpiada` that quests and NPCs then read).
    set_world_flags: list[str] = field(default_factory=list)
    terminal: bool = False
    # On an ending, the world room this outcome drops its members into — so victory
    # can leave them in the plaza as heroes and defeat can dump them in the tavern.
    # Empty (or not a world room) means each returns to where they entered from.
    return_to: str = ""


@dataclass
class Adventure:
    """The **close-ended** half: an instanced story with its own chapter graph,
    rooms and monsters. Self-contained on purpose — one file you can drop into
    an existing world, the way a D&D module plugs into a campaign."""
    id: str
    title: str
    description: str = ""
    # OPTIONAL own frequencies (Marco, 2026-09-24): by default an adventure
    # plays on the campaign's generic ones (`aventura1`, `aventura2`), but a
    # designer may name its own — a frequency whose NAME is a secret to be
    # learnt (the post-apocalyptic "tune in to this" mechanic) — and key it
    # with its own `key_phrase` (else the campaign's). Players' radios must
    # then be provisioned for it (`setup_channels.py --adventure <id>`); the
    # DM's radio is retuned at runtime (host.live_provisioning).
    channels: list[str] = field(default_factory=list)
    key_phrase: str = ""
    entry: list[str] = field(default_factory=list)   # conditions that open the hook (AND)
    # The entry microadventure: a DM-guided interaction whose endings admit the
    # player (`enter`/`at`), deciding which room — which channel — they start
    # on. Optional: a hook may also admit directly from an NPC option.
    prologue: Interaction | None = None
    # `[parley.<creature>]`: talking to a creature placed in this adventure
    # (Marco, playtest 2026-09-25 — bribe, intimidate, deceive, turn the
    # bandit). Contextual on purpose: the same bestiary bandit says different
    # things in different adventures.
    parleys: dict[str, Interaction] = field(default_factory=dict)
    on_all_down: str = ""             # instance flag raised when every member present is down
    # `[abandon]`: what walking out mid-adventure costs — the DESIGNER's call
    # (Marco, 2026-09-24: it depends on the narrative). Speaks the option
    # vocabulary (lore, effects, flags, world flags, announce). Absent = free.
    # Either way the engine marks the leaver `abandoned.<adventure>`, so any
    # NPC or quest can react later.
    on_abandon: InteractionOption | None = None
    start_chapter: str = ""
    chapters: dict[str, Chapter] = field(default_factory=dict)
    locations: dict[str, Location] = field(default_factory=dict)
    monsters: dict[str, Monster] = field(default_factory=dict)   # inline definitions/overrides


# --- The interaction graph (one primitive, four uses) ------------------
#
# Character creation, an adventure's entry prologue, NPC dialogue and a
# parley with a creature are all the same machine: a DM-guided decision graph
# defined by content — prompt steps, options with conditions and effects,
# seeded rolls, and endings that place the player somewhere. Building them
# separately would mean four graph walkers with four schemas to reconcile.

@dataclass
class InteractionOption:
    """A choice at an interaction step.

    `conditions` gate whether the option is *shown* (AND, in the shared
    condition language — engine/conditions.py holds the grammar; an unknown
    condition is false, so content may carry aspirational gates without
    breaking).

    Picking it applies `effects` (stat deltas), raises `set_flags` on the
    character, takes `take_items` from their inventory and adds `give_items`
    to it, shows `lore`, and moves to
    the `next` step. An option with no `next` ends the interaction; `enter`/`at`
    then place the player into an adventure **through its hook** (the engine
    still checks the entry conditions — content cannot bypass the gate), and
    `prologue` instead hands off to an adventure's entry prologue."""
    text: str
    lore: str = ""
    effects: dict[str, str] = field(default_factory=dict)  # stat -> "+2" / "+1d4"
    conditions: list[str] = field(default_factory=list)
    set_flags: list[str] = field(default_factory=list)
    # Flags removed from the character — how a name gets cleaned: content
    # decides what act of contrition erases a rep.* mark.
    clear_flags: list[str] = field(default_factory=list)
    set_world_flags: list[str] = field(default_factory=list)
    give_items: list[str] = field(default_factory=list)
    # Items the option takes (repeats = several copies) — the barter half.
    # Like a gold cost, all-or-nothing: missing any, the option fails whole
    # and can be retried (engine/interaction.py).
    take_items: list[str] = field(default_factory=list)
    give_quest: str = ""   # start this sidequest for the character
    give_channel: str = ""     # hand this secret channel's name+key over, by DM
    rotate_channel: str = ""   # mint a new key; only holders passing `keep` get it
    found_settlement: str = "" # the prize: activate this settlement template
    # Recruitment, defection and desertion are all content: the option's
    # `conditions` are the gate (a betrayal quest's flag, a bribe, faction.none),
    # the engine only flips the membership.
    join_faction: str = ""     # enroll the character in this faction (overwrites)
    leave_faction: bool = False   # drop out of whatever faction they are in
    # A line broadcast on the character's current channel when the option is
    # picked — for the consequences the whole room should witness ("X rompió
    # su promesa"). Everything else about a dialogue stays private.
    announce: str = ""
    next: str | None = None
    enter: str = ""        # ending: adventure id to be admitted to (via its hook)
    # ...and the room to enter by — the prologue's real payoff: which of the
    # adventure channels you start on.
    at: str = ""
    prologue: str = ""     # ending: start this adventure's entry prologue instead
    # Flags on the ADVENTURE INSTANCE (what chapter edges read as `flag.*`):
    # how a conversation — a bribed guard — moves the story like a death does.
    set_adventure_flags: list[str] = field(default_factory=list)
    # Parley only: what the creature does after this choice — "retreats"
    # (leaves the room, no fight, no kill) or "attacks" (the talk goes wrong:
    # a fight starts with its free strike).
    creature: str = CREATURE_STAYS
    # Parley only: an opposed roll, your stat against the creature's (Marco,
    # 2026-09-25) — the stealth formula: you succeed on d100 <= 50 + yours -
    # theirs. The option's consequences apply only on success.
    check_you: str = ""
    check_vs: str = ""
    # ...and on failure: what is said, where the talk goes (a step, or it
    # ends), and what the creature does.
    fail_lore: str = ""
    fail_next: str | None = None
    fail_creature: str = CREATURE_STAYS
    # After this choice, the chooser walks to that room (announced like `ir`).
    # The bifurcation of Marco's group decisions (playtest 2026-09-24): who
    # frees Tolo goes one way, who doesn't goes another — disagreement
    # becomes two paths, never players arguing over one outcome.
    move_to: str = ""


@dataclass
class InteractionStep:
    """One prompt of an interaction plus the options the player may pick."""
    id: str
    prompt: str
    options: list[InteractionOption] = field(default_factory=list)
    # In a public scene, EACH player present answers this step for
    # themselves, and its consequences are each one's own — nobody earns fame
    # (or blame) for typing fastest. No timer: the decision waits for whoever
    # hasn't made it. Outside a scene it is just a step.
    decision: bool = False
    # By default the room sees what each player chose (group drama); set to
    # keep the choices private.
    private_choice: bool = False


@dataclass
class Interaction:
    """A decision graph: entered at `start`, walked one choice per DM."""
    start: str
    steps: dict[str, InteractionStep] = field(default_factory=dict)


@dataclass
class Origin:
    """A character origin: an interaction walked at creation, each choice
    shaping stats and backstory. The prototype the other uses generalize."""
    id: str
    name: str
    intro: str
    graph: Interaction
    order: int = 0            # position in the list players choose from (then by id)


# --- Quests ------------------------------------------------------------

@dataclass
class QuestObjective:
    """One step of a sidequest: done when every condition holds (AND, the
    shared DSL). Objectives complete in order — parallel goals are one
    objective with several conditions."""
    id: str
    description: str
    done_when: list[str] = field(default_factory=list)


@dataclass
class Quest:
    """A sidequest: an ordered series of objectives a character works through.

    Everything speaks flags: objectives *read* them (`done_when`), completion
    *raises* them (`[complete]`) — so any event function the engine grows can
    drive a quest, and a quest can drive anything that reads flags (an NPC, an
    adventure hook, a settlement ladder). Progress is tracked per character;
    a group quest is expressed by reading `world.*` flags, whose state is
    shared by everyone.

    `start_when`: optional conditions that start the quest automatically; the
    other way in is an interaction option's `give_quest`. Both may be used.
    """
    id: str
    name: str
    description: str = ""
    start_when: list[str] = field(default_factory=list)
    objectives: list[QuestObjective] = field(default_factory=list)
    # [complete] — what finishing grants, in the option vocabulary (lore,
    # effects, set/clear flags — clearing is how a redemption quest erases
    # the rep.* mark it existed to clean —, world flags, items, a founding as
    # a chain's natural culmination, an announce on the character's channel).
    complete: InteractionOption = field(default_factory=lambda: InteractionOption(text=""))


# --- Social: factions, raids, settlements, secret channels -------------

@dataclass
class Faction:
    """A faction's identity. Deliberately minimal: the engine reads membership
    (`faction.<id>` conditions, encounter stances, raid odds) but never decides
    what belonging costs or grants — rivalries, tributes and recruitment gates
    are incentive design, and incentive design is content."""
    id: str
    name: str
    description: str = ""


@dataclass
class RaidStance:
    """A raid's attitude toward one faction: `chance_mod` shifts the robbery
    probability for its members (-100 = left alone entirely)."""
    chance_mod: int = 0


@dataclass
class RaidRule:
    """A raid's conditional attitude: `chance_mod` for characters matching
    `when` — same idea as StanceRule, for the robbery odds."""
    when: list[str] = field(default_factory=list)
    chance_mod: int = 0


@dataclass
class Raid:
    """A band that periodically passes through the world — the PBM's "raiders
    come by and your faction changes the odds of being robbed".

    Every roughly `every` seconds (seeded jitter) the band crosses one of its
    `locations`; each character present is robbed with `chance`% probability
    (shifted per faction by `factions`) of `amount` gold (dice grammar) and
    of the `take_items` they carry.
    The pass is announced on the room's channel; each victim is told by DM."""
    id: str
    description: str
    locations: list[str] = field(default_factory=list)
    every: int = 3600            # mean seconds between passes
    chance: int = DEFAULT_RAID_CHANCE    # % per present character
    amount: str = DEFAULT_RAID_AMOUNT    # gold taken (effect-roll grammar)
    # Items taken from a robbed victim: one copy of each listed item they
    # carry (repeat an id to take several).
    take_items: list[str] = field(default_factory=list)
    factions: dict[str, RaidStance] = field(default_factory=dict)
    stances: list[RaidRule] = field(default_factory=list)


@dataclass
class Settlement:
    """A settlement as *declared* by content: a possible town, activated
    entirely by play (Marco's decision: templates, never freeform — content
    must be able to reference it, and its id doubles as a radio channel name).

    The settlement is THE PRIZE: when a character of `faction` satisfies
    `found_when` (the hard chain), founding happens whole and at once — the
    room joins the world's topology, a key is minted, the DM's radio slot is
    provisioned, and the faction receives the channel. `region` is the world
    room where the founding is announced (where the town rises). `keep` is
    the rotation loyalty test, as for any secret channel."""
    id: str
    name: str
    description: str = ""
    region: str = ""
    faction: str = ""
    found_when: list[str] = field(default_factory=list)
    keep: list[str] = field(default_factory=list)

    @property
    def radio_name(self) -> str:
        """A settlement goes by its id — the same convention every room
        follows (rooms are provisioned by id)."""
        return self.id


@dataclass
class SecretChannel:
    """A secret channel as *declared* by content: its identity and who keeps
    the key across a rotation. The key itself is NOT here — it is minted at
    runtime with real entropy and lives in the save (a secret derivable from
    content, or from the world seed, would be no secret at all).

    `name` is what players type into their radio app (Meshtastic caps channel
    names at 11 bytes). `keep` is the loyalty test (the shared condition DSL):
    when the key rotates, only holders who still pass it receive the new one.
    The dropped hear nothing — the silence, and the channel going quiet, IS
    the message. No DRM: leaked keys are a social problem with a social
    remedy, and rotation is that remedy's mechanical half."""
    id: str
    name: str
    description: str = ""
    keep: list[str] = field(default_factory=list)

    @property
    def radio_name(self) -> str:
        """Secret channels are typed into the app by display name."""
        return self.name


# --- People: NPCs and where they stand ---------------------------------

@dataclass
class Npc:
    """What an NPC **is**: its identity and its dialogue graph. Like a monster,
    the definition is separate from placement (`NpcPlacement`), so the same
    character can stand in several rooms or several campaigns."""
    id: str
    name: str
    description: str = ""
    # An NPC who notices a sneaker leaves a mark: the engine raises
    # `seen_by.<npc_id>` on them.
    perception: int = 0
    # "quiet" (default: people remember and say nothing — the flag is the
    # memory) or "shout" (a guard raises the alarm: public discovery).
    # NPCs don't fight, so "attack" is not valid here.
    on_noticing: str = NOTICING_QUIET
    # What the NPC does when the player picks «9) Terminar» («Roque vuelve a
    # sus jarras.»): the flavour a «Solo miraba» option used to carry, now
    # that the engine offers the way out (Marco, 2026-09-25).
    farewell: str = ""
    # Refuses public scenes (`!hablar` on a channel): some conversations must
    # never be overheard. `hablar` by DM always works.
    private: bool = False
    dialogue: Interaction = field(default_factory=lambda: Interaction(start=""))


@dataclass
class NpcPlacement:
    """An NPC *standing* in a room — the Encounter pattern for people."""
    npc: str
    location: str
