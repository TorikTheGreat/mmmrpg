from pathlib import Path

import pytest

from engine.errors import ContentError
from engine.loader import (
    load_adventure, load_adventures, load_bestiary, load_campaign, load_origin,
    load_origins,
)

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
FIX = Path(__file__).resolve().parent / "fixtures"


# --- successful load ---------------------------------------------------

def test_load_campaign_ok():
    c = load_campaign(CONTENT / "campaign.toml")
    assert c.world.locations == ["plaza", "tienda", "taberna"]   # a flat map, no graph
    assert c.key_phrase                                          # feeds the public channels' PSK
    assert c.character_start.max_hp == 20
    assert c.character_start.default_description  # fallback exists
    assert c.shop is not None and c.shop.location == "tienda"


def test_load_bestiary_holds_definitions_without_placement():
    bestiary = load_bestiary(CONTENT / "bestiary")
    assert "goblin" in bestiary and bestiary["goblin"].hp == 10
    assert not hasattr(bestiary["goblin"], "locations")   # where it stands is an Encounter's job


def test_load_adventure_bundles_its_own_graph_and_placement():
    bestiary = load_bestiary(CONTENT / "bestiary")
    adventures = load_adventures(CONTENT / "adventures", bestiary)
    a = adventures["cripta_del_goblin"]
    assert a.key_phrase and a.entry                       # its own key, and a hook to open it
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
        load_campaign(ROOT / "content")   # a directory, not a file


def test_duplicate_origin_id_raises():
    with pytest.raises(ContentError, match="duplicate origin id"):
        load_origins(FIX / "dup_origins")
