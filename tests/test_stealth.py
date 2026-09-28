"""Stealth (hito 15): `colarse` moves you without announcing the arrival;
perception decides who was told, and initiative orders the fights.

The milestone bar: a character enters an occupied room without the channel
announcing it, and only those who passed perception know.

Determinism note: stats are unclamped on purpose, so extreme values pin the
opposed roll (stealth 200 -> nobody notices; perception 200 -> everybody
does) and these tests never depend on a particular seed.
"""

from engine import stealth
from engine.dispatch import handle_message
from engine.render import look_text
from engine.saves import restore, snapshot
from helpers import content_of, dm, enter_adventure, new_world, with_char
from engine.message import Message

GHOST = 200        # stealth nobody rolls against successfully
HAWK = 200         # perception nothing slips past


def _sneak(w, node, dest):
    return handle_message(w, Message(node, "dm", None, "DM", f"colarse {dest}"))


def _kinds(replies):
    return [(r.kind, r.target) for r in replies]


# --- the milestone bar --------------------------------------------------

def test_sneaking_in_is_not_announced_on_the_channel():
    w = new_world()
    with_char(w, "J1", location="plaza", stealth=GHOST)
    with_char(w, "J2", name="Vigía", location="taberna")
    replies = _sneak(w, "J1", "taberna")
    arrival = [r for r in replies if r.kind == "channel" and r.target == "taberna"]
    assert arrival == []                       # the room was not told
    assert w.characters["J1"].location == "taberna"
    assert w.characters["J1"].sneaking


def test_only_who_passes_perception_is_told():
    w = new_world()
    with_char(w, "J1", location="plaza", stealth=100)
    with_char(w, "J2", name="Lince", location="taberna", perception=HAWK)
    with_char(w, "J3", name="Topo", location="taberna", perception=0)
    replies = _sneak(w, "J1", "taberna")
    told = [r.target for r in replies if r.kind == "dm" and "se cuela" in r.text]
    assert told == ["J2"]
    assert w.characters["J1"].noticed_by == {"J2"}


def test_the_departure_is_still_public():
    """You vanish from where you WERE in plain sight — stealth hides the
    arrival, not the fact that you left."""
    w = new_world()
    with_char(w, "J1", location="plaza", stealth=GHOST)
    replies = _sneak(w, "J1", "taberna")
    assert any(r.kind == "channel" and r.target == "plaza" for r in replies)


# --- what `mirar` shows -------------------------------------------------

def test_look_hides_the_sneaker_from_who_missed_the_roll():
    w = new_world()
    with_char(w, "J1", name="Sombra", location="plaza", stealth=100)
    with_char(w, "J2", location="taberna", perception=HAWK)
    with_char(w, "J3", location="taberna", perception=0)
    _sneak(w, "J1", "taberna")
    assert "Sombra" in look_text(w, "J2", w.characters["J2"])
    assert "Sombra" not in look_text(w, "J3", w.characters["J3"])
    assert "Jarra" in look_text(w, "J1", w.characters["J1"])   # you know where YOU are


# --- coming out of hiding ----------------------------------------------

def test_moving_openly_reveals():
    w = new_world()
    with_char(w, "J1", name="Sombra", location="plaza", stealth=GHOST)
    _sneak(w, "J1", "taberna")
    replies = handle_message(w, Message("J1", "channel", "taberna", None, "!ir plaza"))
    assert any("oculto" in r.text for r in replies if r.kind == "channel")
    assert not w.characters["J1"].sneaking


def test_chained_sneaks_leave_no_departure_trail():
    """Once hidden, moving stealthily again broadcasts nothing at all: the
    room you leave never saw you arrive either."""
    w = new_world()
    with_char(w, "J1", location="plaza", stealth=GHOST)
    _sneak(w, "J1", "taberna")
    replies = _sneak(w, "J1", "tienda")
    assert all(r.kind != "channel" for r in replies)


# --- NPCs: the flag is the memory ---------------------------------------

def test_an_npc_that_notices_leaves_a_flag_for_the_content():
    w = new_world()
    char = with_char(w, "J1", location="plaza", stealth=0)
    _sneak(w, "J1", "taberna")                 # tabernero: perception 80 vs stealth 0
    assert "seen_by.tabernero" in char.flags
    assert "tabernero" in char.noticed_by


