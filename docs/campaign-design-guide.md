# Campaign Design Guide

How to write a campaign for MMMRPG without touching a line of engine code.

This is the project's thesis in practice: **the engine knows mechanics, the
content knows meaning**. You declare rooms, creatures, people, dialogues,
quests and factions in TOML; the engine runs them over LoRa radios. If you
find yourself wanting to edit Python to tell your story, something is missing
from this boundary — open an issue instead.

Almost everything here is exercised by the demo campaign in `content/demo/`
— when in doubt, read it: it is a working example of nearly every mechanic,
deliberately kept small. The exceptions are said where they are documented
(today: trades with `take_items`, creatures that drop items, and raids that
take them — §2, Items). Examples below are in Spanish (game content is localized); field names
are English (they are code-facing).

---

## 0. The designer's rules

Rules learnt the hard way, mostly on real radios. Each has a reason. A rule marked
**(checked)** is enforced or warned about by the loader; the others depend on you.

**Conversations**

1. **Every conversation can be left.** The engine adds «9) Terminar» as the
   last option of every conversation list (the pace is relaxed, and no
   question traps a player), so a step holds **at most 8 options** of your
   own. Character creation is the exception: an origin has no «Terminar»,
   but the cap still counts it. **(checked)** «Terminar» walks away; it
   doesn't finish anything. So every graph still needs at least one ending of
   its own, an option with no `next`, reachable from the start. **(checked)**
2. **Informational questions return to the menu.** «¿Alguna novedad?», a rumour,
   or «¿Y los Cuervos?» should have `next` pointing back to the step that asked.
   Only farewells, refusals and real endings (a door, a quest, a decision)
   finish a conversation. *Why:* on the T-Deck, asking Mira for news ended the
   talk with no warning. When an option loops back to its own step, the
   engine sends the answer and the list, not the step's prompt again. So
   write that prompt as the question that stays open («¿Qué quieres saber?»),
   not as an introduction that would sound odd twice.
3. **Don't write your own end marker.** The engine closes every conversation
   with `[fin]`, whatever ended it.
4. **No goodbye-only options.** «9) Terminar» is always there, so an option
   like «Solo miraba.» that only closes the talk is a duplicate. Put its
   flavour in the NPC's `farewell` («Roque vuelve a sus jarras.»), which
   the engine says when the player leaves. A refusal of a concrete offer
   («Todavía no», «Pensarlo mejor») is not a goodbye: it answers something,
   and the NPC reacts to it.
5. **A lesson or errand can be resumed.** If an NPC starts something that
   takes several steps (a tutorial, an errand), give the player an option to
   pick it up again for as long as it is unfinished. The typical form is
   «¿Qué me tocaba?», gated on «started and not done». *Why:* a player
   who walked away from Mira mid-tutorial had no way back into it.
6. **Options in one list read differently.** Two options that sound alike
   but lead to different places make the player guess. One door per kind of
   thing: a topic belongs inside the menu that already covers it. *Why:*
   Roque offered «Preguntar por rumores» and «¿Qué se cuenta?», one the crypt
   hook and the other the rumour mill.
7. **Anything that matters is a decision.** In a public scene, a choice with
   real consequences (fame, rewards, reputation) goes on a `decision = true`
   step, so each player decides for themselves. Nobody earns or loses
   something for typing faster. When players disagree, send them different
   ways with `move_to`, never against each other.

**Messages on the air**

8. **Every message fits one packet** (~180 bytes). An option list is never
   split, so it must fit on its own in **172 bytes** (the packet minus room
   for a `[1/3]` header), «9) Terminar» and a parley's «(ATQ)» included.
   Long narration costs airtime and arrives in pieces. **(checked:
   warnings)**
9. **Leave `[ ]` and `{ }` to the engine.** Square brackets are system
   codes (`[1/3]`, `[fin]`) and braces mark quests (`{Primeros pasos}`).
   Speech goes in « ». If your text uses them for something else, players
   can't tell the signals apart. **(checked: warnings)**
10. **Latin-1 only.** Accents, ñ, « » and · are fine. The em dash (—), curly
   quotes and emoji may not render on the players' screens. **(checked:
   warnings)**
11. **Say where things happen.** When a chapter changes, its `announce`
   narrates what happened. The engine then adds where each room is now
   played. A room nobody can find is a room nobody plays.

**Teaching and fairness**

12. **Teach a mechanic before you require it.** If an adventure expects
   stealth or combat, something earlier must show it (the tutorial pattern,
   §12). *Why:* the first playtester reached a fight nobody had explained.
13. **The fiction says what the mechanic asks.** An objective's text names
   what completes it, in so many words («Vence al Cuervo y recupera el
   hierro»).
14. **An item is equipment or usable, not both.** Equipment has a `slot`
    (and a `bonus`); a usable has a `use` block. **(checked)**
15. **Radio names are unique.** This covers world rooms, settlements, secret
    channels and adventure frequencies. **(checked)**
16. **Leaving has a price only if you give it one.** Players can always
    `abandonar`; the engine marks `abandoned.<id>`. Say what it costs in
    `[abandon]`, or let an NPC remember it later.

