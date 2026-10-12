"""Spanish: every word a player (or the GM at a front-end) types or reads.

One module per language, all with the same names; engine/vocab.py puts the
campaign's language in force and every module reads its words through it.
The engine's logic stays English — canonical verb ids, flags, messages to
the operator — so translating the game is writing a sibling
`vocab_<lang>.py`, never touching an engine module.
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
    "vender": "sell",
    "atacar": "attack",
    "hablar": "talk",
    "misiones": "quests",
    "mision": "quests",
    "canales": "channels",
    "ayuda": "help",
    "help": "help",
    "repetir": "repeat",
    "usar": "use",
    "equipar": "equip",
    "abandonar": "abandon",
}

# Player-facing messages (Spanish). Two rules bind every string here:
#   - it must fit the ~180-byte packet budget after formatting — the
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
    "sell": "uso: vender <objeto>",
    "attack": "uso: !atacar <objetivo>",
    "talk": "uso: hablar <alguien>",
    "use": "uso: usar <objeto>",
    "equip": "uso: equipar <objeto>",
}

# --- Dispatcher / gameplay messages ---
NO_CHARACTER = "aún no tienes personaje. Escribe «crear <nombre>» para empezar."
NOT_IMPLEMENTED = "«{verb}» todavía no está disponible."
USE_ON_CHANNEL = "«{verb}» se hace en el canal del lugar (con !)."
USE_BY_DM = "«{verb}» se hace por privado (DM al motor)."
# Spelled out rather than composed from STAT_LABELS: the sheet shows current
# over max PV and a % on PREC, which the labels (made for effect deltas like
# «PV máx +2») don't carry.
STATUS = ("{name}: PV {hp}/{max_hp} · ATQ {attack} · PREC {hit_chance}% "
          "· SIG {stealth} · PCP {perception} · INI {initiative} · Oro {gold}")
STATUS_FACTION = " · {faction}"    # appended when the character belongs to one
STATUS_PLACE = " · en {place}"     # where you are: a DM-only player never sees channels
LOOK_HERE = "Otros jugadores aquí: {who}."
LOOK_ALONE = "No hay otros jugadores aquí."   # NPCs and creatures get their own lines
LOOK_CREATURES = "Hay aquí: {who}."
LOOK_PARTY = "Aquí: {who}."        # a room described on its channel, for everyone
CHAPTER_POINTER = "La historia avanza: sigue en el canal {channel}."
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
    "buy":       ("comprar <objeto>", "comprar en la tienda del lugar donde estás"),
    "sell":      ("vender <objeto>", "vender a la tienda del lugar algo que compre; te paga en oro"),
    "attack":    ("atacar <objetivo>", "atacar en combate"),
    "talk":      ("hablar <alguien>", "conversar con quien esté aquí; en una aventura, «!hablar» en el canal abre la escena al grupo"),
    "quests":    ("misiones", "tus misiones activas; «misiones cumplidas» para las terminadas"),
    "channels":  ("canales", "tus canales secretos y sus claves"),
    "help":      ("ayuda", "lista de comandos; «ayuda <comando>» para detalle"),
    "use":       ("usar <objeto>", "usar algo que llevas (qué hace depende del objeto); en combate gasta tu turno"),
    "equip":     ("equipar <objeto>", "ponerte equipo: suma a tus stats mientras lo llevas puesto; uno por tipo; en combate gasta tu turno"),
    "abandon":   ("abandonar [misión]", "dejar la aventura en la que estás, o una misión"),
    "repeat":    ("repetir", "el DM te reenvía su último mensaje; «!!» repite tu último comando"),
}

# --- Character creation ---
STAT_LABELS = {"max_hp": "PV máx", "hp": "PV", "gold": "Oro", "attack": "ATQ", "hit_chance": "PREC",
               "stealth": "SIG", "perception": "PCP", "initiative": "INI"}
ALREADY_HAS_CHARACTER = "ya tienes un personaje: {name}."
CREATING = "Creando a {name}."
ASK_DESCRIPTION = "Por último, describe a {name} en una línea: qué lo mueve, qué ama, qué odia. O «-» para omitir."
CHOOSE_ORIGIN = "Elige tu origen:"
INVALID_CHOICE = "Elige un número de la lista."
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

# A room named with the channel that carries it, when the two differ.
LOC_REF_CHANNEL = "{name} (canal {channel})"
DEST_REF_CHANNEL = "{name} ({id}, canal {channel})"   # a place to `ir`: name, id to type, channel

# --- Shops ---
SHOP_HEADER = "En venta:"
SHOP_LINE = "{name} ({id}): {price}o{stock}"
SHOP_STOCK = " [x{n}]"      # appended to SHOP_LINE for an item of limited stock
SHOP_BUYS_HEADER = "Aquí compran:"
SHOP_BUYS_LINE = "{name} ({id}): {price}o"
BUY_EQUIP_HINT = "Es equipo: escribe «equipar {id}» para que cuente."
BUY_OK = "Compras {item} por {price}o. Te quedan {gold}o."
BUY_NO_SHOP_HERE = "aquí no hay tienda."
BUY_NOTHING_SOLD = "aquí no se vende nada."
BUY_NO_ITEM = "no existe «{item}» en la tienda."
BUY_NO_STOCK = "«{item}» está agotado."
BUY_NO_GOLD = "no te alcanza: «{item}» cuesta {price}o y tienes {gold}o."
SELL_NOT_WANTED = "aquí no compran {item}."
SELL_OK = "Vendes {item} por {price}o. Tienes {gold}o."
# Selling the last copy of what you have on takes it off (state.remove_items).
SELL_OK_WORN = "Vendes {item} por {price}o; ya no está en uso. Tienes {gold}o."

# --- NPCs and interactions ---
LOOK_NPCS = "Puedes hablar con: {who}."
NO_NPC = "aquí no hay nadie que se llame «{npc}»."
END_MARK = "[fin]"      # every conversation's last line (Marco, 2026-09-25)
OPTION_LEAVE = "Terminar"   # the engine's own last option, always numbered LEAVE_CHOICE
DIALOGUE_LEFT = f"Dejas la conversación atrás. {END_MARK}"
DIALOGUE_OVER = f"No hay más que decir. {END_MARK}"
DIALOGUE_ENDED = f"Terminas la conversación. {END_MARK}"
SCENE_ENDED = "{name} termina la conversación. " + END_MARK
CREATURE_SILENT = "{name} no está para charlas."
PARLEY_IN_COMBAT = "En plena pelea no hay charla con {name}."
CREATURE_RETREATS = "{name} se retira."
CHECK_OK = "({stat}: lo logras)"
CHECK_FAIL = "({stat}: fallas)"
STILL_TALKING = "Sigues hablando con {who}. Responde con un número:"
NOTHING_TO_REPEAT = "No hay nada que repetir todavía."
NO_OPEN_QUESTION = "No tienes ninguna pregunta abierta. Para hablar con alguien: «hablar <nombre>»."
SCENE_LISTENING = "Tu personaje escucha la conversación de {name}."
SCENE_SILENT = "{name} se queda callado. Cualquiera puede responder (!número)."
SCENE_TAKEOVER = "{name} toma la palabra."
SCENE_ONLY_ADVENTURE = "Las escenas en grupo son solo en aventuras. Habla por mensaje directo: «hablar {npc}»."
SCENE_PRIVATE_NPC = "{name} prefiere hablar a solas: escríbele por mensaje directo."
DECISION_WAITING = "{who} espera tu decisión. Responde con un número:"
DECISION_OPEN = "Cada uno decide por su cuenta: responde !número aquí, o por mensaje directo."
DECISION_CHOICE = "{name}: {choice}"
CANT_AFFORD = "No te alcanza: cuesta {cost}o y tienes {gold}o. Reúne más e inténtalo."
# An option (or a use) that takes items you don't all carry: nothing happens.
MISSING_ITEMS = "Te falta: {items}. Inténtalo cuando lo tengas todo."
MISSING_ITEMS_MANY = "Te faltan: {items}. Inténtalo cuando lo tengas todo."   # 2+ copies

# --- Items, gold & equipment ---
RECEIVED = "Recibes: {items}."
GAVE = "Entregas: {items}."
# What you wore and no longer carry (traded, used up or robbed) is taken off.
TAKEN_OFF = "Ya no usas: {items}."
IN_DEBT = "No te alcanza: quedas debiendo {amount} de oro."
# An item is always shown with its id, the one word to type (Marco,
# 2026-09-25): the shop listed it, the inventory and rewards didn't.
ITEM_REF = "{name} ({id})"
ITEM_REF_WORN = "{name} ({id}, en uso)"
ITEM_COUNT = "{ref} x{n}"
USE_NOT_CARRIED = "no llevas «{item}»."
USE_IS_EQUIPMENT = "{item} no se usa: se equipa. Escribe «equipar {id}»."
USE_NO_EFFECT = "{item} no tiene un uso directo."
USE_ALREADY_FULL = "Ya estás al máximo de PV; guardas {item}."
USE_REFUSED = "Ahora no puedes usar {item}."      # its `conditions` don't hold
# {effects} is « (PV +6)», or empty when the use has no stat effects.
USE_DONE = "Usas {item}{effects}."
USE_HP_NOW = "Tienes {hp}/{max} PV."
USE_PUBLIC = "{name} usa {item}{effects}."
EQUIP_NOT_EQUIPMENT = "{item} no es equipo."
EQUIP_ALREADY = "Ya tienes equipado: {item}."
# {bonus} is « (ATQ +4)», or empty for equipment that adds nothing.
EQUIP_DONE = "Te equipas con {item}{bonus}. Antes: {old}."
EQUIP_DONE_FIRST = "Te equipas con {item}{bonus}."
EQUIP_PUBLIC = "{name} se equipa con {item}."
STATUS_EQUIPPED = " · {slot}: {item}"

# --- Adventure entry ---
ENTRY_LOCKED = "Todavía no ves cómo entrar ahí."
NO_ADVENTURE_SLOT = "Ahora no es el momento; inténtalo más tarde."
ALREADY_INSIDE = "Ya estás en medio de otra aventura."

# --- Abandon ---
ABANDON_WHAT = "No estás en ninguna aventura. Para dejar una misión: «abandonar <misión>»."
ABANDON_NOTHING = "no tienes ninguna misión ni aventura llamada «{what}»."
ABANDON_IN_COMBAT = "no puedes abandonar en pleno combate: primero huye («ir <lugar>»)."
ABANDONED_QUEST = "Dejas la misión {name}."
ABANDONED_ADVENTURE = "Abandonas {title}."

# --- Secret channels ---
CHANNEL_DELIVERED = "Canal secreto. Nombre: {name}\nclave: {psk}\nAñádelo en la app con ese nombre y clave, tal cual."
CHANNEL_LINE = "{name}, clave: {psk}"
NO_CHANNELS = "No tienes canales secretos."

# --- Settlements ---
SETTLEMENT_FOUNDED = "¡{name} se alza! Un asentamiento nuevo existe desde hoy."
SETTLEMENT_NOT_YET = "Todavía no es tiempo de fundar {name}."

# --- Factions and raids ---
JOINED_FACTION = "Ahora perteneces a {name}."
LEFT_FACTION = "Dejas atrás a {name}. Nadie te lo va a olvidar solo."
RAID_ROBBED_PUBLIC = "Le vacían los bolsillos a {name}."
RAID_ROBBED = "Te quitan {what}."     # what: «3o», «3o, Poción (pocion)»
RAID_GOLD = "{gold}o"

# --- Sidequests ---
# Quest lines carry the quest's name in braces (Marco, 2026-09-25): at a
# glance, in a fused packet, «this is about a quest» — [ ] are system codes,
# « » are speech, { } are quests.
QUEST_STARTED = "{{{name}}} Nueva misión. {description}\nAhora: {objective}"
QUEST_ADVANCED = "{{{name}}} Ahora: {objective}"
QUEST_DONE = "{{{name}}} ¡Misión cumplida!"
QUEST_LINE = "{{{name}}} {objective}"
QUEST_LINE_DONE = "{{{name}}} cumplida"
NO_QUESTS = "No tienes misiones activas. Las terminadas: «misiones cumplidas»."
NO_DONE_QUESTS = "Todavía no cumpliste ninguna misión."
# «misiones cumplidas»: any word starting like this asks for the finished
# quests (cumplida, cumplidos, cumplí...) — typed on a phone, the ending varies.
DONE_KEYWORD_PREFIX = "cumpli"

# --- Combat ---
ATTACK_NO_TARGET = "no hay «{target}» aquí."
ATTACK_MISS = "{attacker} falla contra {target}."
ATTACK_HIT = "{attacker} golpea a {target} por {damage}."
MONSTER_DOWN = "{target} cae."
LOOT = "{attacker} recoge {loot} de oro."
LOOT_ITEMS = "{attacker} recoge: {items}."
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
TURN_ANNOUNCE = "Turno de {name}: {secs}s."
TURN_REMIND = "Turno de {name}: quedan {secs}s."
TURN_EXPIRED = "{name} pierde el turno."
COMBAT_VICTORY = "¡Victoria!"
COMBAT_DEFEAT = "Derrota. El grupo cae."

# --- Story ---
CHAPTER_WHERE = "Ahora se juega en: {where}."
CHAPTER_ROOM = "{name}, canal {channel}"

# --- Front-ends (ui/): the GM cockpit and the player client ---
# What a GM or a player reads on the terminal apps, localized with everything
# else they read (Marco, 2026-09-27). Rich markup stays in the code.
UI_QUIT = "Salir"
UI_WARNING = "AVISO: {text}"
UI_FIELD_ROOM = "sala"
UI_FIELD_TEXT = "texto"
UI_FIELD_NODE = "nodo"
UI_FIELD_NODE_OR_WORLD = "nodo (vacío = mundo)"
UI_FIELD_FLAG = "flag"
UI_FIELD_AMOUNT = "cantidad (±)"
UI_FIELD_ITEM = "objeto"
UI_FIELD_RAID = "patrulla"
UI_FIELD_LINE = "línea"

UI_COCKPIT_TITLE = "MMMRPG — Cabina del DM"
UI_COCKPIT_READY = "cabina lista — {mode} · save {save} · «i» habla como jugador, «q» sale"
UI_MODE_SIM = "SIMULADOR"
UI_MODE_RADIO = "radio"
UI_PANEL_CHARACTERS = "PERSONAJES"
UI_PANEL_FIGHTS = "COMBATES"
UI_PANEL_ADVENTURES = "AVENTURAS"
UI_PANEL_QUESTS = "MISIONES activas: {count}"
UI_PANEL_SETTLEMENTS = "ASENTAMIENTOS: {founded}"
UI_PANEL_RAIDS = "PATRULLAS"
UI_NOBODY_YET = "— nadie aún —"
UI_NONE = "— ninguno —"
UI_NONE_RUNNING = "— ninguna corriendo —"
UI_HIDDEN = "oculto"
UI_GOLD = "{gold}o"
UI_IN_TALK = "en diálogo/creación: {nodes}"
UI_FIGHT_LINE = "{room}: turno de {who}  orden {order}"
UI_ADVENTURE_LINE = "{adventure} · cap. {chapter} · {roster}"
UI_RAID_DUE = "{raid} en {secs}s"
UI_ACT_ANNOUNCE = "Anunciar en una sala"
UI_ACT_WHISPER = "Susurrar a un jugador"
UI_ACT_SET_FLAG = "Girar flag"
UI_ACT_CLEAR_FLAG = "Limpiar flag"
UI_ACT_TELEPORT = "Teletransportar"
UI_ACT_HEAL = "Curar (PV al máximo)"
UI_ACT_GOLD = "Dar/quitar oro"
UI_ACT_ITEM = "Dar objeto"
UI_ACT_RAID = "Lanzar patrulla YA"
UI_ACT_EXPIRE = "Expirar turno"
UI_INJECT = "Hablar como jugador"
UI_INJECT_KEY = "Hablar como jugador (sim)"
UI_INJECT_SIM_ONLY = "hablar como jugador es solo del modo --sim"
UI_INJECT_FORMAT = "formato: <nodo> <canal|dm> <texto>"
UI_INJECT_EXAMPLE = "J1 dm crear Ana"

UI_CLIENT_TITLE = "MMMRPG — Cliente de jugador"
UI_YOU = "tú"
UI_NO_STATUS_YET = "— sin estado aún: escribe «estado» —"
UI_TYPE_HERE = "escribe y Enter…"
UI_DM_PLAYER = "DM a otro jugador"
UI_DM_PLAYER_PROMPT = "DM a otro jugador (el motor no lo ve)"
UI_DM_PLAYER_ECHO = "(a {node}) {text}"
UI_CLIENT = "cliente"
UI_DM_ADOPTED = "[!] adopto {node} como el nodo del DM (usa --dm para fijarlo si no es)"
UI_DM_UNKNOWN = "aún no sé el nodo del DM: decláralo con --dm o espera su primer mensaje"
# Words present in every `estado` sheet (see STATUS): how the player client
# recognizes the sheet in the traffic it receives, without peeking at the engine.
STATUS_MARKERS = ("PV ", "Oro")
