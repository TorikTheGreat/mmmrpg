"""Sidequests, world flags and reputation (Hito 11). The milestone bar: a
quest defined only in content can be started, advanced and completed — and
its result survives a restart.
"""

import json

from engine import quests
from engine.dispatch import handle_message
from engine.model import Quest, QuestObjective
from engine.state import QuestProgress
from engine.saves import restore, snapshot
from helpers import ask_roque_about_the_thief, content_of, dm, new_world, texts, with_char
from engine.message import Message


def _with_quest(w, node="J1"):
    """The content path: Roque offers the errand and the player takes it."""
    with_char(w, node, location="taberna")
    ask_roque_about_the_thief(w, node)
    return dm(w, node, "2")                 # take the errand -> give_quest


# --- start, advance, complete — all from content ------------------------

def test_an_npc_can_give_a_quest():
    w = new_world()
    replies = _with_quest(w)
    assert "el_favor_de_roque" in w.characters["J1"].quests
    assert "Nueva misión" in texts(replies)
    assert "espada" in texts(dm(w, "J1", "misiones")).lower()   # current objective shown


def test_an_objective_completes_the_moment_its_condition_holds():
    w = new_world()
    _with_quest(w)
    w.characters["J1"].gold = 50
    dm(w, "J1", "ir tienda")
    replies = dm(w, "J1", "comprar espada_corta")
    progress = w.characters["J1"].quests["el_favor_de_roque"]
    assert progress.objective == 1                    # armed; now clean the crypt
    assert "ahora" in texts(replies).lower()         # and the player was told


def test_the_full_quest_rides_the_adventure_to_completion():
    """Buy the sword, enter through the hook, kill the goblin: the victory
    chapter raises the world flag, the quest completes on it, and the reward
    (gold, a public rep announcement) lands where the player now stands."""
    w = new_world()
    _with_quest(w)
    char = w.characters["J1"]
    char.gold, char.attack, char.hit_chance = 50, 100, 100
    dm(w, "J1", "ir tienda")
    dm(w, "J1", "comprar espada_corta")
    dm(w, "J1", "ir taberna")
    ask_roque_about_the_thief(w, "J1")
    dm(w, "J1", "1")                                 # chase the thief -> prologue
    dm(w, "J1", "1")                                 # in through the crypt mouth
    gold_before = char.gold
    replies = handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"), 0.0)

    assert "cripta_limpiada" in w.flags                # the chapter marked the world
    progress = char.quests["el_favor_de_roque"]
    assert progress.done
    loot = w.bestiary["goblin"].loot_gold
    assert char.gold == gold_before + 10 + loot        # reward + the goblin's loot
    assert "rep.heroe_del_pueblo" in char.flags        # reputation is just a flag
    assert any(r.kind == "channel" and r.target == "plaza" and "ronda" in r.text.lower()
               for r in replies)                       # the room hears the announcement
    # Finished quests live in their own view (Marco, playtest 2026-09-24):
    assert "roque" not in texts(dm(w, "J1", "misiones")).lower()
    assert "cumplida" in texts(dm(w, "J1", "misiones cumplidas")).lower()


def test_progress_survives_a_restart():
    w = new_world()
    _with_quest(w)
    w.characters["J1"].gold = 50
    dm(w, "J1", "ir tienda")
    dm(w, "J1", "comprar espada_corta")               # objective 1 done
    w.flags.add("mundo_de_prueba")

    w2 = restore(json.loads(json.dumps(snapshot(w))), content_of(w))
    assert w2.characters["J1"].quests["el_favor_de_roque"].objective == 1
    assert "mundo_de_prueba" in w2.flags
    w2.flags.add("cripta_limpiada")                    # ...the adventure ends after the restart
    replies = quests.advance(w2)
    assert w2.characters["J1"].quests["el_favor_de_roque"].done
    assert "cumplida" in texts(replies).lower()


# --- the second way in: automatic start ---------------------------------

def test_a_quest_with_start_when_starts_by_itself():
    w = new_world()
    w.quests["chismosa"] = Quest(
        id="chismosa", name="La chismosa", description="Alguien vio algo.",
        start_when=["flag.vio_el_robo"],
        objectives=[QuestObjective(id="x", description="Averigua más.",
                                   done_when=["world.nunca"])])
    with_char(w, "J1", location="taberna")
    replies = ask_roque_about_the_thief(w, "J1")
    assert "chismosa" in w.characters["J1"].quests
    assert "La chismosa" in texts(replies)


# --- conditions: the one evaluator, everywhere --------------------------

def test_quest_and_world_conditions_resolve():
    w = new_world()
    char = with_char(w, "J1")
    assert not w.condition_met(char, "quest.el_favor_de_roque")
    char.quests["el_favor_de_roque"] = QuestProgress(objective=2, done=True)
    assert w.condition_met(char, "quest.el_favor_de_roque")
    assert not w.condition_met(char, "world.cripta_limpiada")
    w.flags.add("cripta_limpiada")
    assert w.condition_met(char, "world.cripta_limpiada")
    assert not w.condition_met(char, "faction.bandidos")   # aspirational: false, not an error


def test_regranting_a_quest_is_silent_and_harmless():
    w = new_world()
    _with_quest(w)
    w.characters["J1"].quests["el_favor_de_roque"].objective = 1
    replies = quests.grant(w, "J1", w.characters["J1"], "el_favor_de_roque")
    assert replies == []                               # no reset, no duplicate announcement
    assert w.characters["J1"].quests["el_favor_de_roque"].objective == 1


# --- review regressions -------------------------------------------------

