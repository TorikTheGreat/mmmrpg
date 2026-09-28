"""MMMRPG — Massively Multiplayer Meshed RPG.

A deterministic, multiplayer text RPG played over a LoRa mesh: players type
short commands on Meshtastic radios, and one host radio runs the world —
public scenes on shared channels, private replies by DM — so a whole party
can adventure together with no internet and no servers, only radios.

Four subpackages, layered so each ignores what it does not touch:

    mmmrpg.engine     the game — rules, state, content, saves; knows nothing
                      of radios (stdlib only)
    mmmrpg.host       runs the engine on a real radio or on the simulator —
                      the session loop, the channel plan, live provisioning
    mmmrpg.transport  a mesh (Meshtastic) or the simulator; knows nothing of
                      the game — from the engine it imports only
                      `mmmrpg.engine.message`
    mmmrpg.ui         the terminal front-ends (Textual) built on the host:
                      the GM cockpit and the player client

`tests/test_architecture.py` enforces the layering.
"""
