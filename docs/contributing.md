# Contributing Guide

How the codebase is put together and how to work on it without breaking its
load-bearing walls.

## Architecture in one screen

```
content/    campaigns, one folder each: demo/ (the worked example), alpha/ (in progress)
mmmrpg/     the one installable package (a namespace, so nothing generic lands
            in site-packages); its four layers:
  engine/     the game: pure Python, knows nothing of radios (engine/loader/
              is the package that turns TOML into validated `Content`)
  host/       runs the game on a radio or the simulator: session loop, channel
              plan, live provisioning (`python -m mmmrpg.host`,
              `python -m mmmrpg.host.play`)
  transport/  a mesh: Meshtastic (serial radios, channels, telemetry) and the
              simulator; knows nothing of the game
  ui/         terminal front-ends (Textual): GM cockpit and player client
scripts/    operations and radios: RF playtests, channel provisioning, calibration
tools/      for content authors, no radio: dialogue graphs, content explorer
tests/      pytest suite — fast, hardware-free
design_docs/DESIGN.md — the single source of truth for every decision
docs/       the guides (this one, campaign design, player)
```

The split between the last two is a rule: **`tools/` is for content authors
and never opens a radio; `scripts/` is operations and radios.**

Runtime files (all gitignored, paths in `mmmrpg/host/settings.py`): the world save
`saves/<campaign id>.json` (the `--sim` front-ends use
`saves/gm_cockpit_sim.json` / `saves/player_client_sim.json`), the node
`blocklist.json`, and the optional `telemetry.csv`.

Two boundaries carry the project (DESIGN §8):

1. **Engine / content.** The engine implements mechanics; TOML declares
   meaning. If a story need seems to require engine code, the right move is
   usually a new *event flag* or *option effect* — a vocabulary extension —
   not a special case. See DESIGN §16 for the full catalogue of what exists.
2. **Engine / host / transport.** The engine consumes `Message`s and emits
   `Reply`s (both defined in `mmmrpg/engine/`); a transport turns its mesh's traffic
   into that envelope; the host joins the two. The simulator and the real
   radios implement the same contract, which is why the whole game is
   testable without hardware — and portable to another mesh (MeshCore, say)
   by writing one new transport. `tests/test_architecture.py` fails if the
   engine imports a transport or a transport imports the game.

Load-bearing rules you should not "fix" without reading DESIGN first:

- **Channel 0 (LongFast) never carries game traffic.** Enforced in the
  transport; keep it that way.
- **Determinism**: all rolls come from seeded, persisted RNG streams. The
  single documented exception is secret-channel keys (real entropy). Never
  use wall-clock in the engine's persisted state; deadlines re-arm on load.
- **Presence is authorization.** Being in a room is what lets you act there;
  don't add permission layers.
- **Budgets are design constraints**: 7 channel slots, ~180-byte packets.
  Several mechanics exist *because* of these limits — check DESIGN before
  treating one as an accident.
- **Strict persistence**: `SAVE_FORMAT` bumps come with an in-place
  migration in `mmmrpg/engine/saves.py`'s `_migrate` and a changelog comment. Restore validates
  hard and names the broken reference.

