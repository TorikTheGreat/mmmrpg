"""Talking to a creature: the parley (Marco, playtest 2026-09-25).

Bribe, intimidate, deceive or turn the bandit instead of fighting it. A
parley is an adventure's `[parley.<creature>]` dialogue; its options may
roll your stat against the creature's (the stealth formula), and end with
the creature leaving the room (`retreats`) or striking first (`attacks`).
"""

import pytest

from mmmrpg.engine import interaction
from mmmrpg.engine.errors import ContentError
from mmmrpg.engine.saves import restore, snapshot
from helpers import ch, content_of, dm, new_world, pick, texts, with_char

BODEGA = "la_bodega_del_cuervo"


def _at_the_patio(gold=30, **kw):
    w = new_world()
    char = with_char(w, "J1", name="Torik", location="plaza", gold=gold, **kw)
    w.admit("J1", BODEGA, force=True, at="patio")
    return w, char


def _rolls(monkeypatch, value):
    """Force the dialogue stream's next d100."""
    import random
    monkeypatch.setattr(random.Random, "randint", lambda self, a, b: value)


def test_talking_to_a_creature_opens_its_parley():
    w, _ = _at_the_patio()
    out = dm(w, "J1", "hablar bandido")
    assert w.pending["J1"].kind == "parley"
    block = next(r for r in out if r.block).text
    assert "Intimidarlo (ATQ)" in block and "(SIG)" in block    # the stat is shown


def test_a_bribe_clears_the_way_without_a_kill():
    w, char = _at_the_patio()
    dm(w, "J1", "hablar bandido")
    out = pick(w, "J1", "Ofrecerle 10 de oro")
    assert char.gold == 20
    assert w.running[BODEGA].current_chapter == "la_guarida"   # the story moved on
    assert "defeated.bandido" not in char.flags                  # nobody beat it
    assert any(r.kind == "channel" and "se retira" in r.text for r in out)


def test_a_bribe_you_cannot_afford_is_refused():
    w, char = _at_the_patio(gold=3)
    dm(w, "J1", "hablar bandido")
    pick(w, "J1", "Ofrecerle 10 de oro")
    assert char.gold == 3 and w.running[BODEGA].current_chapter == "el_patio"


def test_a_won_check_applies_the_option(monkeypatch):
    w, char = _at_the_patio(attack=5)
    dm(w, "J1", "hablar bandido")
    _rolls(monkeypatch, 1)                           # 1 <= 50 + 5 - 2
    out = pick(w, "J1", "Intimidarlo")
    assert "(ATQ: lo logras)" in texts(out)
    assert w.running[BODEGA].current_chapter == "la_guarida"


def test_a_lost_check_applies_nothing_and_the_creature_strikes(monkeypatch):
    w, char = _at_the_patio(attack=5)
    dm(w, "J1", "hablar bandido")
    _rolls(monkeypatch, 100)                         # 100 > 53
    out = pick(w, "J1", "Intimidarlo")
    assert "«¿Me amenazas a mí?»" in texts(out) and "(ATQ: fallas)" in texts(out)
    assert "patio" in w.combats                      # it attacked first
    assert w.running[BODEGA].current_chapter == "el_patio"
    assert "J1" not in w.pending


def test_the_check_is_your_stat_against_its_stat(monkeypatch):
    w, char = _at_the_patio(stealth=10)
    creature = w.running[BODEGA].monsters["bandido"]
    option = next(o for o in w.adventures[BODEGA].parleys["bandido"].steps["cruce"].options
                  if o.check_you == "stealth")
    _rolls(monkeypatch, 50 + 10 - creature.perception)
    assert interaction._check_passes(w, char, "bandido", option)
    _rolls(monkeypatch, 51 + 10 - creature.perception)
    assert not interaction._check_passes(w, char, "bandido", option)


def test_turning_the_bandit_marks_you():
    w, char = _at_the_patio()
    dm(w, "J1", "hablar bandido")
    pick(w, "J1", "«El Cuervo te paga poco")
    pick(w, "J1", "15 de oro")
    assert "bandido_comprado" in char.flags and char.gold == 15


def test_a_crow_just_shows_the_mark():
    w, char = _at_the_patio()
    char.faction = "cuervos"
    dm(w, "J1", "hablar bandido")
    pick(w, "J1", "Mostrarle la marca")
    assert w.running[BODEGA].current_chapter == "la_guarida"


def test_no_parley_in_the_middle_of_a_fight():
    w, _ = _at_the_patio(hit_chance=0)
    ch(w, "J1", "patio", "!atacar bandido")
    out = dm(w, "J1", "hablar bandido")
    assert "En plena pelea" in texts(out) and "J1" not in w.pending