def test_an_npc_can_be_slipped_past():
    w = new_world()
    char = with_char(w, "J1", location="plaza", stealth=GHOST)
    _sneak(w, "J1", "taberna")
    assert "seen_by.tabernero" not in char.flags


# --- combat -------------------------------------------------------------

def _dungeon_pair(w, *, sneaker_stealth=GHOST):
    """A visible fighter and a hidden one, both in the goblin's room."""
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    sneaker = with_char(w, "J2", name="Sombra", location="plaza",
                        stealth=sneaker_stealth, hit_chance=100, attack=1)
    enter_adventure(w, "J2")
    sneaker.sneaking = True                    # snuck into the room, unnoticed
    sneaker.noticed_by = set()
    return sneaker


def test_a_hidden_character_is_not_drafted_nor_targeted():
    w = new_world()
    sneaker = _dungeon_pair(w)
    for _ in range(6):                         # several rounds of goblin swings
        handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
        if "cripta" not in w.combats:
            break
        assert "J2" not in w.combats["cripta"].order
    assert sneaker.hp == sneaker.max_hp        # never took a hit while hidden


def test_attacking_reveals_and_joins_the_fight():
    w = new_world()
    sneaker = _dungeon_pair(w)
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    replies = handle_message(w, Message("J2", "channel", "cripta", None, "!atacar goblin"))
    assert any("oculto" in r.text for r in replies if r.kind == "channel")
    assert not sneaker.sneaking
    if "cripta" in w.combats:                  # fight may have ended on that blow
        assert "J2" in w.combats["cripta"].order


def test_a_monster_that_spots_you_discovers_you_publicly():
    """A creature keeps no secrets: its notice is an immediate broadcast, so
    a hidden character never has to coexist with the fight's public turn
    order (see engine/stealth.py's docstring)."""
    w = new_world()
    w.bestiary["goblin"].perception = HAWK
    with_char(w, "J1", name="Sombra", location="plaza", stealth=0)
    enter_adventure(w, "J1")
    sneaker = w.characters["J1"]
    sneaker.location = "cripta"
    replies, pouncer = stealth.sneak_in(w, "J1", sneaker)
    assert any(r.kind == "channel" and "descubre" in r.text for r in replies)
    assert pouncer is None                     # goblin's on_noticing: shout (default)
    assert not sneaker.sneaking and sneaker.noticed_by == set()
    assert "seen_by.goblin" in sneaker.flags   # every notice leaves the mark


def test_a_monster_can_be_slipped_past_too():
    w = new_world()
    with_char(w, "J1", name="Sombra", location="plaza", stealth=GHOST)
    enter_adventure(w, "J1")
    sneaker = w.characters["J1"]
    sneaker.location = "cripta"
    replies, _ = stealth.sneak_in(w, "J1", sneaker)
    assert all(r.kind != "channel" for r in replies)
    assert sneaker.sneaking


def test_an_ambush_wakes_only_the_victim():
    """A hidden attacker's opening drafts the ambushed creature alone; a
    bystander creature enters the fight when someone attacks IT."""
    from engine.state import MonsterInstance
    w = new_world()
    with_char(w, "J1", name="Sombra", location="plaza",
              stealth=GHOST, hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    inst = w.running["cripta_del_goblin"]
    inst.monsters["rata"] = MonsterInstance(id="rata", name="Rata", hp=4,
                                            location="cripta", damage=1,
                                            hit_chance=0, loot_gold=0)
    sneaker = w.characters["J1"]
    sneaker.sneaking = True                    # snuck in past everyone
    sneaker.noticed_by = set()
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    order = w.combats["cripta"].order
    assert "goblin" in order and "rata" not in order
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar rata"))
    assert "rata" in w.combats["cripta"].order


def test_a_chapter_transition_ends_hiding():
    """The story relocates you openly: staying flagged sneaking in a room you
    never snuck into would make you permanently invisible and untargetable."""
    from engine import story
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=100)
    enter_adventure(w, "J1")
    sneaker = with_char(w, "J2", name="Sombra", location="plaza", stealth=GHOST)
    enter_adventure(w, "J2")
    sneaker.sneaking = True
    sneaker.noticed_by = set()
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    story.advance_story(w)                     # the kill flag moves the chapter
    assert not sneaker.sneaking and sneaker.noticed_by == set()