## Working on it

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"   # radio + terminal UIs + pytest
.venv/bin/python -m pytest -q          # the whole suite, seconds, no hardware
```

- Tests are behavior-named (`test_a_hidden_character_is_not_drafted...`) and
  double as documentation. New mechanic → new tests + a beat in the living
  harness (`tests/test_demo_campaign.py`), which plays the demo campaign end
  to end.
- Test files are named by subject (`test_abandon.py`, `test_scenes.py`), never
  by when the bug was found; a test's history, when it matters, is one line
  of its docstring («Playtest 2026-09-24: …»). `tests/helpers.py` holds the
  shared verbs: `dm`, `ch`, `texts`, `pick`, `with_char`, `party_in_bodega`.
- Content validation: `tools/content_explorer.py` answers every option of
  every conversation and takes every chapter edge on copies of the world
  (it also runs inside the suite).
- Real-radio validation: `scripts/rf_party.py` plays the demo with the DM
  and three scripted players over real radios, and `scripts/rf_molino.py`, `rf_tregua.py` and
  `rf_cripta.py` do the same for the demo's group content.
  `scripts/calibrate.py` measures a deployment (link quality, minimal send
  gap, concurrent-player ceiling). `scripts/setup_channels.py` provisions
  a player radio.
- Heavy jobs (mutation testing, long runs) go in a memory-capped unit
  (`systemd-run --user -p MemoryMax=...`): an unbounded `mutmut` run once
  took the desktop down.
- Code, comments and commit messages are **English**; player-facing strings
  live in `mmmrpg/engine/vocab_es.py` (localizable layer); game content is Spanish.
- Every design decision goes into `design_docs/DESIGN.md` *when it is made*,
  and every mechanic change updates the §16 catalogue in the same commit.
- Milestones get an adversarial review pass before closing (the project's
  habit: reviews have caught real regressions every single time).

## Adding things

- **A mechanic**: decide the design in DESIGN.md first. Extend the model +
  loader (`mmmrpg/engine/model.py` + the right `mmmrpg/engine/loader/` module; validate
  loudly), the engine module, the player-facing words in `vocab_es.py` (read
  through `mmmrpg/engine/vocab.py`), persistence in `mmmrpg/engine/saves.py` (with a
  `SAVE_FORMAT` bump and `_migrate` step if the layout changes), tests, the
  demo campaign beat, and §16.
- **A language**: write `mmmrpg/engine/vocab_<code>.py` with the same names as
  `vocab_es.py` and list it in `mmmrpg/engine/vocab.py`'s `LANGUAGES`; a campaign
  picks it with `[campaign] language`.
- **Content**: see `docs/campaign-design-guide.md` — no code required.
- **A transport**: implement `mmmrpg/transport/base.py`'s contract; the engine and
  tests come for free.

## Entry points

```bash
python -m mmmrpg.engine <campaign.toml>          # load + validate + print a summary (and hygiene warnings)
python -m mmmrpg.host.play <campaign.toml>       # terminal simulator (REPL, several players at once)
python -m mmmrpg.host <campaign.toml> <serial-port>   # the DM node over a real radio
python -m mmmrpg.ui.gm_cockpit <campaign.toml> <serial-port | --sim>   # GM cockpit (Textual)
python -m mmmrpg.ui.player_client --sim J1 --radio <serial-port>       # player client; --sim/--radio repeatable,
                                                 #   plus --campaign <toml> and --dm <node id>
python scripts/setup_channels.py <serial-port> [--adventure <id>]   # provision a player radio
python scripts/setup_channels.py --qr [join.png] # or: the one-QR join link; --psk "<phrase>" prints a key
python scripts/calibrate.py probe | gap | ceiling   # field calibration (ports via MESH_DM_PORT/MESH_PLAYER_PORT)
python scripts/rf_party.py --sim                 # scripted RF playtest; siblings rf_molino/rf_tregua/rf_cripta;
                                                 #   radios via MESH_DM_PORT/MESH_PLAYERS, drop --sim to use them