def test_a_bare_string_condition_list_is_rejected_at_load(tmp_path):
    """`done_when = "has.x"` (forgot the brackets) must fail loudly, not
    explode into per-character conditions that are silently false forever."""
    import pytest

    from engine.errors import ContentError
    from engine.loader import load_quest

    src = (tmp_path / "q.toml")
    src.write_text('[quest]\nid = "x"\n[[objectives]]\ndescription = "y"\n'
                   'done_when = "has.espada_corta"\n', encoding="utf-8")
    with pytest.raises(ContentError, match="list"):
        load_quest(src)


def test_restore_refuses_a_stringly_done_flag():
    import pytest

    from engine.errors import SaveError

    w = new_world()
    _with_quest(w)
    data = snapshot(w)
    data["characters"]["J1"]["quests"]["el_favor_de_roque"]["done"] = "false"
    with pytest.raises(SaveError, match="true/false"):
        restore(data, content_of(w))


def test_progress_is_saved_by_objective_id_and_drift_fails_loudly():
    """Inserting an objective between sessions must not silently shift every
    mid-quest character onto a different goal."""
    import pytest

    from engine.errors import SaveError

    w = new_world()
    _with_quest(w)
    w.characters["J1"].gold = 50
    dm(w, "J1", "ir tienda")
    dm(w, "J1", "comprar espada_corta")               # now on 'limpiar_la_cripta'
    data = snapshot(w)
    assert data["characters"]["J1"]["quests"]["el_favor_de_roque"]["objective"] \
        == "limpiar_la_cripta"

    # content edited: the objective the save names still exists -> restore lands on it
    w.quests["el_favor_de_roque"].objectives.insert(0, QuestObjective(
        id="nuevo", description="algo nuevo", done_when=["world.nunca"]))
    w2 = restore(data, content_of(w))
    obj = w2.characters["J1"].quests["el_favor_de_roque"].objective
    assert w.quests["el_favor_de_roque"].objectives[obj].id == "limpiar_la_cripta"

    # ...but an objective that vanished from content fails loudly
    data["characters"]["J1"]["quests"]["el_favor_de_roque"]["objective"] = "borrado"
    with pytest.raises(SaveError, match="borrado"):
        restore(data, content_of(w))


def test_restore_refuses_a_stringly_world_flag_list():
    import pytest

    from engine.errors import SaveError

    w = new_world()
    with_char(w, "J1")
    data = snapshot(w)
    data["world_flags"] = "abc"
    with pytest.raises(SaveError, match="list"):
        restore(data, content_of(w))


def test_duplicate_objective_ids_are_rejected_at_load(tmp_path):
    """Objective ids are the persistence key: a duplicate — even an explicit id
    colliding with a later auto-generated one — would silently rewind restored
    progress onto the first match."""
    import pytest

    from engine.errors import ContentError
    from engine.loader import load_quest

    src = tmp_path / "q.toml"
    src.write_text('[quest]\nid = "x"\n'
                   '[[objectives]]\nid = "objective_2"\ndescription = "a"\n'
                   'done_when = ["world.a"]\n'
                   '[[objectives]]\ndescription = "b"\ndone_when = ["world.b"]\n',
                   encoding="utf-8")           # the 2nd auto-generates 'objective_2'
    with pytest.raises(ContentError, match="objective_2"):
        load_quest(src)


def test_a_cost_nobody_can_refuse_becomes_a_debt():
    """Marco, 2026-09-27: where a gold loss can't be refused, gold stops at 0
    and the character is marked `debtor`; paying it back is the campaign's."""
    from engine.state import settle_debt
    w = new_world()
    char = with_char(w, "J1", location="plaza", gold=3)
    char.gold -= 10
    assert settle_debt(char) == 7
    assert char.gold == 0 and "debtor" in char.flags
    assert settle_debt(char) == 0                        # solvent: nothing more


def test_walking_out_owing_gold_tells_the_player():
    from engine import abandon
    from engine.model import InteractionOption
    from helpers import enter_adventure
    w = new_world()
    char = with_char(w, "J1", location="plaza", gold=2)
    enter_adventure(w, "J1")
    w.running["cripta_del_goblin"].adventure.on_abandon = InteractionOption(
        text="", effects={"gold": "-5"})
    out = abandon.abandon(w, "J1", char, "")
    assert char.gold == 0 and "debtor" in char.flags
    assert any("debiendo 3" in r.text for r in out)


# --- rewards and news --------------------------------------------------------

def test_a_quest_reward_can_be_an_item():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    quest = next(iter(w.quests.values()))
    quest.complete.give_items = ["pocion"]
    out = quests._complete(w, "J1", char, quest)
    assert "pocion" in char.inventory
    assert "Poción" in out[0].text


def test_a_quest_granted_already_half_done_names_the_real_next_goal():
    """Playtest 2026-09-24: accepting the tutorial said «Ahora: Escucha las
    lecciones» and at once «Ahora: Ve a la tienda» — the first goal was met
    by the very answer."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar Mira")
    text = texts(dm(w, "J1", "1"))
    assert "Escucha las lecciones" not in text
    assert text.count("Ve a la tienda") == 1
    assert w.characters["J1"].quests["primeros_pasos"].objective == 1


def test_quest_news_carries_the_quest_in_braces():
    """Playtest 2026-09-25: quest progress fused into other messages was easy
    to miss — { } now mark quests, as [ ] mark system codes."""
    w = new_world()
    with_char(w, "J1", location="plaza", gold=20)
    dm(w, "J1", "hablar mira")
    started = texts(dm(w, "J1", "1"))
    assert "{Primeros pasos} Nueva misión." in started
    dm(w, "J1", "9")
    dm(w, "J1", "ir tienda")
    assert "{Primeros pasos} Ahora:" in texts(dm(w, "J1", "comprar pocion"))
    assert texts(dm(w, "J1", "misiones")).startswith("{Primeros pasos}")
