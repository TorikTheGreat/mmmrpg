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

# --- Dispatcher / gameplay messages ---
NO_CHARACTER = "aún no tienes personaje. Escribe «crear <nombre>» para empezar."
NOT_IMPLEMENTED = "«{verb}» todavía no está disponible."
STATUS = "{name} — PV {hp}/{max_hp} · ATQ {attack} · PREC {hit_chance}% · Oro {gold}"
LOOK_HERE = "Contigo aquí: {who}."
LOOK_ALONE = "Estás solo aquí."
HELP = (
    "Comandos: mirar · estado · inventario · comprar <objeto> · ir <lugar> · "
    "!atacar <objetivo> (en canal). Sin personaje: «crear <nombre>»."
)

# --- Character creation ---
STAT_LABELS = {"max_hp": "PV máx", "gold": "Oro", "attack": "ATQ", "hit_chance": "PREC"}
ALREADY_HAS_CHARACTER = "ya tienes un personaje: {name}."
ASK_DESCRIPTION = "Creando a {name}. Descríbelo en una línea, o «-» para omitir."
CHOOSE_ORIGIN = "Elige tu origen:\n{options}"
INVALID_CHOICE = "Elige un número de la lista."
CHOICE_MADE = "{lore}  ({effects})"
BORN_SUFFIX = "Naces en {location}."
