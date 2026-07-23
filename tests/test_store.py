"""Persistence: snapshot/restore fidelity, strict validation, and the disk
backend. The milestone bar: kill the process mid-game, relaunch, and the
world, characters and running adventures are exactly as they were.
"""

import json

import pytest

from engine import combat
from engine.dispatch import handle_message
from engine.errors import SaveError
from engine.model import Chapter, Location
from engine.store import SAVE_FORMAT, JsonStore, restore, snapshot
from helpers import enter_adventure, new_world, with_char
from transport.base import Message


def _mid_game_world():
    """A world exercising every persisted structure at once: two characters
    (one inside the adventure, mid-combat; one out in the world), a purchase
    (live shop stock), a creation flow in progress, and instance flags."""
    w = new_world(with_origins=True, world_seed=7)
    w.campaign.turn_limit = 30

    with_char(w, "J1", name="Ann", location="plaza", hit_chance=0, attack=1)
    enter_adventure(w, "J1")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"), 0.0)

    bob = with_char(w, "J2", name="Bob", location="tienda")
    bob.gold = 50
    handle_message(w, Message("J2", "dm", None, "DM", "comprar espada_corta"))

    handle_message(w, Message("J3", "dm", None, "DM", "crear Zed"))
    handle_message(w, Message("J3", "dm", None, "DM", "1"))     # an origin chosen, mid-walk
    return w


def _restore(w, data):
    """Restore against the same content the world was built from."""
    return restore(data, w.campaign, w.origins, w.adventures, w.bestiary)


def _roundtrip(w):
    """Snapshot -> the JSON a save file holds -> restore."""
    return _restore(w, json.loads(json.dumps(snapshot(w))))


# --- fidelity -----------------------------------------------------------

def test_roundtrip_reproduces_the_snapshot_exactly():
    w = _mid_game_world()
    data = snapshot(w)
    assert snapshot(_roundtrip(w)) == data      # nothing lost, nothing invented


def test_roundtrip_keeps_the_mid_game_facts():
    w2 = _roundtrip(_mid_game_world())
    assert w2.characters["J1"].location == "cripta"
    assert w2.characters["J1"].adventure == "cripta_del_goblin"
    assert "espada_corta" in w2.characters["J2"].inventory
    assert w2.shop_stock["espada_corta"] == 0
    assert w2.pending["J3"].stage == "step"     # the guided flow resumes where it stood
    assert "cripta" in w2.combats
    assert w2.running["cripta_del_goblin"].roster["J1"] == "plaza"   # the way home survives


def test_restored_world_plays_on_identically():
    """Determinism across a restart: the same actions after a restore produce
    the same rolls and replies as they would have in the original process."""
    w1 = _mid_game_world()
    w2 = _roundtrip(w1)
    combat.rearm(w2, now=0.0)                   # what the host does after loading
    atk = Message("J1", "channel", "cripta", None, "!atacar goblin")
    for now in (1.0, 2.0, 3.0):
        r1 = handle_message(w1, atk, now)
        r2 = handle_message(w2, atk, now)
        assert [(r.kind, r.target, r.text) for r in r1] == \
               [(r.kind, r.target, r.text) for r in r2]


def test_creation_resumes_after_restore():
    w = _mid_game_world()
    w2 = _roundtrip(w)
    while "J3" in w2.pending:                   # finish the walk: choices, then description
        handle_message(w2, Message("J3", "dm", None, "DM", "1"))
    assert w2.characters["J3"].name == "Zed"
    assert w2.characters["J3"].location == w2.spawn


# --- rearming turns after a restart ------------------------------------

def test_rearm_gives_a_fresh_deadline_and_reannounces():
    w2 = _roundtrip(_mid_game_world())
    fight = w2.combats["cripta"]
    replies = combat.rearm(w2, now=100.0)
    assert fight.deadline == 100.0 + w2.campaign.turn_limit    # full limit, not the leftover
    assert fight.reminders == 0
    assert any(r.kind == "channel" and r.target == "cripta" and "Turno de" in r.text
               for r in replies)


def test_rearm_without_combats_is_silent():
    w = new_world()
    assert combat.rearm(w, now=0.0) == []