Open question (Marco, 2026-09-25): whether leaving an important question
should sometimes carry a consequence. Today walking away is always free.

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

**One interaction graph, five uses.** Character creation, adventure
prologues, the tutorial, NPC dialogue and talking to creatures (the parley,
§6) are the same primitive: steps with
a prompt and numbered options, walked over DM. Learn it once (§4), use it
everywhere.

## 2. The campaign file (`content/demo/campaign.toml`)

The persistent world: rooms that always exist, who stands in them, and the
knobs. No chapters, no victory — stories live in adventures.

```toml
[campaign]
id = "mi_campania"          # machine key; saves name it — never rename casually
name = "Mi campaña"
description = "Una línea que venda el mundo."
key_phrase = "miCampania"   # becomes the readable PSK of the public channels
language = "es"             # the engine's player-facing words (commands, system
                            # messages); default "es". Your content's text is yours.
turn_limit = 120            # seconds per combat turn (and per voice in a scene)
welcome = "Mira, la pregonera, enseña a los recién llegados: «hablar Mira»."
                            # said to every newborn after their sheet: where to start
adventure_channel = "aventura"   # the 2 adventure frequencies: aventura1, aventura2
                                 # (default "aventura"; lowercase + digits)

[world]
locations = ["plaza", "tienda", "taberna"]   # max 3: one channel each (not checked:
                                             # the host drops extras with a warning)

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

[equipment]                 # the kinds of equipment this campaign has:
slots = ["arma"]            # one worn item per slot (omit: no equipment)

[[shops]]                   # as many as you like, one per room
id = "tienda_de_borin"
location = "tienda"         # a world room, a settlement or an adventure's room
  [[shops.sells]]           # what `comprar` buys here
  item = "espada_corta"     # an id from items/
  price = 10
  stock = 1                 # omit for unlimited
  [[shops.sells]]
  item = "pocion"
  price = 5
  [[shops.buys]]            # what `vender` sells here; no `buys` = buys nothing
  item = "espada_corta"
  price = 5
```

`comprar <objeto>` and `vender <objeto>` act on the shop of the room the
player stands in, and only on what it lists. Prices are the shop's, not the
item's: the same potion can cost 5 in the village and 9 in the mountains. A
sale pays the price and takes one copy; if the shop also sells that item
with a `stock`, the copy goes back on its shelf. Selling the last copy of
something the player wears takes it off (the reply says so). The loader
refuses two shops in one room, an item listed twice on one side, a shop
that neither sells nor buys, and the old single `[shop]` table; it warns
when a shop buys an item for more than some shop sells it for (buying and
reselling would print gold).

### Items (`items/*.toml`)

Every item a character can carry lives in the campaign's item registry, a
folder next to `campaign.toml` (like `npcs/`). Every place content names an
item (`give_items`, `take_items`, a shop, `loot_items`, a raid's
`take_items`) must name an id from here; the loader refuses one that
doesn't. An item may exist without being sold anywhere: a trophy, a key, a
letter. Quantities are copies: `give_items = ["agua", "agua"]` gives two,
shown as «Agua (agua) x2».

```toml
[[items]]
id = "espada_corta"
name = "Espada corta"
description = "Hoja corta y honrada."
slot = "arma"               # EQUIPMENT: one of [equipment] slots
bonus = { attack = 4 }      # added while worn: attack, hit_chance, stealth,
                            # perception, initiative (negatives allowed)

[[items]]
id = "pocion"
name = "Poción"
description = "Un frasco turbio."
  [items.use]               # USABLE: what `usar pocion` does
  effects = { hp = "+6" }   # `hp`: current hit points, never past the max
  # the option vocabulary: lore, effects, set_flags, clear_flags,
  # set_world_flags, give_items, take_items, announce — and conditions:
  # conditions = ["flag.sabe_leer"]   # can't be used until they hold
  # consumed = false                  # default true: using it spends it
```

An item is one of three kinds:

- **Equipment** — has a `slot`; `equipar <objeto>` puts it on (one per
  slot, replacing the previous one, which stays in the inventory). While
  worn, its `bonus` counts in **every** read of those stats: combat (to-hit
  and damage), initiative, stealth and perception rolls on both sides, a
  parley's `check`, and the totals `estado` shows.
- **Usable** — has a `use` block; `usar <objeto>` applies it and spends the
  item unless `consumed = false`. It is refused, and nothing is spent, when
  its `conditions` don't hold, when its gold cost or the items it takes
  aren't all there, or when all it does is heal someone already at full
  health. Its `lore` and `announce` don't count as doing something: words
  alone aren't worth spending a potion on.
- **Neither** — just carried (a trophy, a key read with `has.<id>`).

In a fight, both `usar` and `equipar` are the player's turn. A `use` with a
negative `hp` (or `max_hp`) can kill only in a fight, where that death is
announced like a creature's kill; anywhere else it leaves 1 PV (and a
`max_hp` of at least 1). In a fight the room sees the use, and what it says
and gives still reaches the player by DM.