python tools/dialogue_graph.py <file-or-content-dir> [-o out.md]   # interaction graphs as Mermaid
python tools/content_explorer.py [campaign.toml] # walk every option, item and shop line (default: the demo)
```

## Module index

One line per module, from its docstring — read the docstring for the rest.

**mmmrpg/engine/** — the game
- `__main__` — content runner: load, validate, print a summary of the world.
- `model` — the content schema: the fixed shape of everything a campaign declares.
- `state` — runtime game state (`WorldState`) and the rules that mutate it.
- `message` / `reply` — the engine's input envelope and output value (its contract with a transport).
- `dispatch` — turn an incoming message into state changes and replies.
- `delivery` — pack replies for the air: fewer packets, whole option lists, trustworthy order.
- `commands` — command grammar and parser.
- `names` — match what a player types against what the world calls things.
- `render` — player-facing text rendering, one place per piece of text.
- `vocab` / `vocab_es` — the language in force / the Spanish words players type and read.
- `conditions` — the condition language's grammar, one reading for everyone.
- `grants` — what a grant does to the world (the state half of the option vocabulary).
- `reserved_flags` — the flag names the engine raises or reads itself.
- `errors` — `ContentError`, `SaveError`, `GmError`: errors aimed at humans.
- `creation` — guided character creation over an origin's decision graph.
- `interaction` — the interaction walker: NPC dialogue, parleys, adventure prologues.
- `movement` — every way a character changes room.
- `combat` — turn machine for combat encounters.
- `stealth` — the awareness layer, soft by design.
- `story` — chapter transitions inside a running adventure.
- `quests` — sidequests: ordered objectives.
- `items` — `comprar`, `vender`, `usar`, `equipar`.
- `abandon` — walking away from an adventure or a quest.
- `raids` — bands that periodically pass through the open world.
- `settlements` — the world's topology growing by player action.
- `secret_channels` — keys as game objects: minted, delivered, rotated.
- `gm` — the game master's levers (engine operations, not UI).
- `saves` — snapshot the runtime state, restore it strictly, keep it on disk.

**mmmrpg/engine/loader/** — TOML in, validated `Content` out (`load_content`)
- `content` — `Content`: the one boot artifact everything holds.
- `fields` — small TOML readers that fail with a `ContentError` naming file and field.
- `campaign` — `campaign.toml`: world, rooms, equipment slots, shops, secret channels, settlements, raids, placements.
- `items` — the item registry (`items/*.toml`): equipment, usables and their `use` block.
- `adventures` — the bestiary and adventures (rooms, chapter graph, encounters, prologue, parleys).
- `interactions` — the interaction graph shared by origins, prologues, NPCs and parleys.
- `people` — origins, NPCs and factions.
- `quests` — quests and their `[complete]` block.
- `stances` — how a creature or raid treats a character, by faction or condition.
- `validate` — cross-file checks; the first problem raises.
- `hygiene` — warnings for content that loads but will probably go wrong in play.

**mmmrpg/host/** — runs the game on a radio or the simulator
- `__main__` — the DM node over a real Meshtastic radio.
- `play` — interactive game REPL over the simulated transport.
- `session` — `HostSession`: one live DM-node session as a loop step every front-end embeds.
- `channel_plan` — which radio slot carries which room, by role.
- `live_provisioning` — rewriting the DM radio's channel slots while the game runs.
- `radio` — opening the DM radio and checking it is tuned like the players'.
- `settings` — file paths, timings, environment knobs (`MESH_REPLY_DELAY`, `MESH_DEBUG`, `MESH_TELEMETRY`).

**mmmrpg/transport/** — a mesh, knows nothing of the game
- `base` — the transport contract.
- `sim` — the simulated transport: the whole game without a radio.
- `meshtastic_transport` — real Meshtastic over a serial radio.
- `channels` — the canonical physical-channel layout (slot 0 never carries game traffic).
- `provision` — writing a radio's channel slots and air settings over serial.
- `radio_config` — region, preset, frequency slot and power, from `radio.toml`.
- `calibration` — pure measurement logic for field calibration.
- `telemetry` — structured CSV telemetry, one row per event.

**mmmrpg/ui/** — Textual front-ends on `HostSession`
- `gm_cockpit` — the GM cockpit (TUI).
- `player_client` — the player client: one window, many players.
- `links` — what a client tab talks through (a radio or the simulated hub).
- `widgets` — widgets both front-ends share.

**scripts/** — operations and radios
- `setup_channels` — provision a radio with the game's channels, by role (or print the join QR).
- `calibrate` — measure a deployment's radios and advise the numbers.
- `rf_bench` — the shared harness of the scripted RF playtests (`--sim` runs them without radios).
- `rf_party` — scripted party playtest: one DM radio, three player radios.
- `rf_molino`, `rf_tregua`, `rf_cripta` — three-player playtests of the demo's group content.

**tools/** — for content authors, no radio
- `dialogue_graph` — render interaction graphs as Mermaid.
- `content_explorer` — content-QA explorer: walks every campaign reachable state and reports issues.
