"""Persistence: snapshot/restore fidelity, strict validation, and the disk
backend. The milestone bar: kill the process mid-game, relaunch, and the
world, characters and running adventures are exactly as they were.
"""

import json

import pytest

from mmmrpg.engine import combat
from mmmrpg.engine.dispatch import handle_message
from mmmrpg.engine.errors import SaveError
from mmmrpg.engine.model import Chapter, Location
from mmmrpg.engine.saves import JsonSaveFile, SAVE_FORMAT, restore, snapshot
from helpers import ch, content_of, dm, enter_adventure, new_world, with_char
from mmmrpg.engine.message import Message


def _mid_game_world():
    """A world exercising every persisted structure at once: a character inside
    the adventure mid-combat, one out in the world with a purchase (live shop
    stock), a creation flow and an NPC dialogue both in progress, a spent
    dialogue-roll counter, and instance flags."""
    w = new_world(with_origins=True, world_seed=7)
    w.campaign.turn_limit = 30

    with_char(w, "J1", name="Ann", location="plaza", hit_chance=0, attack=1)
    enter_adventure(w, "J1")
    ch(w, "J1", "cripta", "!atacar goblin", 0.0)
    w.running["cripta_del_goblin"].flags.add("marca_de_prueba")

    bob = with_char(w, "J2", name="Bob", location="tienda")
    bob.gold = 50
    dm(w, "J2", "comprar espada_corta")

    dm(w, "J3", "crear Zed")
    dm(w, "J3", "1")     # an origin chosen, mid-walk

    with_char(w, "J4", name="Eva", location="taberna")
    dm(w, "J4", "hablar tabernero")
    dm(w, "J4", "1")     # buy a round: rolls, ends
    dm(w, "J4", "hablar tabernero")   # talk again, mid-flow
    w.characters["J2"].faction = "milicia"                      # an affiliated character
    w.raid_counter = 3                                          # a spent raid stream

    with_char(w, "J5", name="Nix", location="taberna")          # a crow with the nest's key
    dm(w, "J5", "hablar encapuchado")
    dm(w, "J5", "1")     # hear the offer
    dm(w, "J5", "1")     # take the mark -> key minted

    from mmmrpg.engine import settlements
    from mmmrpg.engine.state import QuestProgress
    w.characters["J2"].quests["la_fundacion_del_faro"] = QuestProgress(objective=1, done=True)
    settlements.found(w, "J2", w.characters["J2"], "el_faro")   # a town on the map
    return w


def _restore(w, data):
    """Restore against the same content the world was built from."""
    return restore(data, content_of(w))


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
    assert w2.shop_stock["tienda_de_borin"]["espada_corta"] == 0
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
        dm(w2, "J3", "1")
    assert w2.characters["J3"].name == "Zed"
    assert w2.characters["J3"].location == w2.spawn_room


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
    dm(w, "J1", "hablar tabernero")
    data = snapshot(w)
    w2 = restore(data, content_of(w, npcs={}))   # npc gone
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
    del data["shop_stock"]["tienda_de_borin"]["pocion"]   # as if the potion were new content
    assert _restore(w, data).shop_stock["tienda_de_borin"]["pocion"] == 3


def test_non_integer_stat_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["characters"]["J2"]["hp"] = "mucho"
    with pytest.raises(SaveError, match="integer"):
        _restore(w, data)


# --- the disk backend ---------------------------------------------------

def test_json_store_roundtrips_through_disk(tmp_path):
    w = _mid_game_world()
    store = JsonSaveFile(tmp_path / "saves" / "game.json")
    store.save(snapshot(w))
    assert snapshot(_restore(w, store.load())) == snapshot(w)
    assert not store.path.with_name(store.path.name + ".tmp").exists()   # replaced, not left over


def test_json_store_missing_file_is_a_fresh_game(tmp_path):
    assert JsonSaveFile(tmp_path / "none.json").load() is None


def test_json_store_corrupt_file_fails_loudly(tmp_path):
    path = tmp_path / "game.json"
    path.write_text("{truncated", encoding="utf-8")
    with pytest.raises(SaveError, match="JSON"):
        JsonSaveFile(path).load()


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


# --- format 2 -> 3 migration (stealth) ---------------------------------

def _as_format_5(data):
    """Strip a fresh snapshot back to what a format-5 save looked like: one
    shop, its stock a flat {item: n}; creatures without loot items."""
    data = json.loads(json.dumps(data))
    data["save_format"] = 5
    data["shop_stock"] = {item: n for stock in data["shop_stock"].values()
                          for item, n in stock.items()}
    for inst in data["running"].values():
        for m in inst["monsters"].values():
            m.pop("loot_items")
    return data


def _as_format_2(data):
    """Strip a fresh snapshot back to what a format-2 save looked like."""
    data = _as_format_5(data)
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
    data = _as_format_5(snapshot(w))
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


# --- format 5 -> 6 migration (general items, 2026-09-30) ---------------------