The loader refuses an item that is both equipment and usable, a `bonus`
without `slot`, a slot `[equipment]` doesn't declare, unknown fields
(there is no `price` on an item, nor the old `heal` or `damage`), a `use`
that does nothing, an id that isn't lowercase `snake_case`, and a fraction
in `price`, `stock` or `bonus`. It also refuses unknown keys in a shop or an
items file (a `[[shops.buy]]` or `[[item]]` typo), and `[items]`/`[shops]`
written as a table instead of an array. It warns about an item nothing
gives, sells or drops (an empty `stock = 0` shelf doesn't count), two items
with the same name, a slot no item fills, and a shop listing too long for
one packet.

The demo uses a sword, a potion and a shop that buys the sword back; trades
(`take_items`), item loot and raids that take items are documented here but
not yet played by any demo content.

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
| `milestones.<category>.<n>` | they hold at least n milestones of that category (§11) |
| `not.<any of the above>` | the negation: `not.flag.acepte_el_encargo` |

`not.` is how you offer a job only to who hasn't taken it, or play a main
adventure once: `not.world.hierro_recuperado`. Careful with typos: an
unknown verb is false, so `not.<unknown>` is TRUE. The loader warns about
unknown names after `flag.`, `world.`, `has.`, `faction.`, `settlement.` and
`milestones.`, negated or not — but **not** after `quest.`, and not about an
unknown verb. Two common slips it will not catch: a reputation mark is read
as `flag.rep.x` (there is no `rep.` verb), and an item as `has.x` (there is
no `item.` verb).

**Chapter edges speak a smaller dialect.** On a chapter's `paths`, `flag.*`
reads the adventure *instance's* flags (what `on_death`, `on_all_down` and
`set_adventure_flags` raise), `world.*` reads the world, and `not.` works;
every other verb is always false there, and the loader warns. The reverse
also holds: a dialogue option's `flag.*` reads the *character*, so an NPC
cannot see an instance flag (see §14).

Flags the engine raises for you (wire your content to them):

| Flag | Raised when |
|---|---|
| *(instance)* your `on_death` name | that placed creature dies |
| *(instance)* your `on_all_down` name | every present member is down |
| *(world)* a chapter's `set_world_flags` | the chapter is entered |
| *(character)* `seen_by.<id>` | that NPC/creature caught them sneaking |
| *(character)* `defeated.<creature>` | that creature died with them in the fight |
| *(character)* `abandoned.<id>` | they walked out of that adventure or quest (so a quest and an adventure can't share an id) |
| *(character)* `debtor` | they lost more gold than they had where it couldn't be refused (a quest's cost, `[abandon]`, an origin): gold stops at 0. Repaying is yours to write — an option that reads `flag.debtor`, takes gold and clears it |

