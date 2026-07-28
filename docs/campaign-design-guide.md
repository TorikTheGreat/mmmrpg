# Campaign Design Guide

How to write a campaign for MMMRPG without touching a line of engine code.

This is the project's thesis in practice: **the engine knows mechanics, the
content knows meaning**. You declare rooms, creatures, people, dialogues,
quests and factions in TOML; the engine runs them over LoRa radios. If you
find yourself wanting to edit Python to tell your story, something is missing
from this boundary — open an issue instead.

Everything here is exercised by the demo campaign in `content/` — when in
doubt, read it: it is a working example of every mechanic, deliberately kept
small. Examples below are in Spanish (game content is localized); field names
are English (they are code-facing).

---

## 1. The mental model

Three ideas carry everything:

**A location is a radio channel.** The world is a flat map of rooms; each
room is a LoRa channel every player keeps configured. Speaking "in a room"
is broadcasting on its channel; private things travel as encrypted DMs from
the DM node. This is why budgets matter: a radio has ~7 usable channel
slots — 3 world rooms, 2 adventure rooms (recycled per chapter), 1
settlement, 1 reserved. Design within those numbers.

**Flags are events; conditions read them.** The engine *raises* flags when
mechanical things happen (a monster dies, a chapter is reached, an NPC spots
a sneaker). Your content *names* those flags and *reads* them everywhere
gates exist (dialogue options, adventure hooks, quest objectives). You never
tell the engine what a flag means — you wire consequences to it.

**One interaction graph, four uses.** Character creation, adventure
prologues, the tutorial and NPC dialogue are the same primitive: steps with
a prompt and numbered options, walked over DM. Learn it once (§4), use it
everywhere.

## 2. The campaign file (`content/campaign.toml`)

The persistent world: rooms that always exist, who stands in them, and the
knobs. No chapters, no victory — stories live in adventures.

```toml
[campaign]
id = "mi_campania"          # machine key; saves name it — never rename casually
name = "Mi campaña"
description = "Una línea que venda el mundo."
key_phrase = "miCampania"   # becomes the readable PSK of the public channels
turn_limit = 120            # seconds per combat turn

[world]
locations = ["plaza", "tienda", "taberna"]   # max 3: one channel each

[locations.plaza]
name = "Plaza del pueblo"
description = "El corazón del pueblo."       # keep it short: it travels by LoRa

[character_start]           # base stats; origins trade on top of these
max_hp = 20
gold = 15
attack = 3
hit_chance = 70
stealth = 20
perception = 30
initiative = 5
default_description = "No se dignó a describirse."

[shop]                      # optional; tied to one world room
location = "tienda"
  [[shop.items]]
  id = "espada_corta"
  name = "Espada corta"
  price = 10
  stock = 1                 # omit for unlimited
```

`key_phrase` works because a base64 string *is* a channel key: a phrase
written in the base64 alphabet can be published on a bulletin board and typed
straight into the Meshtastic app. Use it only for channels that are public by
design; secret channels mint real random keys at runtime.

Placements also live here: `[[npcs]]` (npc + location), `[[raids]]`,
`[secret_channels.*]`, `[settlements.*]` — see §6–§8.

## 3. The condition DSL

One evaluator everywhere. A condition list means AND. An unknown verb is
**false**, never an error — you may write aspirational conditions for
mechanics that don't exist yet.

| Condition | True when |
|---|---|
| `flag.<name>` | the character carries that flag |
| `has.<item>` | the item is in their inventory |
| `world.<name>` | the shared world flag is up |
| `quest.<id>` | they finished that sidequest |
| `faction.<id>` | they belong to it (`faction.none` = unaffiliated) |
| `settlement.<id>` | that settlement has been founded |

There is **no negation** (a known gap — design around it: use a
complementary flag you raise on the other branch).

Flags the engine raises for you (wire your content to them):

| Flag | Raised when |
|---|---|
| *(instance)* your `on_death` name | that placed creature dies |
| *(instance)* your `on_all_down` name | every present member is down |
| *(world)* a chapter's `set_world_flags` | the chapter is entered |
| *(character)* `visto_por.<id>` | that NPC/creature caught them sneaking |

Two namespaces have engine meaning on characters: `visto_por.*` (engine
raises, you read) and `atrapado.*` (**you** raise/clear, engine reads: any
such flag blocks ALL movement — the flag is the cage, `clear_flags` is the
key). By convention, reputation marks live under `rep.*` (yours entirely).

## 4. The interaction graph

Steps with a `prompt`; options the player picks by number over DM. This same
shape is an origin, a prologue, and an NPC dialogue.