def test_a_re_rolled_node_does_not_inherit_noticed_by():
    w = new_world()
    with_char(w, "J1", name="Sombra", location="plaza", stealth=100)
    with_char(w, "J2", location="taberna", perception=HAWK)
    _sneak(w, "J1", "taberna")
    assert w.characters["J1"].noticed_by == {"J2"}
    w.forget("J2")                             # J2's character is replaced
    assert w.characters["J1"].noticed_by == set()


def test_a_downed_character_still_shows_in_look():
    w = new_world()
    with_char(w, "J1", location="plaza")
    downed = with_char(w, "J2", name="Caído", location="plaza")
    downed.hp = 0
    assert "Caído" in look_text(w, "J1", w.characters["J1"])


def test_a_whiffed_reveal_in_a_running_fight_still_drafts_you():
    """Revealed by the shout, you stand in the fight like anyone visible —
    no untargetable bystander who can also walk out freely."""
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    sneaker = with_char(w, "J2", name="Sombra", location="plaza", stealth=GHOST)
    enter_adventure(w, "J2")
    sneaker.location = "cripta"
    sneaker.sneaking = True
    sneaker.noticed_by = set()
    handle_message(w, Message("J2", "channel", "cripta", None, "!atacar nadie"))
    assert not sneaker.sneaking
    assert "J2" in w.combats["cripta"].order


def test_a_whiffed_attack_still_reveals():
    """The shout was public even if the target wasn't there."""
    w = new_world()
    with_char(w, "J1", name="Sombra", location="plaza", stealth=GHOST)
    _sneak(w, "J1", "taberna")
    replies = handle_message(w, Message("J1", "channel", "taberna", None, "!atacar nadie"))
    assert any("oculto" in r.text for r in replies if r.kind == "channel")
    assert not w.characters["J1"].sneaking


def test_an_ambush_into_a_running_fight_lands_the_strike():
    """Joining an existing fight from hiding keeps the ambush edge: the
    opening blow resolves out of order and the victim is drafted."""
    from engine.state import MonsterInstance
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    inst = w.running["cripta_del_goblin"]
    inst.monsters["rata"] = MonsterInstance(id="rata", name="Rata", hp=4,
                                            location="cripta", damage=1,
                                            hit_chance=0, loot_gold=0)
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    sneaker = with_char(w, "J2", name="Sombra", location="plaza",
                        stealth=GHOST, hit_chance=100, attack=1)
    enter_adventure(w, "J2")
    sneaker.location = "cripta"
    sneaker.sneaking = True
    sneaker.noticed_by = set()
    replies = handle_message(w, Message("J2", "channel", "cripta", None, "!atacar rata"))
    assert inst.monsters["rata"].hp == 3       # the blow landed, out of order
    order = w.combats["cripta"].order
    assert "J2" in order and "rata" in order
    assert not any("no es tu turno" in r.text for r in replies)


def test_sneaking_rolls_only_your_own_adventures_monsters():
    """Room ids are bundle-local: a bare room-id lookup could make some OTHER
    adventure's creatures roll perception against a world-side sneaker."""
    w = new_world()
    w.bestiary["goblin"].perception = HAWK
    with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")                   # the crypt is running, goblin alert
    outsider = with_char(w, "J2", name="Sombra", location="plaza", stealth=0)
    outsider.location = "cripta"               # same room ID, but NOT in the adventure
    replies, _ = stealth.sneak_in(w, "J2", outsider)
    assert not any("descubre" in r.text for r in replies)   # no phantom spot
    assert outsider.sneaking


# --- on_noticing: the reaction is content vocabulary (Marco's design) ---

def _sneak_into_crypt(w, *, stealth=0):
    """A sneaker slipping into the goblin's room, rolls forced by stats."""
    with_char(w, "J1", name="Sombra", location="plaza", stealth=stealth)
    enter_adventure(w, "J1")
    sneaker = w.characters["J1"]
    sneaker.location = "cripta"
    return sneaker


def test_a_quiet_monster_keeps_your_secret_but_marks_you():
    w = new_world()
    w.bestiary["goblin"].perception = HAWK
    w.bestiary["goblin"].on_noticing = "quiet"
    sneaker = _sneak_into_crypt(w)
    replies, pouncer = stealth.sneak_in(w, "J1", sneaker)
    assert all(r.kind != "channel" for r in replies)   # nothing public
    assert pouncer is None
    assert sneaker.sneaking                            # still hidden...
    assert "goblin" in sneaker.noticed_by              # ...but it knows
    assert "seen_by.goblin" in sneaker.flags         # and content can read it


