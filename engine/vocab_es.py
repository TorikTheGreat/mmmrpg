"""Spanish player-facing vocabulary — the localizable UI layer.

Kept separate from the (English) parser logic, mirroring the content vs
engine split: canonical verb ids are English; what the player types and
reads is localizable text. To localize to another language, add a sibling
`vocab_<lang>.py` with the same shape.
"""

# Typed keyword -> canonical verb id (see engine/commands.py). Several
# keywords may map to one verb (aliases like "inv"); a localization changes
# the KEYS only — the values are the engine's fixed ids.
KEYWORDS = {
    "crear": "create",
    "mirar": "look",
    "ver": "look",
    "estado": "status",
    "stats": "status",
    "inventario": "inventory",
    "inv": "inventory",
    "ir": "move",
    "colarse": "sneak",
    "comprar": "buy",
    "atacar": "attack",
    "hablar": "talk",
    "misiones": "quests",
    "mision": "quests",
    "canales": "channels",
    "ayuda": "help",
    "help": "help",
}

# Player-facing messages (Spanish). Two rules bind every string here:
#   - it must fit the ~180-byte packet budget after formatting (§3) — the
#     transport splits longer texts, but each split costs airtime;
#   - placeholders ({name}, {gold}...) are part of the localization contract:
#     a translation must keep them, the engine formats with keywords only.
UNKNOWN = "comando desconocido: «{kw}». Escribe «ayuda»."
EMPTY_AFTER_PREFIX = "comando vacío tras «!»."

# Per-verb usage hints, shown when the arguments are missing.
USAGE = {
    "create": "uso: crear <nombre>",
    "move": "uso: ir <ubicación>",
    "sneak": "uso: colarse <ubicación>",
    "buy": "uso: comprar <objeto>",
    "attack": "uso: !atacar <objetivo>",
    "talk": "uso: hablar <alguien>",
}

# --- Dispatcher / gameplay messages ---
NO_CHARACTER = "aún no tienes personaje. Escribe «crear <nombre>» para empezar."
NOT_IMPLEMENTED = "«{verb}» todavía no está disponible."
USE_ON_CHANNEL = "«{verb}» se hace en el canal del lugar (con !)."
USE_BY_DM = "«{verb}» se hace por privado (DM al motor)."
STATUS = ("{name} — PV {hp}/{max_hp} · ATQ {attack} · PREC {hit_chance}% "
          "· SIG {stealth} · PCP {perception} · INI {initiative} · Oro {gold}")
STATUS_FACTION = " · {faction}"    # appended when the character belongs to one
LOOK_HERE = "Contigo aquí: {who}."
LOOK_ALONE = "Estás solo aquí."
HELP_LIST_HEADER = "Comandos"
HELP_DETAIL_HINT = "Detalle: «ayuda <comando>»."
HELP_UNKNOWN = "no existe el comando «{name}». Escribe «ayuda»."
# How each command is issued, by route — shown in a command's detail.
MEDIUM = {
    "dm": "por mensaje directo al motor",
    "channel": "en el canal del lugar (con !)",
    "any": "por DM o en el canal (con !)",
}
# Command help: verb id -> (usage, one-line description). One entry per verb in
# commands.VERBS (kept in sync by a test). The medium is shown from the route.
COMMAND_HELP = {
    "create":    ("crear <nombre>", "crea tu personaje"),
    "look":      ("mirar", "dónde estás y quién hay"),
    "status":    ("estado", "tus stats: PV, ataque, precisión, sigilo, percepción, iniciativa y oro"),
    "inventory": ("inventario", "lo que llevas encima"),
    "move":      ("ir <lugar>", "moverte a otra ubicación activa; en combate, intentar huir (tirada, consume tu turno)"),
    "sneak":     ("colarse <lugar>", "entrar sin anunciarte; te nota quien te percibe"),
    "buy":       ("comprar <objeto>", "comprar en la tienda"),
    "attack":    ("atacar <objetivo>", "atacar en combate"),
    "talk":      ("hablar <alguien>", "conversar con quien esté aquí"),
    "quests":    ("misiones", "tus misiones y en qué vas"),
    "channels":  ("canales", "tus canales secretos y sus claves"),
    "help":      ("ayuda", "lista de comandos; «ayuda <comando>» para detalle"),
}

# --- Character creation ---
STAT_LABELS = {"max_hp": "PV máx", "gold": "Oro", "attack": "ATQ", "hit_chance": "PREC",
               "stealth": "SIG", "perception": "PCP", "initiative": "INI"}
ALREADY_HAS_CHARACTER = "ya tienes un personaje: {name}."
CREATING = "Creando a {name}."
ASK_DESCRIPTION = "Por último, describe a {name} en una línea — qué lo mueve, qué ama, qué odia. O «-» para omitir."
CHOOSE_ORIGIN = "Elige tu origen:\n{options}"
INVALID_CHOICE = "Elige un número de la lista."
CHOICE_MADE = "{lore}  ({effects})"
BORN_SUFFIX = "Llegas a {location}."
BORN_PUBLIC = "{name} aparece."

