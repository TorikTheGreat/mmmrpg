# Contributing Guide

How the codebase is put together and how to work on it without breaking its
load-bearing walls.

## Architecture in one screen

```
content/    TOML — campaigns, adventures, bestiary, NPCs, quests, factions
engine/     the game: pure Python, knows nothing of radios
host/       runs the game on a radio or the simulator: session loop, channel
            plan, live provisioning (`python -m host`, `python -m host.play`)
transport/  a mesh: Meshtastic (serial radios, channels, telemetry) and the
            simulator; knows nothing of the game
ui/         terminal front-ends (Textual): GM cockpit and player client
scripts/    field tools: RF playtests, channel provisioning, calibration
tools/      design tools (dialogue graph renderer)
tests/      pytest suite — fast, hardware-free
design_docs/DESIGN.md — the single source of truth for every decision
docs/       the guides (this one, campaign design, player)
```

Two boundaries carry the project (DESIGN §8):

1. **Engine / content.** The engine implements mechanics; TOML declares
   meaning. If a story need seems to require engine code, the right move is
   usually a new *event flag* or *option effect* — a vocabulary extension —
   not a special case. See DESIGN §16 for the full catalogue of what exists.
2. **Engine / host / transport.** The engine consumes `Message`s and emits
   `Reply`s (both defined in `engine/`); a transport turns its mesh's traffic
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
  migration in `store._migrate` and a changelog comment. Restore validates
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
- Content validation: `tests/content_explorer.py` answers every option of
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
  live in `engine/vocab_es.py` (localizable layer); game content is Spanish.
- Every design decision goes into `design_docs/DESIGN.md` *when it is made*,
  and every mechanic change updates the §16 catalogue in the same commit.
- Milestones get an adversarial review pass before closing (the project's
  habit: reviews have caught real regressions every single time).

## Adding things

- **A mechanic**: decide the design in DESIGN.md first. Extend the model +
  loader (validate loudly), the engine module, `vocab_es.py`, persistence
  (with migration), tests, the demo campaign beat, and §16.
- **Content**: see `docs/campaign-design-guide.md` — no code required.
- **A transport**: implement `transport/base.py`'s contract; the engine and
  tests come for free.