def test_an_attack_monster_pounces_with_the_free_strike():
    """The reverse ambush: public discovery + the surprise blow, symmetric
    with the hidden player's opening strike."""
    w = new_world()
    w.bestiary["goblin"].perception = HAWK
    w.bestiary["goblin"].on_noticing = "attack"
    w.bestiary["goblin"].hit_chance = 100
    with_char(w, "J1", name="Sombra", location="plaza", stealth=0)
    enter_adventure(w, "J1")
    sneaker = w.characters["J1"]
    sneaker.location = "plaza"                 # step back out to sneak IN
    hp0 = sneaker.hp
    replies = handle_message(w, Message("J1", "dm", None, "DM", "colarse cripta"))
    assert any("echa encima" in r.text for r in replies if r.kind == "channel")
    assert not sneaker.sneaking
    assert sneaker.hp < hp0                            # the pounce landed
    assert "cripta" in w.combats                       # and the fight is on
    assert "J1" in w.combats["cripta"].order


def test_a_shouting_npc_raises_the_alarm():
    w = new_world()
    w.npcs["tabernero"].on_noticing = "shout"          # a guard-like tabernero
    with_char(w, "J1", name="Sombra", location="plaza", stealth=0)
    replies = handle_message(w, Message("J1", "dm", None, "DM", "colarse taberna"))
    assert any("descubre" in r.text for r in replies if r.kind == "channel")
    assert not w.characters["J1"].sneaking
    assert "seen_by.tabernero" in w.characters["J1"].flags


# --- initiative ---------------------------------------------------------

def test_combat_order_follows_initiative():
    """With an overwhelming initiative gap the order is deterministic:
    d20 cannot bridge +100."""
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=0, initiative=0)
    enter_adventure(w, "J1")
    with_char(w, "J2", location="plaza", hit_chance=0, initiative=100)
    enter_adventure(w, "J2")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    order = w.combats["cripta"].order
    assert order.index("J2") < order.index("J1")


# --- fleeing a fight (ir = escape attempt) and trapped.* ---------------

def _bodega_fight(w, *, stealth=0):
    """A fight in the two-room bodega, so fleeing has somewhere to run."""
    with_char(w, "J1", name="Rata", location="plaza",
              stealth=stealth, hit_chance=100, attack=1)
    w.admit("J1", "la_bodega_del_cuervo", force=True, at="patio")
    handle_message(w, Message("J1", "channel", "patio", None, "!atacar bandido"))
    return w.characters["J1"]


def test_a_clean_escape_leaves_the_fight_and_the_room():
    w = new_world()
    fleer = _bodega_fight(w, stealth=GHOST)
    replies = handle_message(w, Message("J1", "dm", None, "DM", "ir bodega"))
    assert any("huye" in r.text for r in replies if r.kind == "channel")
    assert fleer.location == "bodega"
    combat = w.combats.get("patio")
    assert combat is None or "J1" not in combat.order


def test_a_failed_escape_costs_the_turn_and_you_stay():
    w = new_world()
    w.bestiary["bandido"].perception = HAWK       # nothing slips past it
    fleer = _bodega_fight(w)
    replies = handle_message(w, Message("J1", "dm", None, "DM", "ir bodega"))
    assert any("no lo consigue" in r.text for r in replies if r.kind == "channel")
    assert fleer.location == "patio"              # still there
    assert "J1" in w.combats["patio"].order       # still in it
    # ...and the turn was spent: the machine moved on and announced anew.
    assert any("Turno" in r.text for r in replies)


def test_fleeing_out_of_turn_is_refused():
    w = new_world()
    _bodega_fight(w, stealth=GHOST)
    with_char(w, "J2", name="Otro", location="plaza", hit_chance=100)
    w.admit("J2", "la_bodega_del_cuervo", force=True, at="patio")
    handle_message(w, Message("J2", "channel", "patio", None, "!atacar bandido"))
    current = w.combats["patio"].order[w.combats["patio"].current]
    other = "J2" if current == "J1" else "J1"
    replies = handle_message(w, Message(other, "dm", None, "DM", "ir bodega"))
    assert any("no es tu turno" in r.text for r in replies)
    assert w.characters[other].location == "patio"


