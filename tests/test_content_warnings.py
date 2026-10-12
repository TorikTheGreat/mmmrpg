"""content_warnings (mmmrpg/engine/loader/hygiene.py): what the loader flags but
still loads — text the radios cannot show, lists or messages that
cannot fit a packet, negated typos, the engine's own brackets."""

from mmmrpg.engine.loader import content_warnings, load_content
from helpers import CAMPAIGN


def test_non_latin1_text_is_warned():
    """Playtest 2026-09-24: the T-Deck showed nothing where the em dash was."""
    c = load_content(CAMPAIGN)
    c.npcs["borin"].description = "Tendero — y herrero"
    assert any("borin" in w and "Latin-1" in w for w in content_warnings(c))


def test_an_option_list_that_cannot_fit_one_packet_is_warned():
    c = load_content(CAMPAIGN)
    step = c.npcs["borin"].dialogue.steps[c.npcs["borin"].dialogue.start]
    step.options[0].text = "x" * 200
    assert any("option list" in w for w in content_warnings(c))


def test_the_npc_introduction_counts_toward_the_narrative():
    """Playtest 2026-09-24: Borin's opening (intro + prompt + options) crossed
    the packet and the budget check never saw the intro."""
    c = load_content(CAMPAIGN)
    c.npcs["borin"].description = "y" * 170
    assert any("borin" in w and "narrative" in w for w in content_warnings(c))


def test_the_completion_warning_measures_the_real_message():
    import mmmrpg.engine.loader as L
    c = load_content(CAMPAIGN)
    def warned():
        w = L.content_warnings(c)
        return [x for x in w if "completion message" in x]
    assert warned() == []
    quest = c.quests["el_hierro_de_borin"]
    quest.complete.give_items = ["espada_corta"] * 12      # no effects, many items
    assert warned()


def test_a_negated_typo_is_still_warned():
    c = load_content(CAMPAIGN)
    c.npcs["borin"].dialogue.steps[c.npcs["borin"].dialogue.start].options[0] \
        .conditions = ["not.flag.acepte_el_encargoo"]
    assert any("acepte_el_encargoo" in w for w in content_warnings(c))


def test_content_using_the_engines_brackets_is_warned():
    c = load_content(CAMPAIGN)
    c.npcs["borin"].dialogue.steps["mostrador"].prompt = "«[Cerrado]»"
    w = content_warnings(c)
    assert any("engine's signals" in x and "mostrador" in x for x in w)


def test_an_adventure_flag_raised_by_an_item_use_satisfies_an_edge():
    """Review 2026-09-30: `use` blocks may raise adventure flags; an edge
    reading one must not be warned as unreachable."""
    c = load_content(CAMPAIGN)
    item = next(i for i in c.campaign.items.values() if i.use is not None)
    item.use.set_adventure_flags = ["luz_encendida"]
    adventure = next(iter(c.adventures.values()))
    next(iter(adventure.chapters.values())).paths[0].conditions.append("flag.luz_encendida")
    assert not any("luz_encendida" in w for w in c.warnings())
