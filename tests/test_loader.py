"""Loading content from TOML (mmmrpg/engine/loader/): campaign, bestiary, adventures
and origins parse into the model, and malformed files are refused readably."""

from pathlib import Path

import pytest

from mmmrpg.engine.errors import ContentError
from mmmrpg.engine.loader import (
    load_adventure, load_adventures, load_bestiary, load_campaign, load_origin,
    load_origins,
)

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content" / "demo"
FIX = Path(__file__).resolve().parent / "fixtures"


# --- successful load ---------------------------------------------------

def test_load_campaign_ok():
    c = load_campaign(CONTENT / "campaign.toml")
    assert c.world.locations == ["plaza", "tienda", "taberna"]   # a flat map, no graph
    assert c.key_phrase                                          # feeds the public channels' PSK
    assert c.character_start.max_hp == 20
    assert c.character_start.default_description  # fallback exists
    assert c.shop_at("tienda").id == "tienda_de_borin"
    assert c.items["espada_corta"].slot == "arma"                 # the registry rides along
    assert c.equipment_slots == ["arma"]


def test_load_bestiary_holds_definitions_without_placement():
    bestiary = load_bestiary(CONTENT / "bestiary")
    assert "goblin" in bestiary and bestiary["goblin"].hp == 10
    assert not hasattr(bestiary["goblin"], "locations")   # where it stands is an Encounter's job


def test_load_adventure_bundles_its_own_graph_and_placement():
    bestiary = load_bestiary(CONTENT / "bestiary")
    adventures = load_adventures(CONTENT / "adventures", bestiary)
    a = adventures["cripta_del_goblin"]
    assert a.entry                                        # a hook to open it
    assert a.start_chapter in a.chapters
    enc = a.chapters["descenso"].encounters
    assert [(e.monster, e.location, e.on_death) for e in enc] == [
        ("goblin", "cripta", "goblin_muerto")]
    assert a.chapters["victoria"].return_to == "plaza"    # the ending stages its own epilogue


def test_load_origins_ok():
    origins = load_origins(CONTENT / "origins")
    assert {"mercenario", "clero"} <= set(origins)
    merc = origins["mercenario"].graph          # an origin IS an interaction graph
    assert merc.start in merc.steps
    # every option with a `next` points to an existing step
    for step in merc.steps.values():
        for opt in step.options:
            assert opt.next is None or opt.next in merc.steps


# --- validation failures with readable messages ------------------------

def test_broken_edge_raises():
    with pytest.raises(ContentError, match="does not exist"):
        load_adventure(FIX / "broken_edge.toml")


def test_broken_effect_raises():
    with pytest.raises(ContentError, match="malformed"):
        load_origin(FIX / "broken_effect.toml")


def test_missing_file_raises():
    with pytest.raises(ContentError, match="not found"):
        load_campaign(FIX / "no_such_file.toml")


def test_non_integer_stat_raises():
    with pytest.raises(ContentError, match="must be an integer"):
        load_campaign(FIX / "broken_stat.toml")


def test_directory_path_raises():
    with pytest.raises(ContentError):
        load_campaign(ROOT / "content" / "demo")   # a directory, not a file


def test_duplicate_origin_id_raises():
    with pytest.raises(ContentError, match="duplicate origin id"):
        load_origins(FIX / "dup_origins")


# --- flag hygiene: the typo countermeasure ------------------------------

def test_the_demo_content_has_no_orphan_flags():
    """The shipped content must stay clean — if this fails, someone typo'd a
    flag or removed its setter."""
    from mmmrpg.engine.loader import (
        Content, content_warnings, load_factions, load_npcs, load_quests, validate_content,
    )

    campaign = load_campaign(CONTENT / "campaign.toml")
    bestiary = load_bestiary(CONTENT / "bestiary")
    adventures = load_adventures(CONTENT / "adventures", bestiary)
    npcs = load_npcs(CONTENT / "npcs")
    origins = load_origins(CONTENT / "origins")
    quests = load_quests(CONTENT / "quests")
    factions = load_factions(CONTENT / "factions")
    validate_content(Content(campaign, origins, adventures,
                             npcs=npcs, quests=quests, factions=factions))
    assert content_warnings(Content(campaign, origins, adventures,
                                    npcs=npcs, quests=quests, factions=factions)) == []


def test_orphan_flag_reads_are_warned_not_failed():
    """A typo'd flag is legal (aspirational conditions are a feature) but must
    be SEEN: unknown-condition-is-false makes it silent at runtime."""
    from mmmrpg.engine.loader import (
        Content, content_warnings, load_factions, load_npcs, load_quests,
    )
    from mmmrpg.engine.model import Quest, QuestObjective

    campaign = load_campaign(CONTENT / "campaign.toml")
    bestiary = load_bestiary(CONTENT / "bestiary")
    adventures = load_adventures(CONTENT / "adventures", bestiary)
    npcs = load_npcs(CONTENT / "npcs")
    quests = load_quests(CONTENT / "quests")
    factions = load_factions(CONTENT / "factions")

    quests["typo"] = Quest(id="typo", name="Typo", objectives=[QuestObjective(
        id="x", description="y", done_when=["world.cripta_limpia"])])   # ...da
    warnings = content_warnings(Content(campaign, adventures=adventures,
                                        npcs=npcs, quests=quests, factions=factions))
    assert any("cripta_limpia" in w and "world flag" in w for w in warnings)

    # unknown verbs stay silent: that's the aspirational mechanism, not a typo
    # (settlement.* graduated to a real verb; the weather has not)
    quests["typo"].objectives[0].done_when = ["clima.lluvia"]
    assert content_warnings(Content(campaign, adventures=adventures,
                                    npcs=npcs, quests=quests, factions=factions)) == []


def test_unraisable_edge_and_unobtainable_item_are_warned():
    from mmmrpg.engine.loader import (
        Content, content_warnings, load_factions, load_npcs, load_quests,
    )
    from mmmrpg.engine.model import Edge

    campaign = load_campaign(CONTENT / "campaign.toml")
    bestiary = load_bestiary(CONTENT / "bestiary")
    adventures = load_adventures(CONTENT / "adventures", bestiary)
    npcs = load_npcs(CONTENT / "npcs")
    quests = load_quests(CONTENT / "quests")
    factions = load_factions(CONTENT / "factions")

    crypt = adventures["cripta_del_goblin"]
    crypt.chapters["descenso"].paths.append(Edge(to="victoria",
                                                 conditions=["flag.dragon_muerto"]))
    warnings = content_warnings(Content(campaign, adventures=adventures,
                                        npcs=npcs, quests=quests, factions=factions))
    assert any("dragon_muerto" in w and "encounter" in w for w in warnings)

    opt = npcs["tabernero"].dialogue.steps["saludo"].options[1]
    opt.conditions = ["has.espada_legendaria"]      # no such item anywhere
    warnings = content_warnings(Content(campaign, adventures=adventures,
                                        npcs=npcs, quests=quests, factions=factions))
    assert any("espada_legendaria" in w and "item" in w for w in warnings)