Namespaces with engine meaning on characters: `seen_by.*`, `defeated.*` and
`abandoned.*` (engine raises, you read) and `trapped.*` (**you** raise/clear,
engine reads: any such flag blocks ALL movement — the flag is the cage,
`clear_flags` is the key). These names are the engine's, in English
whatever your campaign's language (`mmmrpg/engine/reserved_flags.py` lists them).
By convention, reputation marks live under `rep.*` (yours entirely).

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
  next = "rumores"                          # no `next` = the conversation ends (every graph needs one such ending)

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
| `effects` | stat deltas on any of the 7 stats, plus `hp` (current hit points: never past the max; outside a fight neither `hp` nor `max_hp` goes below 1); dice allowed. **Solvency rule**: if rolled gold would go negative, the whole option fails with a message and can be retried |
| `set_flags` / `clear_flags` | raise/erase character flags (this is how a `rep.*` mark is cleaned) |
| `set_world_flags` | mark the shared world |
| `set_adventure_flags` | raise flags on the adventure instance the chooser is in (what chapter edges read); nothing outside an adventure |
| `give_items` | add to inventory (repeat an id for several copies) |
| `take_items` | the trade: take these from the inventory. **Same rule as gold**: if the character doesn't carry every copy, the whole option fails (no flags, no ending, no door), the player is told what's missing and can try again. Taking the last copy of something worn takes it off (and says so), unless the same option gives a copy back. On an `enter` ending the payment is taken once the player is through the door, so the item the door reads (`has.llave`) can be the price. Not allowed in `[abandon]`, a quest's `[complete]`, an origin, or a `prologue` ending, which can't be refused and retried |
| `give_quest` | start a sidequest |
| `give_channel` | DM them a secret channel's (or a founded settlement's) name + key |
| `rotate_channel` | mint a new key; only holders passing its `keep` receive it (secret channels and settlements) |
| `found_settlement` | activate a settlement template (§8) |
| `join_faction = "<id>"` / `leave_faction = true` | membership changes — your conditions are the gate |
| `announce` | one public line on the room's channel (for what the room must witness) |
| `lore`, `next` | text shown, then the step jumped to |
| `enter` + `at` | ending: admit into an adventure **through its hook** (you cannot bypass the entry conditions); `at` (optional) picks a room of the start chapter, default its first |
| `prologue` | ending: hand off to an adventure's own prologue; can't carry `effects`, `give_items` or `take_items` (the entry isn't secured yet) |
| `move_to` | ending: the chooser walks to that room (announced like `ir`) — how a group splits (below); can't be combined with `next`, and does nothing if the room isn't active in the current chapter |

Dialogue is private (DM) except `announce`. Keep prompts and options short —
every byte crosses a ~180-byte LoRa packet budget (172 for an option list). The engine sends a step
as the narrative (on the opening step, the NPC's name and description come
first) and then the **option list as one block that is never split** — so
the option list MUST fit a packet; the loader warns when it can't, or when
the narrative will be split.

Two more step-level switches, and two NPC-level ones:

```toml
[steps.atado]
decision = true          # in a public scene, EACH player decides for themselves
private_choice = false   # true = the room doesn't see what each one chose

[npc]
private = true           # never in a public scene: some talks must not be overheard
farewell = "Roque vuelve a sus jarras."   # said when the player picks «9) Terminar»
```

### Public scenes and group decisions (adventures only)

In an adventure room, a player can type `!hablar <npc>` **on the channel**:
the conversation becomes a scene the whole group hears (one transmission
instead of the same dialogue DMed to each). Whoever spoke first holds the
voice, on the combat turn clock; the others are told they are listening; if
the voice goes silent, anyone may answer (`!1`, `!2`…) and take it. On world
channels `!hablar` is refused — the world is where secrets live.

When a scene reaches a `decision = true` step, **every player present gets
their own decision**: the options their conditions show, the consequences
their choice earns, no timer (the decision waits). Nobody earns fame — or
blame — for typing fastest. Left out: a player hidden in the room (unless
they hold the voice), one already in another conversation, and one whose
conditions show no option at all. Give the options `move_to` and a disagreement
becomes two paths instead of an argument.

That opens a powerful pattern: **subgroups with different (even opposed)
objectives**. After the split, give the chapter one exit per objective:

```toml
[[chapters.la_guarida.paths]]
to = "tolo_escapa"             # the rescuers win the race...
conditions = ["flag.tolo_a_salvo"]
[[chapters.la_guarida.paths]]
to = "el_cuervo_cae"           # ...or the fighters do
conditions = ["flag.cuervo_muerto"]
```

The first objective met moves EVERYONE to its chapter — interrupting the
other subgroup — and that chapter's `announce` tells them what the winners
did. Whether the branches meet again later is just your chapter graph.

Tooling: `python tools/dialogue_graph.py content/demo/npcs/tabernero.toml` renders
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
start_chapter = "descenso"
entry = ["flag.vio_el_robo"]   # THE HOOK: conditions that open the door
on_all_down = "grupo_caido"    # instance flag on party wipe

[locations.cripta]             # rooms local to this bundle
name = "La cripta"
description = "Húmeda y oscura."
[locations.tunel]
name = "El túnel"
description = "Estrecho. Huele a tierra."
[locations.foso]
name = "El foso"
description = "Algo respira allá abajo."

[prologue]                     # optional: the diegetic entry (see below)
start = "ladera"
# ... interaction steps whose endings use `enter` + `at`

[chapters.descenso]
title = "Asalto"
description = "La cripta, tomada por un goblin."   # shown on entry
locations = ["cripta", "tunel"]        # ≤2 active rooms per chapter
  [[chapters.descenso.encounters]]
  monster = "goblin"                   # a bestiary id (or inline override)
  location = "cripta"
  on_death = "goblin_muerto"           # the instance flag its death raises
  [[chapters.descenso.npcs]]           # an NPC placed only in this chapter
  npc = "prisionero"                   # (its room must be active here)
  location = "tunel"
  [[chapters.descenso.paths]]          # transitions read INSTANCE flags
  to = "profundo"
  conditions = ["flag.goblin_muerto"]

[chapters.profundo]
title = "Lo profundo"
announce = "El goblin cae. Bajo el suelo, algo más grande se despierta."
                                       # the narration heard when the story ARRIVES here
locations = ["foso"]
  [[chapters.profundo.encounters]]
  monster = "cuervo"
  location = "foso"
  on_death = "jefe_caido"
  [[chapters.profundo.paths]]
  to = "victoria"
  conditions = ["flag.jefe_caido"]

[chapters.victoria]
title = "Victoria"
terminal = true                        # an ending
locations = []
return_to = "plaza"                    # victory drops you in the plaza...
set_world_flags = ["cripta_limpiada"]  # ...and marks the world for everyone

[abandon]                              # optional: what walking out costs (your call)
lore = "Sales de la cripta sin mirar atrás."
set_flags = ["rep.cobarde"]
announce = "Alguien huye de la cripta."
```

A few rules the loader holds you to: the start chapter can't be terminal; a
non-terminal chapter needs at least one room; a chapter places each creature
id once; every chapter must be reachable from the start.

**There is no `join` command — entry is diegetic.** Players earn the hook
(your flags, your fiction: witnessing a theft, an NPC's plea), and enter via
a prologue or an NPC option. The prologue's real payoff is `at`: which room —
which channel — each player starts on. Two doors are two dramatic
approaches, not two rooms.

Because transitions only read flags, an adventure can end in a battle, a
conversation, or anything you invent — the engine never fixes what an ending
is made of.

**Frequencies, not room names.** The two adventure radio slots are recycled
chapter by chapter and adventure by adventure, so on the radio they are the
campaign's generic *frequencies* (`aventura1`, `aventura2`, under the
campaign key), never rooms or adventures — a channel called `patio`
carrying the lair would lie (it confused our first playtester), and one
called `cuervo1` means nothing in the next quest. A radio is provisioned
once and plays every adventure. The DM always says where a room is played:
«La guarida (canal aventura1)».

**Own frequencies (optional).** An adventure may name its own instead —
say a frequency whose *name* is the secret players must learn:

```toml
[adventure]
channels = ["eco7", "bunker"]   # exactly 2, unique across all radio names
key_phrase = "radioMuerta"      # optional, only with `channels`; else the campaign key
```

Players' radios then need `setup_channels.py <port> --adventure <id>` to hold
them; the DM radio retunes itself when the adventure starts (and back when it
ends).

**When the story moves.** On reaching a chapter, every living member is
moved to its **first** room (list the room the story lands in first). Its
`announce` (or `title: description` if you wrote none) goes out on every
frequency the adventure was using, followed by where each room is now
played; the room where the group lands also hears the room's description.
Each member gets only a short pointer by DM («La historia avanza…»). An
ending (`terminal`) is different: its text goes to each member **by DM**,
and then they are back in the world. Entering the start chapter shows its
`title: description`, never its `announce`.

**One adventure at a time.** The world runs a single adventure instance:
while one is running, no other can start (there are only two adventure
frequencies). Entering the running adventure joins its group; a hook into
a *different* adventure is refused until the running one ends. Plan hooks
so that groups converge rather than compete for the slot.

**Abandoning.** A player can always `abandonar` an adventure (not mid-fight)
and go back to where they entered. What that costs is yours to decide: the
engine marks them `abandoned.<adventure>` for any NPC or quest to read, and
runs your optional `[abandon]` block (lore, effects, flags, world flags,
announce). Quests can be abandoned too (`abandoned.<quest>`); an abandoned
quest won't restart by its own `start_when`.

**Repeatable adventures** (periodic, with different endings each time) come
after the alpha; what re-opens them will be a condition you write, not an
engine timer. Today: play a main adventure once with `not.world.<its outcome>`
on its hook, and give its aftermath a follow-up.

## 6. Creatures and people

**Bestiary** (`content/demo/bestiary/*.toml`) — what a creature IS, reusable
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
loot_items = ["pocion"]  # optional: for whoever lands the killing blow, like the gold
perception = 40        # optional (default 0): rolls against sneakers
initiative = 8         # optional: d20 + this orders combat rounds
on_noticing = "shout"  # what catching a sneaker means:
                       #   "shout"  – public discovery (monster default)
                       #   "quiet"  – says nothing; only seen_by.<id> marks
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

**NPCs** (`content/demo/npcs/<id>.toml`) — an `[npc]` block (`id`, `name`,
`description`, `start`, `perception`, `on_noticing` = `"quiet"` (default)
or `"shout"` — NPCs don't fight — `private`, `farewell`) plus the dialogue
steps of §4. Players address them by id **or by name** (`hablar Tolo`,
case- and accent-insensitive; one word of the name, of 3+ letters, is
enough if only one NPC has it), so give NPCs names people will naturally
type. Placement is separate: world placements are `[[npcs]]` in
campaign.toml, chapter placements are `[[chapters.<id>.npcs]]` in the
adventure (§5).

### Talking to creatures: the parley

A player can `hablar <creature>` to a creature your adventure places in
their room. What it says is the adventure's `[parley.<creature>]` (the
creature must be placed by some chapter), a dialogue graph like any other,
with a few extra option fields:

```toml
[parley.bandido]
start = "cruce"

[parley.bandido.steps.cruce]
prompt = "«¿Y tú qué miras? Esto es propiedad del Cuervo.»"

  [[parley.bandido.steps.cruce.options]]
  text = "Intimidarlo"                        # shown as «Intimidarlo (ATQ)»
  check = { you = "attack", vs = "damage" }   # d100 <= 50 + yours - theirs
  lore = "El bandido traga saliva y se va."
  creature = "retreats"                       # leaves the room: no fight, no kill
  set_adventure_flags = ["guardia_se_fue"]    # what a chapter edge reads (any option can)
  fail_lore = "«¿Me amenazas a mí?»"
  fail_creature = "attacks"                   # ...or fail_next = "<step>"
```

- Your stats for `you`: attack, hit_chance, stealth, perception, initiative.
  The creature's for `vs`: damage, hit_chance, perception, initiative.
  Yours count what you wear, like everywhere: `attack` is the ATQ `estado`
  shows, weapon included.
- `creature` goes on an ending. `retreats` removes the creature from the
  room and grants no `defeated.*` (nobody beat it); `attacks` starts a fight
  with its free strike.
- Give the edge that the creature's death opens a twin that reads your
  `set_adventure_flags`, so talking gets the players through as well as
  fighting does. Write a chapter `announce` that fits both endings.
- No parley means «no está para charlas». There is no talking mid-fight.
  Talking gives away a hidden player.

## 7. Quests, factions, raids

**Quests** (`content/demo/quests/*.toml`): ordered objectives, each `done_when`
(the DSL); progress advances automatically when flags move. Two ways in,
usable together: `start_when` (automatic) or an option's `give_quest`.
A *group* quest simply reads `world.*` flags — shared state, shared advance.
An objective without `id` gets `objective_1`, `objective_2`…; give it one
if you may ever reorder them.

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
# (not take_items: a completion can't be refused and retried)
```

**Factions** (`content/demo/factions/*.toml`): identity only — id, name,
description. What belonging costs or grants is *your* incentive design:
recruitment options gated by `faction.none`, creature stances, raid odds,
`keep` conditions on channels. Membership is exclusive (one settlement slot
per radio forces the choice).

**Raids** (`[[raids]]` in campaign.toml): a band that passes every
`every` seconds (times 0.5–1.5, seeded), picks ONE room of its `locations`
with somebody in it, and robs each character there with `chance`% (default
50) for `amount` gold (dice, default `"1d6"`). Per faction,
`[raids.factions.<id>] chance_mod` shifts the odds (−100 = untouchable);
a matching `[[raids.stances]]` rule (§11) *replaces* the faction entry.
Raids never take more gold than owned, rob the hidden too, and skip anyone
inside an adventure. A raid may also carry `take_items = ["pocion"]`: a
robbed character loses one copy of each listed item they carry (repeat an
id to take more), what they wear included — losing the last copy takes it
off.

```toml
[[raids]]
id = "los_cuervos"
description = "La banda del Cuervo baja al pueblo."
locations = ["plaza", "taberna"]
every = 900
chance = 40
amount = "1d6"
  [raids.factions.cuervos]
  chance_mod = -100
```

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

**Settlements** — THE PRIZE. A template the game activates: a
`found_settlement = "<id>"` (on a dialogue option, or in a quest's
`[complete]`) raises the town whole at once — a new walkable room in the
world, a public announcement in `region`, a freshly minted key delivered to
every living member of `faction`, and the DM radio's settlement slot
provisioned live.

`found_when` is the chain, and the engine checks it against the founder
when `found_settlement` fires: if it isn't complete, nothing is founded and
the founder hears it isn't time yet. Put the chain's faction in it too
(`faction.milicia`) if only members may found.

```toml
[settlements.el_faro]
name = "El Faro"
description = "Muros nuevos sobre la loma."
region = "plaza"              # where the founding is announced
faction = "milicia"           # whose prize it is
found_when = ["quest.la_fundacion_del_faro"]   # the chain, documented; make it HARD
keep = ["faction.milicia"]
```

The settlement's id doubles as its room id and channel name; both the id
and its `name` must fit 11 bytes.

## 9. Origins

`content/demo/origins/*.toml`: `[origin]` (id, name, intro, start) + the §4
graph. Each choice trades stats (`effects` over `character_start`) and
appends a backstory line. Origins may also `set_flags`, `set_world_flags`,
`give_items`, `give_quest`, `give_channel` and `join_faction` — a character can be born
hooked into your story, or into a faction. List them in the order you
want with `order = N` in `[origin]` (then by id). The loader refuses in an
origin what makes no sense before birth: `conditions`, `clear_flags`,
`announce`, `leave_faction`, `rotate_channel`, `found_settlement`,
`take_items`, an `hp` effect (a character is born at full health: trade
`max_hp`), and adventure endings.

## 10. Budgets and hygiene — the loader has your back

Run the loader before playing (`python -m mmmrpg.engine content/demo/campaign.toml`).

**Errors** (`ContentError`, naming the file and field) stop the load:
broken references (an unknown room, NPC, monster, quest, step, item or
slot), steps or chapters nobody can reach, channel names over 11 bytes, an
item that is both equipment and usable, a broken shop, a radio name used
twice, options over the cap.

**Warnings** point at what will probably go wrong in play:

- flags read but never raised, and flags cleared but never set;
- unknown names after `has.`, `faction.`, `settlement.`, `milestones.` (and a
  malformed or zero `hitos` count, or a category nothing grants);
- typos after the engine's namespaces `defeated.`, `abandoned.`, `seen_by.`;
- verbs a chapter edge doesn't understand (§3);
- a settlement nothing founds, a secret channel nothing gives;
- an item nothing gives, sells or drops; a slot no item fills; a shop that
  buys for more than it (or another shop) sells; a shop whose room id
  names rooms in several places (it opens in all of them);
- text over budget: option lists, narration that will be split, lore,
  room name + description, `welcome`, chapter arrival news, quest start
  and completion lines, what `usar` says about an item;
- `[ ]` or `{ }` in your text, and **any text outside Latin-1** (the T-Deck
  renders accents, ñ, «» and ·, but not the em dash —).

Not checked, so it's on you: `quest.` names, unknown verbs, and more than
three world rooms. The content explorer (§12b) catches much of the rest.

The hard numbers to design within:

- **3 world rooms**, **2 active adventure rooms per chapter**, **1
  settlement slot** (more settlements can exist; each player holds only
  their faction's).
- **~180 bytes** per message after formatting. Terse is a feature: this is
  telegraph fiction.
- Channel names (settlement/secret ids and adventure frequencies included)
  **≤11 bytes**.
- **Latin-1 only** in player-facing text: use `:` or `...` instead of `—`/`…`.

Determinism: every roll (creation, combat, dialogue, raids, stealth) comes
from seeded, persisted streams — a whole campaign is reproducible from its
seed. The one exception is channel keys (secret channels and settlements),
which use real entropy on purpose.

## 11. Milestones: the braided progression

There are no levels. Progression is **milestones**: flags you declare under
the convention `milestone.<category>.<id>`, granted through the ordinary
vocabulary (`set_flags` from any option, quest or origin), and read in bulk
by the counting condition `milestones.<category>.<n>` — "at least n milestones
in that category". The world reacts to accumulated *weight*, not to a
resume: new content deposits milestones into a category and every existing
reader honors them without being edited.

```toml
# Granting one (anywhere set_flags works):
set_flags = ["milestone.combate.la_espada_de_la_piedra"]

# Reading weight (anywhere conditions work):
conditions = ["milestones.combate.3"]      # novice-tier combat content
conditions = ["milestones.politica.15"]    # veteran-tier political content
```

**Thresholds are stages, not rankings.** 3-of-20 means "novice" and gates
novice content; growing a category devalues nothing — it stratifies your
world so newcomers and veterans find different experiences in the same
rooms. (It IS tuning: adding many *easy* milestones to a category speeds up
the early thresholds.)

**The engine's first-times feed it.** When a creature dies, every combatant
earns `defeated.<criatura>` (silent, participation-credited, unrepeatable).
Convert firsts into milestones with a *recognition quest* — the quest
system IS the threshold machine, so train-by-use costs no new mechanics:

```toml
[quest]
id = "fama_de_cazador"
name = "Fama de cazador"
start_when = ["flag.defeated.goblin"]        # begins with your first kill

[[objectives]]
id = "tres_bestias"
description = "Véncelas todas: goblin, bandido, y el Cuervo."
done_when = ["flag.defeated.goblin", "flag.defeated.bandido", "flag.defeated.cuervo"]

[complete]
lore = "Ya no te miran como a un aldeano con espada."
effects = { attack = "+1", max_hp = "+1d4" }         # the "training"
set_flags = ["milestone.combate.fama_de_cazador"]          # the weight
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
  when = ["milestones.politica.5"]
  targeting = "avoid"        # a common bandit won't touch someone important

[[raids]]
# ...
  [[raids.stances]]
  when = ["milestones.combate.10"]
  chance_mod = -60           # robbing a famous hunter is bad business
```

Milestones are unrepeatable by construction (flags are sets), so the system
is grind-proof: design them as *firsts and feats*, and the pace of play
stays honest. The loader warns when a `milestones.*` read names a category
nothing grants.

### Designer rumors

Rumors don't wait for other campaigns to exist — they are content you author
(Marco's rule: hook, context, or pure flavor), and the pattern is just a
dialogue step whose options are threads to pull. See the tabernero's
`mentidero` step: each rumor's `conditions` make the board **evolve** — what
is told changes with the world (`world.*` gates), with who is asking
(`milestones.*` gates for personalized gossip), or never (flavor, like news from
far away). In a game with no graphics, rumors are the cheapest imagination
fuel you can print: they suggest without showing.

## 11b. Patterns for groups (from the demo expansion, 2026-09-25)

The demo's multiplayer content is built only from the mechanics above, and
tested over real radios with three players. The patterns, so you can reuse
them:

- **Two rooms, one door** (the mill's `la_muela`): each room has something
  to work (an NPC option or a parley) that raises its own
  `set_adventure_flags`; the chapter edge needs BOTH flags. A group splits
  up and finishes together; a lone player can still walk between the rooms.
  Say it in the fiction on both sides: «hay que abrir la compuerta
  (acequia) y soltar el freno (molienda)».
- **A choice that splits the party** (Jacinta's chest): a `decision = true`
  step in a public scene; one option carries personal gain, another a
  personal mark, a third `move_to` to the other room of the chapter. Each
  player carries their own outcome; nobody argues over one.
- **One part each** (el pan del invierno): each contribution option reads
  `not.flag.aporte_al_pan` and sets it, and raises its own world flag; the
  quest's objectives read the world flags, so it completes for everyone
  holding it once all parts exist. Caveat: whoever holds the quest is paid,
  contribution or not.
- **Two rival factions, one pact** (la tregua del camino): each side gives
  its word to its own NPC (`world.palabra_de_*`); whoever speaks second
  decides: seal (`tregua_sellada`) or betray (`tregua_rota`). A bridge flag
  (`tregua_resuelta`) lets the quest end either way (conditions are AND
  only). Make sealing pay more than betraying, or the second player always
  betrays; and give the outcome a mechanical echo (the patrol's
  `[[raids.stances]]` read `world.tregua_*`).
- **Talk instead of fight** (the vigía's parley): bribe, a `check`, and a
  question that loops back; `creature = "retreats"` + an adventure flag that
  opens the same edge its death opens.
- **One sees, another acts** (the crypt): Pascual, hidden behind a crack,
  shows whoever talks to him the goblin's trick (a character flag). That
  player can expose it in the parley, or tell whoever holds the voice where
  to look; the parley also offers the right answer to everyone, among wrong
  ones. Information becomes something players pass along over the radio.
- **Pay or help** (El Faro): the founding quest needs two world flags
  (wood and a guard). One player can buy both; a group can split them, one
  paying the wood and another standing guard. Keep the solo path's price
  equal to the sum of the parts, so a group saves effort, not gold.
- **The world remembers** (`world.molino_liberado`, rumors in the
  mentidero, NPC lines gated on `flag.rep.*`): every group outcome should
  echo somewhere players can hear it.

## 12. The tutorial pattern

`content/demo/npcs/pregonera.toml` + `content/demo/quests/primeros_pasos.toml` are the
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

## 12b. The content explorer

`tools/content_explorer.py` answers every option of every conversation, and
takes every chapter edge and quest objective, on copies of the world. It
reports crashes, packets that don't fit or aren't Latin-1, conversations that
end without «[fin]», and options no character could ever see. An option
that takes items is answered carrying them (the trade must go through) and
again without them (a polite refusal; the talk goes on). It also uses every
usable item (carrying it, under the profile its `use` conditions need, and
once without what it takes) and buys and sells every line of every shop in
the shop's own room. It runs on the demo as part of the test suite. To see
its report on its own, for the demo or for your campaign:

    .venv/bin/python tools/content_explorer.py
    .venv/bin/python tools/content_explorer.py content/alpha/campaign.toml

## 13. Checklist for a new campaign

1. `campaign.toml`: world rooms (≤3), `character_start`, `[equipment]`
   slots, `[[shops]]`, placements; `items/` with every item anything names.
2. At least one origin, or players cannot be born.
3. An adventure with a hook your world can raise (an NPC option, a prologue).
4. Wire the loop: adventure `set_world_flags` → quest `done_when` → NPC
   dialogue that reacts (`world.*` conditions) → next hook.
5. Load it (`python -m mmmrpg.engine content/demo/campaign.toml`) and fix every warning
   before blaming anything else.
6. Run the content explorer (§12b) and the tests (`python -m pytest`).
7. Play it in the simulator (`python -m mmmrpg.host.play content/demo/campaign.toml`),
   then on radios: the air finds what the simulator can't.

## 14. What the engine can't do yet (and the workaround)

Found while writing the demo. Each is a known gap, not an oversight in your
content; whether and how to close it is a design decision still open.

- **No OR in conditions.** Two outcomes that must both finish a quest need
  a bridge flag raised by both (`tregua_resuelta`).
- **No "quest in progress".** `quest.<id>` means finished. Raise your own
  flag when the quest is given (`sabe_del_pan`) and read that.
- **Dialogue can't read adventure flags.** An NPC's `flag.*` reads the
  character, so an NPC inside an adventure can't react to the instance's
  progress. Mirror it with a character flag set by the same option, or
  accept a line that stays true either way.
- **Group rewards pay everyone holding the quest**, contributors or not.
  Tie the personal payoff to the contribution option itself, and keep the
  quest's `[complete]` modest.
- **No timers.** A world flag stays up until content clears it; a "truce
  for a week" can't expire on its own.
- **No simultaneous action.** A two-room puzzle is two independent flags,
  so a lone player can always do both halves; write it as a group
  convenience, not a lock.
- **Door flags stick on a refused entry.** An option that enters an
  adventure applies its flags and faction changes before the door checks
  its hook (they may be its key); if entry is refused, they stay. Its items
  and effects wait until the player is through. Raise once-only flags on
  options that don't also enter.
- **One adventure at a time** (§5).
- **No defence stat.** Equipment adds to attack, hit_chance, stealth,
  perception and initiative; armour that softens blows waits for a defence
  stat. (A `stock` limit applies to buying, not to grants or loot.)
- **No `desequipar`.** Worn equipment comes off only by putting another
  item in its slot or by losing the item (sold, traded, robbed). An item
  with a negative `bonus` stays on until then; give the player a way to
  replace it.
- **Item descriptions are not shown to players.** `description` documents
  the item for you; nothing in the game prints it yet. Put what the player
  must know in the use's `lore`, the shop's room, or a dialogue.
- **Shops have no conditions.** A shop is open to everyone standing in its
  room, always (no faction-only shop, no shop that opens after a flag), with
  unlimited gold to buy and no restocking. Gate the room instead, or trade
  through a dialogue with `take_items`/`give_items`.