def test_a_format_5_single_shop_stock_lands_in_the_shop_that_sells_it():
    w = _mid_game_world()
    data = _as_format_5(snapshot(w))
    assert data["shop_stock"] == {"espada_corta": 0, "pocion": 3}
    w2 = _restore(w, data)
    assert w2.shop_stock == {"tienda_de_borin": {"espada_corta": 0, "pocion": 3}}
    assert snapshot(w2)["save_format"] == SAVE_FORMAT


def test_an_old_stock_two_shops_could_own_is_refused_not_guessed():
    from mmmrpg.engine.model import Shop, ShopOffer
    w = _mid_game_world()
    data = _as_format_5(snapshot(w))
    w.campaign.shops["barra"] = Shop(id="barra", location="taberna",
                                     sells=[ShopOffer(item="pocion", price=7, stock=2)])
    with pytest.raises(SaveError, match="'pocion'.*2 shops"):
        _restore(w, data)


def test_an_old_stock_no_shop_counts_is_refused():
    w = _mid_game_world()
    data = _as_format_5(snapshot(w))
    w.campaign.shops["tienda_de_borin"].sells[1].stock = None     # potions now unlimited
    with pytest.raises(SaveError, match="0 shops") as refused:
        _restore(w, data)
    # Nothing to move it to: the advice is to delete the count, not to
    # invent a shop key.
    assert "delete" in str(refused.value) and "<shop id>" not in str(refused.value)


def test_stock_of_an_unknown_shop_or_item_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["shop_stock"]["puesto_fantasma"] = {"pocion": 1}
    with pytest.raises(SaveError, match="shop 'puesto_fantasma'"):
        _restore(w, data)
    data = snapshot(w)
    data["shop_stock"]["tienda_de_borin"]["dragon"] = 1
    with pytest.raises(SaveError, match="'dragon'"):
        _restore(w, data)
    data = snapshot(w)
    data["shop_stock"]["tienda_de_borin"] = 3
    with pytest.raises(SaveError, match="must be a table"):
        _restore(w, data)


def test_a_negative_stock_is_refused():
    w = _mid_game_world()
    data = snapshot(w)
    data["shop_stock"]["tienda_de_borin"]["pocion"] = -4
    with pytest.raises(SaveError, match="negative"):
        _restore(w, data)


def test_the_format_5_placeholder_is_refused_in_a_format_6_save():
    """Only the 5->6 migration may file stock under the placeholder."""
    from mmmrpg.engine.saves import LEGACY_STOCK
    w = _mid_game_world()
    data = snapshot(w)
    data["shop_stock"][LEGACY_STOCK] = {"pocion": 9}
    with pytest.raises(SaveError, match="format-5"):
        _restore(w, data)


def test_stock_of_what_a_shop_no_longer_sells_limited_is_dropped_with_a_note():
    w = _mid_game_world()
    data = snapshot(w)
    w.campaign.shops["tienda_de_borin"].sells[0].stock = None   # the sword, now unlimited
    w2 = _restore(w, data)
    assert "espada_corta" not in w2.shop_stock["tienda_de_borin"]
    assert any("espada_corta" in note for note in w2.restore_notes)


def test_a_creatures_loot_items_survive_a_save_and_are_checked():
    w = _mid_game_world()
    w.running["cripta_del_goblin"].monsters["goblin"].loot_items = ["pocion"]
    assert _roundtrip(w).running["cripta_del_goblin"].monsters["goblin"].loot_items == ["pocion"]
    data = snapshot(w)
    data["running"]["cripta_del_goblin"]["monsters"]["goblin"]["loot_items"] = ["dragon"]
    with pytest.raises(SaveError, match="loot_items"):
        _restore(w, data)


def _demo_content():
    from helpers import fresh_content
    return fresh_content()


def test_the_playtest_save_of_2026_09_25_restores_on_the_new_formats():
    """A real save from the radio playtest (format 4: one shop, the sword
    worn), kept as a fixture: it migrates through every step and plays on."""
    from pathlib import Path
    path = Path(__file__).parent / "fixtures" / "save_format4_playtest.json"
    w = restore(json.loads(path.read_text(encoding="utf-8")), _demo_content())
    torik = w.characters["!9f4c290c"]
    assert torik.equipped == {"arma": "espada_corta"}
    assert w.stat_of(torik, "attack") == 5 + 4
    assert w.shop_stock == {"tienda_de_borin": {"espada_corta": 0, "pocion": 2}}
    assert "defeated.bandido" in torik.flags                     # 4 -> 5 still applied
    assert snapshot(w)["save_format"] == SAVE_FORMAT


def test_every_local_save_restores():
    """The saves on this machine (saves/, never committed) — skipped where
    there are none."""
    from pathlib import Path
    found = sorted((Path(__file__).parent.parent / "saves").glob("*.json"))
    if not found:
        pytest.skip("no local saves")
    for path in found:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("campaign") != "la_cripta_del_goblin":
            continue
        w = restore(data, _demo_content())
        assert snapshot(w)["save_format"] == SAVE_FORMAT, path