def test_dead_member_stranded_in_an_earlier_chapters_room_restores():
    """Chapter transitions only relocate the living, so a dead member keeps an
    old chapter's room. The engine produces this state; restore must take it
    back (review finding: over-strict validation refused the host's own save)."""
    w = _mid_game_world()
    adv = w.adventures["cripta_del_goblin"]
    adv.locations["antesala"] = Location(id="antesala", name="Antesala")
    adv.chapters["antesala"] = Chapter(id="antesala", title="Antesala",
                                       locations=["antesala"])
    inst = w.running["cripta_del_goblin"]
    w.characters["J1"].hp = 0             # fell in the crypt...
    inst.current_chapter = "antesala"     # ...and the story moved on without them
    inst.monsters = {}
    del w.combats["cripta"]
    w2 = _roundtrip(w)
    assert w2.characters["J1"].location == "cripta"    # stale, harmless, preserved


# --- strict validation: fail loudly, naming the reference --------------

def test_wrong_campaign_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["campaign"] = "otra_campana"
    with pytest.raises(SaveError, match="otra_campana"):
        _restore(w, data)


def test_unknown_save_format_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["save_format"] = SAVE_FORMAT + 1
    with pytest.raises(SaveError, match="format"):
        _restore(w, data)


def test_dangling_inventory_item_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["characters"]["J2"]["inventory"] = ["espada_fantasma"]
    with pytest.raises(SaveError, match="espada_fantasma"):
        _restore(w, data)


def test_dangling_location_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["characters"]["J2"]["location"] = "sala_borrada"
    with pytest.raises(SaveError, match="sala_borrada"):
        _restore(w, data)


def test_unknown_running_adventure_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["running"]["aventura_borrada"] = data["running"].pop("cripta_del_goblin")
    with pytest.raises(SaveError, match="aventura_borrada"):
        _restore(w, data)


def test_combat_without_its_adventure_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["combats"]["cripta"]["adventure"] = "aventura_borrada"
    with pytest.raises(SaveError, match="aventura_borrada"):
        _restore(w, data)


def test_pending_step_without_an_origin_is_refused():
    """A pending past choose_origin with no origin would KeyError on the
    player's very next DM — and crash the node again on every relaunch."""
    w = _mid_game_world()
    data = snapshot(w)
    data["pending"]["J3"]["origin"] = None
    with pytest.raises(SaveError, match="no origin"):
        _restore(w, data)


def test_pending_malformed_effect_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["pending"]["J3"]["effects"] = [{"max_hp": 5}]     # int, not "+5"
    with pytest.raises(SaveError, match="must be a string"):
        _restore(w, data)
    data["pending"]["J3"]["effects"] = [{"panza": "+2"}]   # unknown stat
    with pytest.raises(SaveError, match="panza"):
        _restore(w, data)


def test_combat_filed_under_another_room_is_refused():
    """Everything looks a fight up by its dict key; a mismatch would leave an
    unreachable combat being ticked forever."""
    w = _mid_game_world()
    data = snapshot(w)
    data["combats"]["otro_sitio"] = data["combats"].pop("cripta")
    with pytest.raises(SaveError, match="otro_sitio"):
        _restore(w, data)


def test_item_added_to_content_after_the_save_starts_at_its_default():
    """Absence from the saved stock means "did not exist then", never "sold
    out": a shop item added while the save aged must be buyable on restore."""
    w = _mid_game_world()
    data = snapshot(w)
    del data["shop_stock"]["pocion"]            # as if the potion were new content
    assert _restore(w, data).shop_stock["pocion"] == 3


def test_non_integer_stat_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["characters"]["J2"]["hp"] = "mucho"
    with pytest.raises(SaveError, match="integer"):
        _restore(w, data)


# --- the disk backend ---------------------------------------------------

def test_json_store_roundtrips_through_disk(tmp_path):
    w = _mid_game_world()
    store = JsonStore(tmp_path / "saves" / "game.json")
    store.save(snapshot(w))
    assert snapshot(_restore(w, store.load())) == snapshot(w)
    assert not store.path.with_name(store.path.name + ".tmp").exists()   # replaced, not left over


def test_json_store_missing_file_is_a_fresh_game(tmp_path):
    assert JsonStore(tmp_path / "none.json").load() is None


def test_json_store_corrupt_file_fails_loudly(tmp_path):
    path = tmp_path / "game.json"
    path.write_text("{truncated", encoding="utf-8")
    with pytest.raises(SaveError, match="JSON"):
        JsonStore(path).load()