```toml
[steps.saludo]
prompt = "«¿Qué va a ser?» El tabernero seca una jarra sin mirarte."

  [[steps.saludo.options]]
  text = "Preguntar por los rumores"
  conditions = ["flag.acepte_el_encargo"]   # gate: shown only if ALL hold
  lore = "Se inclina y baja la voz."
  next = "rumores"                          # no `next` = the conversation ends

  [[steps.saludo.options]]
  text = "Pagar una ronda (5 oro)"
  effects = { gold = "-5" }                 # dice grammar: "+2", "-5", "+1d4"
  set_flags = ["rep.generoso"]
  announce = "Alguien paga una ronda. La taberna entera lo celebra."
```

Everything an option can do:

| Field | Effect |
|---|---|
| `conditions` | gate visibility (AND, the DSL above) |
| `effects` | stat deltas on any of the 7 stats; dice allowed. **Solvency rule**: if rolled gold would go negative, the whole option fails with a message and can be retried |
| `set_flags` / `clear_flags` | raise/erase character flags (this is how a `rep.*` mark is cleaned) |
| `set_world_flags` | mark the shared world |
| `give_items` | add to inventory |
| `give_quest` | start a sidequest |
| `give_channel` | DM them a secret channel's name + key |
| `rotate_channel` | mint a new key; only holders passing `keep` receive it |
| `found_settlement` | activate a settlement template (§8) |
| `join_faction` / `leave_faction` | membership changes — your conditions are the gate |
| `announce` | one public line on the room's channel (for what the room must witness) |
| `lore`, `next` | text shown, then the step jumped to |
| `enter` + `at` | ending: admit into an adventure **through its hook** (you cannot bypass the entry conditions), choosing the entry room |
| `prologue` | ending: hand off to an adventure's own prologue |

Dialogue is private (DM) except `announce`. Keep prompts and options short —
every byte crosses a ~180-byte LoRa packet budget; the loader warns when a
composed message exceeds it.

Tooling: `python tools/dialogue_graph.py content/npcs/tabernero.toml` renders
the graph as Mermaid so you can see your conversation tree before playing it.

## 5. Adventures

A self-contained bundle: its own rooms, chapter graph, creature placements
and prologue. It instances, runs, and tears down; players return to the
world. Active rooms of the current chapter ride the 2 recycled adventure
channels.

```toml
[adventure]
id = "mi_aventura"
title = "Mi aventura"
key_phrase = "miAventuraUno"   # its OWN key: recycled slots must not let
                               # last month's players eavesdrop
start_chapter = "descenso"
entry = ["flag.vio_el_robo"]   # THE HOOK: conditions that open the door
on_all_down = "grupo_caido"    # instance flag on party wipe

[locations.cripta]             # rooms local to this bundle
name = "La cripta"
description = "Húmeda y oscura."

[prologue]                     # optional: the diegetic entry (see below)
start = "ladera"
# ... interaction steps whose endings use `enter` + `at`

[chapters.descenso]
title = "Asalto"
locations = ["cripta", "tunel"]        # ≤2 active rooms per chapter
  [[chapters.descenso.encounters]]
  monster = "goblin"                   # a bestiary id (or inline override)
  location = "cripta"
  on_death = "goblin_muerto"           # the flag its death raises
  [[chapters.descenso.paths]]          # transitions read INSTANCE flags
  to = "victoria"
  conditions = ["flag.goblin_muerto"]

[chapters.victoria]
title = "Victoria"
terminal = true                        # an ending
locations = []
return_to = "plaza"                    # victory drops you in the plaza...
set_world_flags = ["cripta_limpiada"]  # ...and marks the world for everyone
```

