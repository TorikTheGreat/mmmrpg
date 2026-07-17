from pathlib import Path

from engine import story
from engine.dispatch import handle_message
from engine.loader import load_campaign, load_origins
from engine.state import WorldState, new_character
from transport.base import Message

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
CAMPAIGN = CONTENT / "poc_adventure.toml"


def _world(world_seed=0):
    return WorldState.new(load_campaign(CAMPAIGN), load_origins(CONTENT / "origins"),
                          world_seed=world_seed)


def _spawn(w, node="J1", name="A", location="plaza"):
    c = new_character(name, w.campaign.character_start, seed=1)
    c.location = location
    w.characters[node] = c
    return c


# --- condition DSL -----------------------------------------------------

def test_condition_monster_dead():
    w = _world()
    assert not story._condition_met(w, "monster_dead.goblin")
    w.monsters["goblin"].hp = 0
    assert story._condition_met(w, "monster_dead.goblin")


def test_condition_party_at():
    w = _world()
    _spawn(w, location="entrada")
    assert story._condition_met(w, "party_at.entrada")
    assert not story._condition_met(w, "party_at.plaza")


def test_condition_party_defeated():
    w = _world()
    _spawn(w).hp = 0
    assert story._condition_met(w, "party_defeated")


def test_unknown_condition_is_false():
    w = _world()
    assert not story._condition_met(w, "quest_declined.goblin")   # aspirational content edge


# --- transitions -------------------------------------------------------

def test_reaching_the_entrance_enters_the_dungeon():
    w = _world()
    _spawn(w, location="plaza")
    handle_message(w, Message("J1", "dm", None, "DM", "ir entrada"))
    assert w.current_chapter == "dungeon"
    assert w.characters["J1"].location == "cripta"    # relocated to the dungeon's room


def test_goblin_death_enters_victory():
    w = _world()
    c = _spawn(w, location="cripta")
    c.attack, c.hit_chance = 100, 100
    w.current_chapter = "dungeon"
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    assert not w.monsters["goblin"].alive
    assert w.current_chapter == "victoria"


# --- the canonical playthrough (the PoC "done") ------------------------

def test_canonical_playthrough():
    w = _world(world_seed=1)

    def dm(text):
        return handle_message(w, Message("J1", "dm", None, "DM", text))

    def ch(loc, text):
        return handle_message(w, Message("J1", "channel", loc, None, text))

    dm("crear Grognak"); dm("2"); dm("1"); dm("1"); dm("-")   # create (mercenario)
    assert w.characters["J1"].location == "plaza"

    dm("ir tienda"); dm("comprar espada_corta")               # shop
    assert "espada_corta" in w.characters["J1"].inventory

    dm("ir entrada")                                          # descend into the crypt
    assert w.current_chapter == "dungeon"
    assert w.characters["J1"].location == "cripta"

    w.characters["J1"].attack, w.characters["J1"].hit_chance = 100, 100
    ch("cripta", "!atacar goblin")                            # slay the goblin
    assert not w.monsters["goblin"].alive
    assert w.current_chapter == "victoria"


# --- review regressions ------------------------------------------------

def test_defeat_is_announced_to_all_players():
    w = _world()
    c = _spawn(w, location="cripta")
    c.hp = 0                                          # party wiped
    w.current_chapter = "dungeon"
    replies = story.advance_story(w)                  # party_defeated -> derrota
    assert w.current_chapter == "derrota"
    assert any(r.kind == "dm" and "Derrota" in r.text for r in replies)   # not silent


def test_cannot_recreate_in_a_terminal_chapter():
    w = _world()
    c = _spawn(w, location="cripta")
    c.hp = 0
    w.current_chapter = "derrota"                     # terminal: no locations
    replies = handle_message(w, Message("J1", "dm", None, "DM", "crear Bob"))
    assert "J1" not in w.pending                      # creation refused
    assert any("terminado" in r.text.lower() for r in replies)


def test_group_transition_shows_partymates():
    w = _world()
    a = _spawn(w, node="J1", name="Ann", location="entrada")
    _spawn(w, node="J2", name="Bob", location="entrada")
    replies = story.advance_story(w)                  # both at the entrance -> dungeon
    assert a.location == "cripta"
    ann_context = next(r.text for r in replies if r.kind == "dm" and r.target == "J1")
    assert "Bob" in ann_context                       # relocated first, so the look is consistent
