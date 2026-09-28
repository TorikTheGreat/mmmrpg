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
from engine.message import Message


def _mid_game_world():
    """A world exercising every persisted structure at once: a character inside
    the adventure mid-combat, one out in the world with a purchase (live shop
    stock), a creation flow and an NPC dialogue both in progress, a spent
    dialogue-roll counter, and instance flags."""
    w = new_world(with_origins=True, world_seed=7)
    w.campaign.turn_limit = 30

    with_char(w, "J1", name="Ann", location="plaza", hit_chance=0, attack=1)
    enter_adventure(w, "J1")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"), 0.0)
    w.running["cripta_del_goblin"].flags.add("marca_de_prueba")

    bob = with_char(w, "J2", name="Bob", location="tienda")
    bob.gold = 50
    handle_message(w, Message("J2", "dm", None, "DM", "comprar espada_corta"))

    handle_message(w, Message("J3", "dm", None, "DM", "crear Zed"))
    handle_message(w, Message("J3", "dm", None, "DM", "1"))     # an origin chosen, mid-walk

    with_char(w, "J4", name="Eva", location="taberna")
    handle_message(w, Message("J4", "dm", None, "DM", "hablar tabernero"))
    handle_message(w, Message("J4", "dm", None, "DM", "1"))     # buy a round: rolls, ends
    handle_message(w, Message("J4", "dm", None, "DM", "hablar tabernero"))   # talk again, mid-flow
    w.characters["J2"].faction = "milicia"                      # an affiliated character
    w.raid_counter = 3                                          # a spent raid stream

    with_char(w, "J5", name="Nix", location="taberna")          # a crow with the nest's key
    handle_message(w, Message("J5", "dm", None, "DM", "hablar encapuchado"))
    handle_message(w, Message("J5", "dm", None, "DM", "1"))     # hear the offer
    handle_message(w, Message("J5", "dm", None, "DM", "1"))     # take the mark -> key minted

    from engine import settlements
    from engine.state import QuestProgress
    w.characters["J2"].quests["la_fundacion_del_faro"] = QuestProgress(objective=1, done=True)
    settlements.found(w, "J2", w.characters["J2"], "el_faro")   # a town on the map
    return w


def _restore(w, data):
    """Restore against the same content the world was built from."""
    return restore(data, w.campaign, w.origins, w.adventures, w.bestiary, w.npcs,
                   w.quests, w.factions)


def _roundtrip(w):
    """Snapshot -> the JSON a save file holds -> restore."""
    return _restore(w, json.loads(json.dumps(snapshot(w))))


# --- fidelity -----------------------------------------------------------

def test_roundtrip_reproduces_the_snapshot_exactly():
    w = _mid_game_world()
    data = snapshot(w)
    assert snapshot(_roundtrip(w)) == data      # nothing lost, nothing invented


def test_roundtrip_keeps_the_mid_game_facts():
    w = _mid_game_world()
    w2 = _roundtrip(w)
    assert w2.characters["J1"].location == "cripta"
    assert w2.characters["J1"].adventure == "cripta_del_goblin"
    assert "espada_corta" in w2.characters["J2"].inventory
    assert w2.shop_stock["espada_corta"] == 0
    assert w2.pending["J3"].stage == "step"     # the guided flow resumes where it stood
    assert "cripta" in w2.combats
    entry = w2.running["cripta_del_goblin"].roster["J1"]
    assert entry.home == "plaza"        # the way home survives...
    assert entry.door == "cripta"       # ...and so does which door they came in by
    assert "marca_de_prueba" in w2.running["cripta_del_goblin"].flags
    assert w2.pending["J4"].kind == "npc" and w2.pending["J4"].step == "saludo"
    # The dialogue stream keeps its place (how many rolls happened depends on
    # content — the mark stopped paying gold on 2026-09-25 — the roundtrip
    # must not).
    assert w2.dialogue_counter == w.dialogue_counter >= 1
    assert w2.characters["J2"].faction == "milicia"
    assert w2.raid_counter == 3         # the raid stream keeps its place too
    assert w2.secrets["el_nido"].psk == w.secrets["el_nido"].psk
    assert "J5" in w2.secrets["el_nido"].holders
    assert w2.founded == ["el_faro"]    # founding order IS the slot assignment
    assert "J2" in w2.secrets["el_faro"].holders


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


def test_pending_creation_shown_out_of_range_is_refused():
    """The next answer indexes options via `shown`; unchecked, a corrupt save
    turns the player's "1" into an IndexError that kills the node — repeatably."""
    w = _mid_game_world()
    data = snapshot(w)
    data["pending"]["J3"]["shown"] = [99]
    with pytest.raises(SaveError, match="99"):
        _restore(w, data)


