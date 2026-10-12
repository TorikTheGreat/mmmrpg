# MMMRPG

**Massively Multiplayer Meshed Role Playing Game** — an off-grid, text-based
multiplayer RPG in the spirit of a classic MUD, played over
[Meshtastic](https://meshtastic.org/) LoRa radios. No internet, no server
farm: one low-power "DM node" (a laptop or SBC with a radio) runs the world,
and every player is a mesh node with the stock Meshtastic app.

The image that anchors the design: a group of friends with radios at the
office, playing a background campaign while they work — turns measured in
minutes or hours, an MMO that breathes at the pace of your day. The medium's
constraints (tiny messages, no delivery guarantees, ~7 usable channels) are
not fought but **built on**: scarcity of channels is the social economy,
presence is authorization, and secrets are real cryptographic keys.

`design_docs/DESIGN.md` is the single source of truth for every design
decision and its rationale. Start there if you want the *why*; start here if
you want the *where*.

## How it works, in five lines

- Each **location** (tavern, crypt) maps to a shared **mesh channel**: everyone
  present hears everyone else there — that's the multiplayer.
- One process, the **DM node**, holds all game state and answers commands. A
  message on a channel prefixed `!` is a command; anything else is chat between
  humans, which the engine ignores. Personal actions travel by direct message.
- **Presence is authorization**: the engine ignores commands from characters
  who aren't in that room. No radio-level guarantees needed.
- A persistent **world** hosts instanced **adventures** (chapter graphs) that
  borrow the two adventure channels and give them back when they end.
- The **engine is generic; the game is content**: campaigns, NPCs, dialogues,
  quests and factions are TOML files anyone can write.

## Repository map

| Path | What lives there |
|---|---|
| `mmmrpg/engine/` | The game: state, commands, combat, interactions, quests, factions, persistence (`saves.py`), and the content loader (`mmmrpg/engine/loader/`). Knows nothing of radios — a test enforces it. |
| `mmmrpg/host/` | Runs the game on a radio (or the simulator): the session loop, which slot carries which room, live channel provisioning, `python -m mmmrpg.host`. |
| `mmmrpg/transport/` | A mesh: the abstract `Transport`, the simulated one, and Meshtastic. Knows nothing of the game — porting to another mesh means a new transport. |
| `mmmrpg/ui/` | Terminal front-ends (Textual): the GM cockpit and the player client, over a radio or simulated. |
| `content/` | Campaigns, one folder each. `content/demo/` is the demo campaign (TOML: world, shops, adventures, NPCs, quests, factions, origins, bestiary, items), the worked example for campaign authors; `content/alpha/` is the alpha campaign in progress, with its story in LaTeX under `manual/`. |
| `tools/` | Tools for campaign authors, no radio: `dialogue_graph.py` renders conversation trees as Mermaid diagrams, `content_explorer.py` walks every option of the content and reports issues. |
| `scripts/` | Operations: radio provisioning (`setup_channels.py`), calibration, scripted RF playtests (`rf_party.py` and the demo's group scenarios). |
| `tests/` | The suite, including a full two-player playthrough of the demo campaign (`test_demo_campaign.py`). |
| `design_docs/` | `DESIGN.md` (all decisions + rationale) and `HANDOFF.md` (onboarding for whoever implements next). |
| `docs/` | The guides: campaign design (EN), player (ES), contributing (EN). |

## Quickstart

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]" # radio + terminal UIs + pytest
.venv/bin/python -m pytest                         # the whole suite, no hardware
.venv/bin/python -m mmmrpg.engine content/demo/campaign.toml   # load + validate + summarize content
.venv/bin/python -m mmmrpg.host.play content/demo/campaign.toml     # play in a terminal simulator
.venv/bin/python -m mmmrpg.ui.gm_cockpit content/demo/campaign.toml --sim   # GM cockpit (TUI), no radio needed
.venv/bin/python -m mmmrpg.ui.player_client --sim J1 --sim J2            # multiplayer client (TUI), simulated
.venv/bin/python tools/content_explorer.py                        # walk every option of the content
```

The simulator REPL lets you act as several players at once:

```
J1 dm crear Grognak        # DM the engine as node J1
J1 plaza hola              # chat on the plaza channel (engine ignores it)
J1 plaza !atacar goblin    # a command on a channel
```

With real radios (two serial nodes — a DM and a player). The air settings
(region, modem preset, frequency slot, and optionally power) are the
organizer's, in `radio.toml`:

```bash
.venv/bin/python scripts/setup_channels.py /dev/ttyUSB0      # channels + radio.toml's region/slot
.venv/bin/python scripts/setup_channels.py --qr join.png   # or: ONE QR a player scans in the app
.venv/bin/python scripts/calibrate.py probe        # link quality + field calibration
.venv/bin/python -m mmmrpg.host content/demo/campaign.toml /dev/ttyUSB0              # the DM node
.venv/bin/python -m mmmrpg.ui.gm_cockpit content/demo/campaign.toml /dev/ttyUSB0         # GM cockpit over the radio
.venv/bin/python -m mmmrpg.ui.player_client --radio /dev/ttyACM0                      # player TUI over a radio
.venv/bin/python scripts/rf_party.py      # or: a scripted three-player RF run (--sim: no radios)
```

Game traffic **never** touches channel 0 (LongFast, the public Meshtastic
default) — that is a hard rule enforced in the transport layer.

## Writing content

A campaign is TOML: rooms, chapters, encounters, NPC dialogues, quests,
factions. The loader validates on load and fails with a readable error;
suspicious-but-legal content (a flag nothing sets, a message too long for one
LoRa packet) is **warned** when you run `python -m mmmrpg.engine <campaign>`.

**Start with [docs/campaign-design-guide.md](docs/campaign-design-guide.md)**
— the full authoring guide, from the mental model to every TOML schema.
`content/demo/` is its worked example, and `DESIGN.md` §16 is the canonical
catalogue of implemented mechanics. Players start at
[docs/guia-del-jugador.md](docs/guia-del-jugador.md) (español); contributors
at [docs/contributing.md](docs/contributing.md).

Language policy: code, comments and logs are **English** (this is an open
source engine); game content and everything players read is **localizable**
(the demo campaign is Spanish — playtests happen in Costa Rica).

## Status

Alpha, phase 1 (see `DESIGN.md` §15): persistence, the interaction engine,
NPCs, diegetic adventure entry, sidequests, reputation, factions, secret
channels, settlements, stealth (with initiative, fleeing and `on_noticing`
reactions) are done and playtested over real RF — the demo campaign runs
end-to-end over two radios in ~5 minutes. Field calibration exists
(`scripts/calibrate.py`): one DM radio currently sustains ~12 concurrent
players at a playable pace. Next: the open playtest.

## License

GPL-3.0 — improvements to the engine come back to everyone. Campaigns you
write are your own.