def test_the_last_fleeing_player_dissolves_the_fight():
    w = new_world()
    _bodega_fight(w, stealth=GHOST)
    replies = handle_message(w, Message("J1", "dm", None, "DM", "ir bodega"))
    assert "patio" not in w.combats               # nobody left to fight
    assert not any("Derrota" in r.text for r in replies)   # nobody fell either


def test_colarse_cannot_slip_out_of_a_melee():
    w = new_world()
    _bodega_fight(w, stealth=GHOST)
    replies = handle_message(w, Message("J1", "dm", None, "DM", "colarse bodega"))
    assert any("combate" in r.text for r in replies)
    assert w.characters["J1"].location == "patio"


def test_fleeing_past_a_downed_teammate_is_a_defeat_not_a_dissolve():
    w = new_world()
    _bodega_fight(w, stealth=GHOST)
    with_char(w, "J2", name="Caído", location="plaza")
    w.admit("J2", "la_bodega_del_cuervo", force=True, at="patio")
    w.characters["J2"].hp = 0
    w.combats["patio"].order.append("J2")       # downed, still in the order
    replies = handle_message(w, Message("J1", "dm", None, "DM", "ir bodega"))
    assert any("Derrota" in r.text for r in replies)   # the fallen decide the ending


def test_atrapado_also_bars_dialogue_doors():
    """A door is movement too: the cage must hold against `enter` endings."""
    from engine.interaction import _door_refusal
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("trapped.celda")
    refusal = _door_refusal(w, "J1", char, "cripta_del_goblin")
    assert refusal and any("atrapado" in r.text for r in refusal)


def test_atrapado_flags_block_all_movement_until_content_frees_you():
    """The content's shackle namespace: any trapped.* flag is the cage,
    clear_flags is the key — no engine code per cage."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("trapped.celda")
    for verb in ("ir taberna", "colarse taberna"):
        replies = handle_message(w, Message("J1", "dm", None, "DM", verb))
        assert any("atrapado" in r.text for r in replies), verb
        assert char.location == "plaza"
    char.flags.discard("trapped.celda")          # the content turns the key
    handle_message(w, Message("J1", "dm", None, "DM", "ir taberna"))
    assert char.location == "taberna"


def test_a_shout_marks_you_seen_by_everyone_present():
    """Marco's rule: the shout reveals you to ALL monsters and NPCs in the
    room, not just the shouter — the content inherits the full memory."""
    from engine.state import MonsterInstance
    w = new_world()
    w.bestiary["goblin"].perception = HAWK        # the shouter (default shout)
    with_char(w, "J1", name="Sombra", location="plaza", stealth=0)
    enter_adventure(w, "J1")
    inst = w.running["cripta_del_goblin"]
    inst.monsters["rata"] = MonsterInstance(id="rata", name="Rata", hp=4,
                                            location="cripta", damage=1,
                                            hit_chance=0, loot_gold=0,
                                            perception=0)   # blind, but it heard
    sneaker = w.characters["J1"]
    sneaker.location = "plaza"
    handle_message(w, Message("J1", "dm", None, "DM", "colarse cripta"))
    assert "seen_by.goblin" in sneaker.flags
    assert "seen_by.rata" in sneaker.flags      # everyone present learned


# --- persistence --------------------------------------------------------

def test_stealth_state_survives_a_save_cycle():
    w = new_world()
    char = with_char(w, "J1", location="plaza", stealth=40, perception=25, initiative=7)
    _sneak(w, "J1", "taberna")
    w2 = restore(snapshot(w), content_of(w))
    c2 = w2.characters["J1"]
    assert (c2.stealth, c2.perception, c2.initiative) == (40, 25, 7)
    assert c2.sneaking == char.sneaking
    assert c2.noticed_by == char.noticed_by
    assert w2.stealth_counter == w.stealth_counter
    assert snapshot(w2) == snapshot(w)         # byte-identical round trip


def test_a_dead_creature_notices_nobody():
    w = new_world()
    w.bestiary["goblin"].perception = 200
    w.bestiary["goblin"].on_noticing = "attack"
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    w.running["cripta_del_goblin"].monsters["goblin"].hp = 0
    sneaker = w.characters["J1"]
    sneaker.location = "tunel"
    dm(w, "J1", "colarse cripta")
    assert sneaker.location == "cripta" and sneaker.sneaking
    assert "seen_by.goblin" not in sneaker.flags