def test_a_creature_without_a_parley_has_nothing_to_say():
    w, _ = _at_the_patio()
    w.adventures[BODEGA].parleys.clear()
    assert "no está para charlas" in texts(dm(w, "J1", "hablar bandido"))


def test_talking_gives_a_hidden_player_away():
    w, char = _at_the_patio()
    char.sneaking = True
    dm(w, "J1", "hablar bandido")
    assert not char.sneaking


def test_a_parley_can_be_public():
    w, _ = _at_the_patio()
    with_char(w, "J2", name="Bruno", location="plaza")
    w.admit("J2", BODEGA, force=True, at="patio")
    out = ch(w, "J1", "patio", "!hablar bandido")
    assert any(r.kind == "channel" and r.block for r in out)
    assert w.pending["J1"].mode == "scene"


def test_a_parley_survives_a_save():
    w, _ = _at_the_patio()
    dm(w, "J1", "hablar bandido")
    w2 = restore(snapshot(w), content_of(w))
    assert w2.pending["J1"].kind == "parley"
    assert "Sigues hablando con Bandido del Cuervo" in texts(dm(w2, "J1", "estado"))


# --- content checks ------------------------------------------------------------

def _graph_with(**option_fields):
    from mmmrpg.engine.model import Interaction, InteractionOption, InteractionStep
    return Interaction(start="a", steps={"a": InteractionStep(
        id="a", prompt="?", options=[InteractionOption(text="x", **option_fields)])})


@pytest.mark.parametrize("fields, parley, match", [
    ({"creature": "retreats"}, False, "parley"),
    ({"check_you": "stealth", "check_vs": "perception"}, False, "parley"),
    ({"creature": "dances"}, True, "retreats"),
    ({"check_you": "gold", "check_vs": "perception"}, True, "check you"),
    ({"check_you": "stealth", "check_vs": "hp"}, True, "check vs"),
    ({"fail_lore": "x"}, True, "needs a `check`"),
    ({"check_you": "stealth", "check_vs": "perception", "fail_next": "nada"}, True, "fail_next"),
    ({"creature": "retreats", "next": "a"}, True, "ending"),
])
def test_parley_fields_are_checked(fields, parley, match):
    from mmmrpg.engine.loader.interactions import _validate_interaction
    with pytest.raises(ContentError, match=match):
        _validate_interaction(_graph_with(**fields), "x", parley=parley)


def test_a_parley_needs_a_placed_creature(tmp_path):
    from mmmrpg.engine.loader import load_adventure, load_bestiary
    from helpers import CAMPAIGN
    bestiary = load_bestiary(CAMPAIGN.parent / "bestiary")
    src = (CAMPAIGN.parent / "adventures" / "la_bodega_del_cuervo.toml").read_text()
    path = tmp_path / "a.toml"
    path.write_text(src.replace("[parley.bandido]", "[parley.dragon]")
                       .replace("[parley.bandido.", "[parley.dragon.")
                       .replace("[[parley.bandido.", "[[parley.dragon."))
    with pytest.raises(ContentError, match="nobody to talk to"):
        load_adventure(path, bestiary)


def test_a_creature_that_kills_at_the_door_leaves_a_corpse_not_a_healed_player():
    """Review 2026-09-30: with payment after admission, a parley ending that
    lets the creature strike AND carries a heal used to apply the heal to the
    player its strike had just killed — a resurrection. Dead is dead: the
    choice stops at the death."""
    from mmmrpg.engine.model import Interaction, InteractionOption, InteractionStep
    from helpers import ADVENTURE, enter_adventure
    w = new_world()
    adventure = w.adventures[ADVENTURE]
    adventure.parleys["goblin"] = Interaction(start="s", steps={"s": InteractionStep(
        id="s", prompt="?", options=[InteractionOption(
            text="Huir por la grieta", lore="Te curas y corres.", effects={"hp": "+10"},
            creature="attacks", enter=ADVENTURE, at="tunel")])})
    char = with_char(w, "J1", location="plaza", hp=1)
    enter_adventure(w, "J1")
    goblin = w.running[ADVENTURE].monsters["goblin"]
    goblin.hit_chance, goblin.damage = 100, 5
    dm(w, "J1", "hablar goblin")
    out = texts(dm(w, "J1", "1"))
    assert not char.alive and char.hp == 0          # no resurrection
    assert "Te curas" not in out                     # the choice stopped at the death


def test_a_grant_never_touches_a_corpse():
    from mmmrpg.engine import grants
    from mmmrpg.engine.model import InteractionOption
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.hp = 0
    grants.apply(w, char, InteractionOption(text="", effects={"hp": "+10"},
                                            give_items=["pocion"], set_flags=["x"]))
    assert char.hp == 0 and "pocion" not in char.inventory and "x" not in char.flags
