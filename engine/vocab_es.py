"""Spanish player-facing vocabulary — the localizable UI layer.

Kept separate from the (English) parser logic, mirroring the content vs
engine split: canonical verb ids are English; what the player types and
reads is localizable text. To localize to another language, add a sibling
`vocab_<lang>.py` with the same shape.
"""

# Typed keyword -> canonical verb id (see engine/commands.py).
KEYWORDS = {
    "crear": "create",
    "mirar": "look",
    "ver": "look",
    "estado": "status",
    "stats": "status",
    "inventario": "inventory",
    "inv": "inventory",
    "ir": "move",
    "comprar": "buy",
    "atacar": "attack",
    "ayuda": "help",
    "help": "help",
}

# Player-facing messages (Spanish).
UNKNOWN = "comando desconocido: «{kw}». Escribe «ayuda»."
EMPTY_AFTER_PREFIX = "comando vacío tras «!»."

# Per-verb usage hints, shown when the arguments are missing.
USAGE = {
    "create": "uso: crear <nombre>",
    "move": "uso: ir <ubicación>",
    "buy": "uso: comprar <objeto>",
    "attack": "uso: !atacar <objetivo>",
}