# --- Inventory & movement ---
INVENTORY = "Inventario: {items}"
INVENTORY_EMPTY = "Tu inventario está vacío."
CANT_GO = "No puedes ir a «{place}». Aquí puedes ir a: {options}."
GO_OPTIONS = "Ahora puedes ir a: {options}."
GO_NOWHERE = "No hay a dónde ir desde aquí ahora."
ALREADY_HERE = "Ya estás en {place}."
LEAVES = "{name} se marcha."
ARRIVES = "{name} llega."
JOINS_FIGHT = "{name} entra en la pelea."
SNEAK_NOTICED = "Notas que {name} se cuela en la sala."
SNEAK_REVEALED = "{name} estaba aquí, oculto."
SNEAK_SPOTTED = "¡{watcher} descubre a {name} colándose!"
SNEAK_POUNCED = "¡{watcher} descubre a {name} colándose y se le echa encima!"
SNEAK_OK = "Te cuelas en {location}."

# --- Shop ---
SHOP_HEADER = "En venta:"
BUY_OK = "Compras {item} por {price}o. Te quedan {gold}o."
BUY_NO_SHOP_HERE = "aquí no hay tienda."
BUY_NO_ITEM = "no existe «{item}» en la tienda."
BUY_NO_STOCK = "«{item}» está agotado."
BUY_NO_GOLD = "no te alcanza: «{item}» cuesta {price}o y tienes {gold}o."

# --- NPCs and interactions ---
LOOK_NPCS = "Puedes hablar con: {who}."
NO_NPC = "aquí no hay nadie que se llame «{npc}»."
DIALOGUE_LEFT = "Dejas la conversación atrás."
DIALOGUE_OVER = "No hay más que decir."
CANT_AFFORD = "No te alcanza: cuesta {cost}o y tienes {gold}o. Reúne más e inténtalo."
RECEIVED = "Recibes: {items}."
ENTRY_LOCKED = "Todavía no ves cómo entrar ahí."

# --- Secret channels ---
CHANNEL_DELIVERED = "Canal secreto — nombre: {name}\nclave: {psk}\nAñádelo en la app con ese nombre y clave, tal cual."
CHANNEL_LINE = "{name} — clave: {psk}"
NO_CHANNELS = "No tienes canales secretos."

# --- Settlements ---
SETTLEMENT_FOUNDED = "¡{name} se alza! Un asentamiento nuevo existe desde hoy."

# --- Factions and raids ---
JOINED_FACTION = "Ahora perteneces a {name}."
LEFT_FACTION = "Dejas atrás a {name}. Nadie te lo va a olvidar solo."
RAID_ROBBED_PUBLIC = "Le vacían los bolsillos a {name}."
RAID_ROBBED = "Te quitan {gold}o."

# --- Sidequests ---
QUEST_STARTED = "Nueva misión — {name}: {description}\nAhora: {objective}"
QUEST_ADVANCED = "{name} — ahora: {objective}"
QUEST_DONE = "Misión cumplida — {name}."
QUEST_LINE = "{name} — {objective}"
QUEST_LINE_DONE = "{name} — cumplida"
NO_QUESTS = "No tienes misiones."
NO_ADVENTURE_SLOT = "Ahora no es el momento — inténtalo más tarde."
ALREADY_INSIDE = "Ya estás en medio de otra aventura."

# --- Combat ---
ATTACK_NO_TARGET = "no hay «{target}» aquí."
ATTACK_MISS = "{attacker} falla contra {target}."
ATTACK_HIT = "{attacker} golpea a {target} por {damage}."
MONSTER_DOWN = "{target} cae."
LOOT = "{attacker} recoge {loot} de oro."
NOT_YOUR_TURN = "no es tu turno."
YOU_ARE_DEAD = "estás muerto. Escribe «crear <nombre>» para un nuevo personaje."
ADVENTURE_OVER = "la aventura ha terminado."
CANT_MOVE_IN_COMBAT = "no puedes moverte en pleno combate."
CANT_MOVE_TRAPPED = "no puedes moverte: estás atrapado."
FLEE_OK = "{name} huye de la pelea."
FLEE_FAIL = "{name} intenta huir y no lo consigue."
FIGHT_DISSOLVES = "La pelea se disuelve: no queda nadie que pelear."
PLAYER_DOWN = "{name} cae."

# --- Turn machine ---
TURN_ANNOUNCE = "Turno de {name} — {secs}s."
TURN_REMIND = "Turno de {name} — quedan {secs}s."
TURN_EXPIRED = "{name} pierde el turno."
COMBAT_VICTORY = "¡Victoria!"
COMBAT_DEFEAT = "Derrota. El grupo cae."