**There is no `join` command — entry is diegetic.** Players earn the hook
(your flags, your fiction: witnessing a theft, an NPC's plea), and enter via
a prologue or an NPC option. The prologue's real payoff is `at`: which room —
which channel — each player starts on. Two doors are two dramatic
approaches, not two rooms.

Because transitions only read flags, an adventure can end in a battle, a
conversation, or anything you invent — the engine never fixes what an ending
is made of.

## 6. Creatures and people

**Bestiary** (`content/bestiary/*.toml`) — what a creature IS, reusable
across adventures. Placement lives in encounters. Swap the bestiary, reskin
the setting.

```toml
[[monsters]]
id = "goblin"
name = "Goblin"
hp = 10
damage = 3
hit_chance = 75
loot_gold = 7
perception = 40        # optional (default 0): rolls against sneakers
initiative = 8         # optional: d20 + this orders combat rounds
on_noticing = "shout"  # what catching a sneaker means:
                       #   "shout"  – public discovery (monster default)
                       #   "quiet"  – says nothing; only visto_por.<id> marks
                       #   "attack" – pounces: discovery + a free surprise strike
description = "Una pequeña y fea criatura."
```

An encounter placement can also declare faction stances — the same creature
can fear the militia in one adventure and serve it in another:

```toml
[[chapters.x.encounters]]
monster = "bandido"
location = "patio"
  [chapters.x.encounters.factions.milicia]
  targeting = "prefer"   # struck first ("avoid" = struck last)
  hit_mod = 10           # shifts the creature's hit chance vs that faction
```

**NPCs** (`content/npcs/<id>.toml`) — an `[npc]` block (id, name,
description, `perception`, `on_noticing` = `"quiet"`|`"shout"` — NPCs don't
fight) plus `start` and the dialogue steps of §4. Placement is separate:
world placements in campaign.toml, chapter placements in the adventure.

## 7. Quests, factions, raids

**Quests** (`content/quests/*.toml`): ordered objectives, each `done_when`
(the DSL); progress advances automatically when flags move. Two ways in,
usable together: `start_when` (automatic) or an option's `give_quest`.
A *group* quest simply reads `world.*` flags — shared state, shared advance.

```toml
[quest]
id = "el_hierro_de_borin"
name = "El hierro de Borin"
description = "Recupera el hierro robado."

[[objectives]]
id = "dar_con_la_banda"                 # progress is saved by this id:
description = "Da con la banda."        # inserting objectives later is safe
done_when = ["world.la_banda_sabe_de_ti"]

[complete]                              # rewards, in the option vocabulary
lore = "Borin sonríe por primera vez en semanas."
effects = { gold = "+25" }
set_flags = ["rep.heroe_del_pueblo"]
announce = "«¡Volvió mi hierro!»"       # optional public line
# also available: clear_flags, set_world_flags, give_items, found_settlement
```

**Factions** (`content/factions/*.toml`): identity only — id, name,
description. What belonging costs or grants is *your* incentive design:
recruitment options gated by `faction.none`, creature stances, raid odds,
`keep` conditions on channels. Membership is exclusive (one settlement slot
per radio forces the choice).

**Raids** (`[[raids]]` in campaign.toml): a band crossing its `locations`
every ~`every` seconds (seeded jitter), robbing each present character with
`chance`% for `amount` gold (dice), shifted per faction by
`[raids.factions.<id>] chance_mod` (−100 = untouchable). Raids never take
more gold than owned, and they rob the hidden too.

## 8. Secret channels and settlements

**Secret channels** — declared in content, but the key is minted at runtime
with real entropy and travels only by DM (`give_channel`). `keep` is the
loyalty test: on `rotate_channel`, only holders still passing it receive the
new key. The dropped hear nothing — the channel going quiet IS the message.

```toml
[secret_channels.el_nido]
name = "nido"                 # ≤11 bytes: it is a radio channel name
description = "El canal trasero de los Cuervos."
keep = ["faction.cuervos"]
```

**Settlements** — THE PRIZE. A template the game activates: when a character
of `faction` completes your hard chain (`found_when`), the town rises whole
at once — a new walkable room in the world, a public announcement in
`region`, a freshly minted key delivered to every living faction member, and
the DM radio's settlement slot provisioned live.

```toml
[settlements.el_faro]
name = "El Faro"
description = "Muros nuevos sobre la loma."
region = "plaza"              # where the founding is announced
faction = "milicia"           # whose prize it is
found_when = ["quest.la_fundacion_del_faro"]   # make this HARD — it's a town
keep = ["faction.milicia"]
```

The settlement's id doubles as its room id and channel name (≤11 bytes).

## 9. Origins

`content/origins/*.toml`: `[origin]` (id, name, intro, start) + the §4
graph. Each choice trades stats (`effects` over `character_start`) and
appends a backstory line. Origins may also `set_flags`, `give_items`,
`give_quest` — a character can be born hooked into your story.

## 10. Budgets and hygiene — the loader has your back

Run the loader before playing; it fails loudly on broken references
(`ContentError` with the exact file and field) and warns about hygiene:
flags nobody raises, conditions on unknown quests, ghost rooms, channel
names over 11 bytes, composed messages over the 180-byte packet budget.

The hard numbers to design within:

- **3 world rooms**, **2 active adventure rooms per chapter**, **1
  settlement slot** (more settlements can exist; each player holds only
  their faction's).
- **~180 bytes** per message after formatting. Terse is a feature: this is
  telegraph fiction.
- Channel names (settlement/secret ids included) **≤11 bytes**.

Determinism: every roll (creation, combat, dialogue, raids, stealth) comes
from seeded, persisted streams — a whole campaign is reproducible from its
seed. The single exception is secret-channel keys, which use real entropy on
purpose.

## 11. Milestones: the braided progression

There are no levels. Progression is **milestones**: flags you declare under
the convention `hito.<categoría>.<id>`, granted through the ordinary
vocabulary (`set_flags` from any option, quest or origin), and read in bulk
by the counting condition `hitos.<categoría>.<n>` — "at least n milestones
in that category". The world reacts to accumulated *weight*, not to a
resume: new content deposits milestones into a category and every existing
reader honors them without being edited.

```toml
# Granting one (anywhere set_flags works):
set_flags = ["hito.combate.la_espada_de_la_piedra"]

# Reading weight (anywhere conditions work):
conditions = ["hitos.combate.3"]      # novice-tier combat content
conditions = ["hitos.politica.15"]    # veteran-tier political content
```

**Thresholds are stages, not rankings.** 3-of-20 means "novice" and gates
novice content; growing a category devalues nothing — it stratifies your
world so newcomers and veterans find different experiences in the same
rooms. (It IS tuning: adding many *easy* milestones to a category speeds up
the early thresholds.)

**The engine's first-times feed it.** When a creature dies, every combatant
earns `vencio.<criatura>` (silent, participation-credited, unrepeatable).
Convert firsts into milestones with a *recognition quest* — the quest
system IS the threshold machine, so train-by-use costs no new mechanics:

```toml
[quest]
id = "fama_de_cazador"
name = "Fama de cazador"
start_when = ["flag.vencio.goblin"]        # begins with your first kill

[[objectives]]
id = "tres_bestias"
description = "Véncelas todas: goblin, bandido, y el Cuervo."
done_when = ["flag.vencio.goblin", "flag.vencio.bandido", "flag.vencio.cuervo"]

[complete]
lore = "Ya no te miran como a un aldeano con espada."
effects = { attack = "+1", max_hp = "+1d4" }         # the "training"
set_flags = ["hito.combate.fama_de_cazador"]          # the weight
announce = "Se corre la voz: hay un cazador de verdad en el pueblo."
```

**Weight becomes treatment** — the reverse braid. Encounters and raids
accept *conditional stances*: any DSL condition, checked before the faction
table (first matching rule wins):

```toml
[[chapters.x.encounters]]
monster = "bandido"
location = "camino"
  [[chapters.x.encounters.stances]]
  when = ["hitos.politica.5"]
  targeting = "avoid"        # a common bandit won't touch someone important

[[raids]]
# ...
  [[raids.stances]]
  when = ["hitos.combate.10"]
  chance_mod = -60           # robbing a famous hunter is bad business
```

Milestones are unrepeatable by construction (flags are sets), so the system
is grind-proof: design them as *firsts and feats*, and the pace of play
stays honest. The loader warns when a `hitos.*` read names a category
nothing grants.

### Designer rumors

Rumors don't wait for other campaigns to exist — they are content you author
(Marco's rule: hook, context, or pure flavor), and the pattern is just a
dialogue step whose options are threads to pull. See the tabernero's
`mentidero` step: each rumor's `conditions` make the board **evolve** — what
is told changes with the world (`world.*` gates), with who is asking
(`hitos.*` gates for personalized gossip), or never (flavor, like news from
far away). In a game with no graphics, rumors are the cheapest imagination
fuel you can print: they suggest without showing.

## 12. The tutorial pattern

`content/npcs/pregonera.toml` + `content/quests/primeros_pasos.toml` are the
reference tutorial — study them before writing yours. The pattern: a guide
NPC teaches commands *inside the fiction* (every `lore` line is a lesson),
and a quest turns the lessons into verifiable objectives. The design trick:
objectives must be actions that **leave a DSL-readable trace** — a flag your
dialogue raises, an item bought (`has.*`) — because conditions read state,
not keystrokes ("used `mirar`" is invisible; "owns the potion" is not).
Granting the quest in the same option that raises its first objective's flag
makes the quest advance instantly — that immediate feedback is itself part
of the tutorial. Finish by paying a mark (`rep.vecino`) that some later
option reads: no orphan flags, and the tutorial's reward buys something.

## 13. Checklist for a new campaign

1. `campaign.toml`: world rooms (≤3), `character_start`, shop, placements.
2. At least one origin, or players cannot be born.
3. An adventure with a hook your world can raise (an NPC option, a prologue).
4. Wire the loop: adventure `set_world_flags` → quest `done_when` → NPC
   dialogue that reacts (`world.*` conditions) → next hook.
5. Run the tests (`python -m pytest`) and boot the sim; fix every loader
   warning before blaming anything else.
