"""Transport layer.

Isolates game logic from the mesh platform. The engine talks to `Transport`
(abstract); development uses `SimTransport` (in-memory / REPL), and the
playtest uses the real Meshtastic implementation — without the engine
changing.
"""
