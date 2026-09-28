"""The Textual front-ends, both built on `host.session.HostSession`.

`gm_cockpit` is the game master's console over a live session (radio or
`--sim`); `player_client` is one window with a tab per player radio (or
simulated player); `links` is the seam that makes a real radio and a
simulated player look the same to a tab; `widgets` holds what both apps
share. Every word a player or the GM reads comes from `engine.vocab`, looked
up at runtime: the loaded campaign picks the language.
"""
