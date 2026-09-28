"""The host: runs the game on a real radio (or the simulator).

Three layers, each ignorant of the one it doesn't touch (DESIGN §8):

    engine/     the game — rules, state, content; knows nothing of radios
    host/       this package — the session loop, which channel carries which
                room, live provisioning, the command line
    transport/  a mesh (Meshtastic) or the simulator — knows nothing of the game

Porting the game to another mesh means a new transport; the engine stays
untouched and this package barely changes.

Modules: `settings` (paths, timings, environment knobs), `channel_plan`
(rooms onto radio slots), `radio` (opening and checking the DM radio),
`live_provisioning` (rewriting the DM radio's slots during play), `session`
(`HostSession`: the loop every front-end embeds), `play` (the terminal
simulator), and `__main__` (`python -m host <campaign.toml> <port>`).
"""