def test_pending_creation_with_nothing_shown_is_refused():
    """Empty `shown` at a step is an unanswerable prompt — and creation has no
    command escape hatch, so the player would be stuck forever."""
    w = _mid_game_world()
    data = snapshot(w)
    data["pending"]["J3"]["shown"] = []
    with pytest.raises(SaveError, match="shown"):
        _restore(w, data)


def test_pending_creation_item_removed_from_content_is_refused():
    """A ghost item in a pending would finalize into an inventory the NEXT
    restore refuses — delayed save poisoning."""
    w = _mid_game_world()
    data = snapshot(w)
    data["pending"]["J3"]["items"] = ["objeto_borrado"]
    with pytest.raises(SaveError, match="objeto_borrado"):
        _restore(w, data)


def test_a_conversation_with_a_removed_npc_is_closed_not_fatal():
    """Marco, 2026-09-25: a half-way talk that no longer fits the content is
    let go with a note — it must not keep the whole game from booting."""
    w = new_world()
    with_char(w, "J1", location="taberna")
    handle_message(w, Message("J1", "dm", None, "DM", "hablar tabernero"))
    data = snapshot(w)
    w2 = restore(data, w.campaign, w.origins, w.adventures, w.bestiary, {})   # npc gone
    assert "J1" not in w2.pending and "J1" in w2.characters
    assert any("tabernero" in note for note in w2.restore_notes)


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


# --- /code-review regressions ------------------------------------------

def test_wrong_container_type_fails_as_save_error_not_traceback():
    """Shape corruption must surface as SaveError (the host's 'fix or remove'
    path), never a raw TypeError/AttributeError traceback."""
    w = _mid_game_world()
    data = snapshot(w)
    data["pending"]["J3"]["shown"] = 12                 # int where a list belongs
    with pytest.raises(SaveError, match="malformed"):
        _restore(w, data)

    data = snapshot(w)
    data["running"]["cripta_del_goblin"]["roster"] = [] # list where an object belongs
    with pytest.raises(SaveError):
        _restore(w, data)


def test_a_conversation_with_nothing_shown_is_closed_at_restore():
    """An unanswerable prompt is never left for the player to discover: it
    is closed at restore (with a note), not kept."""
    w = _mid_game_world()
    data = snapshot(w)
    data["pending"]["J4"]["shown"] = []
    w2 = _restore(w, data)
    assert "J4" not in w2.pending
    assert any("shown" in note for note in w2.restore_notes)


# --- format 2 -> 3 migration (hito 15) ---------------------------------

def _as_format_2(data):
    """Strip a fresh snapshot back to what a format-2 save looked like."""
    data = json.loads(json.dumps(data))
    data["save_format"] = 2
    data.pop("stealth_counter")
    for c in data["characters"].values():
        for k in ("stealth", "perception", "initiative", "sneaking", "noticed_by"):
            c.pop(k)
    for inst in data["running"].values():
        for m in inst["monsters"].values():
            m.pop("perception")
            m.pop("initiative")
            m.pop("on_noticing")
    return data


def test_a_format_2_save_is_migrated_not_rejected():
    """The alpha world must survive the stealth upgrade: pre-stealth
    characters come back untrained (0s), not unloadable."""
    w = _mid_game_world()
    w2 = _restore(w, _as_format_2(snapshot(w)))
    char = next(iter(w2.characters.values()))
    assert (char.stealth, char.perception, char.initiative) == (0, 0, 0)
    assert char.sneaking is False and char.noticed_by == set()
    assert w2.stealth_counter == 0
    assert snapshot(w2)["save_format"] == SAVE_FORMAT   # saved back current
    monsters = next(iter(w2.running.values())).monsters
    assert all(m.on_noticing == "shout" for m in monsters.values())   # 3->4 default


def test_a_format_4_save_gets_the_english_flag_names():
    """2026-09-27: the flag names the engine reserves became English; an
    existing world keeps every mark under its new name."""
    w = _mid_game_world()
    data = snapshot(w)
    data["save_format"] = 4
    node, raw = next(iter(data["characters"].items()))
    raw["flags"] = ["vencio.goblin", "visto_por.tabernero", "abandono.x",
                    "hito.combate.primero", "rep.vecino"]
    w2 = _restore(w, data)
    assert w2.characters[node].flags == {"defeated.goblin", "seen_by.tabernero",
                                         "abandoned.x", "milestone.combate.primero",
                                         "rep.vecino"}          # content's own: untouched


def test_restore_rejects_a_sneaking_combatant():
    """Hidden <=> out of every turn order; a save that disagrees would make
    the next turn announcement name the hidden character publicly."""
    w = _mid_game_world()
    data = snapshot(w)
    combat = next(iter(data["combats"].values()))
    cid = next(c for c in combat["order"] if c in data["characters"])
    data["characters"][cid]["sneaking"] = True
    with pytest.raises(SaveError, match="sneaking"):
        _restore(w, data)
