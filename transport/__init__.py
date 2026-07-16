"""Transport layer (DESIGN §8).

Isolates game logic from the mesh platform. The engine talks to `Transport`
(abstract); development uses `SimTransport` (in-memory / REPL), and the
playtest uses the real Meshtastic implementation (Hito 8) — without the
engine changing.
"""
