from pathlib import Path

import pytest

from engine.errors import ContentError
from engine.loader import load_campaign, load_origin, load_origins

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
FIX = Path(__file__).resolve().parent / "fixtures"


# --- successful load ---------------------------------------------------

def test_load_campaign_ok():
    c = load_campaign(CONTENT / "poc_adventure.toml")
    assert c.start_node == "pueblo"
    assert set(c.chapters) == {"pueblo", "dungeon", "bosque", "victoria", "derrota"}
    assert c.character_start.max_hp == 20
    assert c.character_start.default_description  # fallback exists
    assert c.shop is not None and c.shop.location == "tienda"
    assert "goblin" in c.monsters
    assert c.monsters["goblin"].locations == ["cripta"]


def test_load_origins_ok():
    origins = load_origins(CONTENT / "origins")
    assert {"mercenario", "clero"} <= set(origins)
    merc = origins["mercenario"]
    assert merc.start in merc.steps
    # every option with a `next` points to an existing step
    for step in merc.steps.values():
        for opt in step.options:
            assert opt.next is None or opt.next in merc.steps


# --- validation failures with readable messages ------------------------

def test_broken_edge_raises():
    with pytest.raises(ContentError, match="does not exist"):
        load_campaign(FIX / "broken_edge.toml")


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
