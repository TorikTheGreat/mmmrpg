"""Settlements (Hito 14): the world's topology growing by play. The milestone
bar: a group founds a settlement by completing a chain defined only in
content, the room exists and routes on its own channel, members hold the key
— no admin hands touched anything, and a restart changes nothing.
"""

import json

from engine.dispatch import handle_message
from engine.store import restore, snapshot
from helpers import new_world, with_char
from engine.message import Message


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


def _pick(w, node, npc, step_id, prefix):
    step = w.npcs[npc].dialogue.steps[step_id]
    target = next(i for i, o in enumerate(step.options) if o.text.startswith(prefix))
    return _dm(w, node, str(w.pending[node].shown.index(target) + 1))


def _militia_town(w=None):
    """Two militia members and the town owing them: the chain's preconditions."""
    w = w or new_world()
    for node in ("J1", "J2"):
        with_char(w, node, name=node, location="tienda")
        w.characters[node].faction = "milicia"
        w.characters[node].gold = 50
    w.flags.add("hierro_recuperado")        # the town owes them (world memory)
    return w


def _found_el_faro(w, node="J1"):
    """Walk the founding chain through Borin, as a player would."""
    _dm(w, node, "hablar borin")
    _pick(w, node, "borin", "mostrador", "Hablar de El Faro")
    _pick(w, node, "borin", "faro", "Tomar la empresa")
    _dm(w, node, "hablar borin")
    _pick(w, node, "borin", "mostrador", "Hablar de El Faro")
    return _pick(w, node, "borin", "faro", "Aportar materiales")


# --- the milestone bar --------------------------------------------------

def test_the_chain_founds_the_settlement_whole():
    w = _militia_town()
    replies = _found_el_faro(w)

    assert "el_faro" in w.founded                      # the topology grew
    assert w.characters["J1"].gold == 20               # the chain sank the gold
    assert w.characters["J1"].quests["la_fundacion_del_faro"].done
    assert w.condition_met(w.characters["J1"], "settlement.el_faro")
    assert any(r.kind == "channel" and r.target == "plaza" and "Faro" in r.text
               for r in replies)                       # the region heard the news
    state = w.secrets["el_faro"]
    assert state.psk and state.holders == {"J1", "J2"}  # every member got the key...
    for node in ("J1", "J2"):
        assert any(r.kind == "dm" and r.target == node and state.psk in r.text
                   for r in replies)
    assert not any(r.kind == "channel" and state.psk in r.text for r in replies)
    #                                                  # ...privately, never broadcast


def test_the_new_room_is_a_real_place():
    w = _militia_town()
    _found_el_faro(w)
    replies = _dm(w, "J1", "ir el_faro")
    assert w.characters["J1"].location == "el_faro"
    assert "El Faro" in _texts(replies)                # name and description render
    assert "el_faro" in w.world_locations              # world topology, not adventure


def test_outsiders_get_no_key_and_founding_is_idempotent():
    w = _militia_town()
    with_char(w, "J9", name="Ajeno", location="plaza")   # no faction
    replies = _found_el_faro(w)
    assert not any(r.target == "J9" and r.kind == "dm" for r in replies)
    assert "J9" not in w.secrets["el_faro"].holders

    psk = w.secrets["el_faro"].psk
    w.characters["J1"].quests.pop("la_fundacion_del_faro")   # walk the chain again
    _found_el_faro(w)
    assert w.founded.count("el_faro") == 1             # founded once, forever
    assert w.secrets["el_faro"].psk == psk             # and the key did not churn


def test_a_new_member_is_keyed_on_joining():
    w = _militia_town()
    _found_el_faro(w)
    with_char(w, "J3", name="Nueva", location="tienda")
    _dm(w, "J3", "hablar borin")
    _pick(w, "J3", "borin", "mostrador", "¿Y la Milicia?")
    replies = _pick(w, "J3", "borin", "milicia", "Unirse")
    assert "J3" in w.secrets["el_faro"].holders
    assert w.secrets["el_faro"].psk in _texts(replies)  # the key came with the welcome


def test_rotation_drops_the_deserter_from_the_settlement():
    w = _militia_town()
    _found_el_faro(w)
    _dm(w, "J2", "ir taberna")                         # the hooded one drinks there
    _dm(w, "J2", "hablar encapuchado")                 # J2 sells out to the crows
    _pick(w, "J2", "encapuchado", "sombra", "«La Milicia no paga")
    _pick(w, "J2", "encapuchado", "desercion", "Desertar")
    old = w.secrets["el_faro"].psk
    _dm(w, "J1", "hablar borin")
    _pick(w, "J1", "borin", "mostrador", "Hablar de El Faro")
    replies = _pick(w, "J1", "borin", "faro", "Cambiar las cerraduras")
    assert w.secrets["el_faro"].psk != old
    assert w.secrets["el_faro"].holders == {"J1"}      # keep=faction.milicia decided
    assert not any(r.target == "J2" for r in replies)  # the deserter hears nothing


def test_everything_survives_a_restart():
    w = _militia_town()
    _found_el_faro(w)
    psk = w.secrets["el_faro"].psk
    w2 = restore(json.loads(json.dumps(snapshot(w))), w.campaign, w.origins,
                 w.adventures, w.bestiary, w.npcs, w.quests, w.factions)
    assert w2.founded == ["el_faro"]
    assert "el_faro" in w2.world_locations             # the room came back
    assert w2.secrets["el_faro"].psk == psk
    _dm(w2, "J1", "ir el_faro")                        # and it is still walkable
    assert w2.characters["J1"].location == "el_faro"


def test_restore_refuses_an_undeclared_founded_settlement():
    import pytest

    from engine.errors import SaveError

    w = _militia_town()
    _found_el_faro(w)
    data = snapshot(w)
    data["founded"] = ["atlantida"]
    with pytest.raises(SaveError, match="atlantida"):
        restore(data, w.campaign, w.origins, w.adventures, w.bestiary,
                w.npcs, w.quests, w.factions)


# --- the DM radio's side (pure planning; serial writing is transport) ----

def test_the_host_plans_the_settlement_slot():
    from host.channel_plan import channel_map, settlement_channel_plan
    from transport.channels import SETTLEMENT_SLOTS

    w = _militia_town()
    assert settlement_channel_plan(w) == []            # nothing founded, no plan
    _found_el_faro(w)
    plan = settlement_channel_plan(w)
    assert plan == [(SETTLEMENT_SLOTS[0], "el_faro", w.secrets["el_faro"].psk)]
    assert channel_map(w)["el_faro"] == SETTLEMENT_SLOTS[0]
    # the static world never loses its slots to a founding
    assert channel_map(w)["plaza"] == 1


# --- review regressions -------------------------------------------------

def test_a_refused_door_still_delivers_the_faction_keys():
    """Membership stands when the door stays shut — and so must the keys it
    carries: a member locked out of their own faction's channel has no
    recovery path (recruitment options hide once joined)."""
    import dataclasses

    from engine.model import InteractionOption

    w = _militia_town()
    _found_el_faro(w)
    adventure = dataclasses.replace(
        w.adventures["la_bodega_del_cuervo"], id="cuartel",
        entry=["faction.milicia"], prologue=None)
    w.adventures["cuartel"] = adventure
    step = w.npcs["encapuchado"].dialogue.steps["sombra"]
    step.options.append(InteractionOption(
        text="Alistarse y marchar al cuartel.",
        join_faction="milicia", enter="cuartel", at="patio"))

    with_char(w, "J9", name="Tarde", location="taberna")
    w.max_running = 0                                    # the door cannot open
    _dm(w, "J9", "hablar encapuchado")
    replies = _pick(w, "J9", "encapuchado", "sombra", "Alistarse")
    assert w.characters["J9"].faction == "milicia"
    assert "J9" in w.secrets["el_faro"].holders          # keyed despite the shut door
    assert any(r.kind == "dm" and r.target == "J9"
               and w.secrets["el_faro"].psk in r.text for r in replies)


def test_settlement_ids_and_names_cannot_collide_with_secret_channels(tmp_path):
    import pytest

    from engine.errors import ContentError
    from engine.loader import load_campaign

    base = ('[campaign]\nid = "x"\nname = "X"\nkey_phrase = "x"\n'
            '[world]\nlocations = ["plaza"]\n[locations.plaza]\nname = "Plaza"\n'
            '[character_start]\nmax_hp = 1\ngold = 1\nattack = 1\nhit_chance = 1\n'
            '[secret_channels.nido]\nname = "nido"\n')
    (tmp_path / "id.toml").write_text(
        base + '[settlements.nido]\nname = "otro"\nregion = "plaza"\n'
               'faction = "f"\nfound_when = ["quest.q"]\n', encoding="utf-8")
    with pytest.raises(ContentError, match="collides with a secret channel"):
        load_campaign(tmp_path / "id.toml")

    # Radio names collide across namespaces: a settlement's radio name is its
    # ID, a secret channel's is its display name.
    base2 = base.replace("[secret_channels.nido]\nname = \"nido\"\n",
                         "[secret_channels.canal_x]\nname = \"nido\"\n")
    (tmp_path / "name.toml").write_text(
        base2 + '[settlements.nido]\nname = "El Nido"\nregion = "plaza"\n'
                'faction = "f"\nfound_when = ["quest.q"]\n', encoding="utf-8")
    with pytest.raises(ContentError, match="share the name"):
        load_campaign(tmp_path / "name.toml")


def test_an_edge_reading_a_non_edge_verb_is_warned():
    from engine.loader import content_warnings
    from engine.model import Edge
    from helpers import load_all

    campaign, adventures, _, npcs, quests, factions = load_all()
    adventures["cripta_del_goblin"].chapters["descenso"].paths.append(
        Edge(to="victoria", conditions=["settlement.el_faro"]))
    warnings = content_warnings(campaign, adventures, npcs, {}, quests, factions)
    assert any("edges only understand" in w for w in warnings)


def test_delivery_and_radio_agree_on_the_channel_name():
    """What the key DM tells the player to type must be EXACTLY what the DM
    radio is provisioned with — Meshtastic matches by hash(name, psk), so a
    mismatch is an unhearable channel (round-2 review regression)."""
    from host.channel_plan import settlement_channel_plan

    w = _militia_town()
    replies = _found_el_faro(w)
    dm = next(r for r in replies if r.kind == "dm" and "clave" in r.text)
    [(_, radio_name, _)] = settlement_channel_plan(w)
    assert radio_name in dm.text                       # "el_faro", the id


def test_hygiene_survives_settlements_without_secret_channels(tmp_path):
    """Round-2 regression: an indentation slip made content_warnings crash
    (UnboundLocalError) on a campaign with settlements and zero secrets."""
    from engine.loader import content_warnings, load_campaign

    src = ('[campaign]\nid = "x"\nname = "X"\nkey_phrase = "x"\n'
           '[world]\nlocations = ["plaza"]\n[locations.plaza]\nname = "Plaza"\n'
           '[character_start]\nmax_hp = 1\ngold = 1\nattack = 1\nhit_chance = 1\n'
           '[settlements.faro]\nname = "El Faro"\nregion = "plaza"\n'
           'faction = "f"\nfound_when = ["quest.q"]\n')
    (tmp_path / "c.toml").write_text(src, encoding="utf-8")
    campaign = load_campaign(tmp_path / "c.toml")
    warnings = content_warnings(campaign, {}, {}, {}, {}, {"f": None})
    assert any("nothing ever founds" in w for w in warnings)   # runs, and still warns


def test_an_unaffordable_payment_fails_whole_and_is_retryable():
    """Marco's rule: no transaction takes more than you have — the option
    fails before ANY consequence (no flag, no quest step), the dialogue stays
    open, and earning the gold makes the retry work."""
    w = _militia_town()
    w.characters["J1"].gold = 10                       # cannot afford the 30
    _dm(w, "J1", "hablar borin")
    _pick(w, "J1", "borin", "mostrador", "Hablar de El Faro")
    _pick(w, "J1", "borin", "faro", "Tomar la empresa")
    _dm(w, "J1", "hablar borin")
    _pick(w, "J1", "borin", "mostrador", "Hablar de El Faro")
    replies = _pick(w, "J1", "borin", "faro", "Aportar materiales")
    assert "no te alcanza" in _texts(replies).lower()
    assert w.characters["J1"].gold == 10               # nothing was taken
    assert "materiales_aportados" not in w.characters["J1"].flags
    assert "el_faro" not in w.founded
    assert "J1" in w.pending                           # still talking: try again

    w.characters["J1"].gold = 40                       # the adventures paid off
    replies = _pick(w, "J1", "borin", "faro", "Aportar materiales")
    assert w.characters["J1"].gold == 10               # 40 - 30
    assert "el_faro" in w.founded                      # and the chain completed


def test_a_settlement_is_not_founded_before_its_chain_is_complete():
    """`found_when` is evaluated at founding (Marco, 2026-09-27): a
    `found_settlement` reached early raises nothing, and says so."""
    from engine import settlements
    from engine.state import QuestProgress
    from helpers import new_world, with_char
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.faction = "milicia"
    out = settlements.found(w, "J1", char, "el_faro")
    assert "el_faro" not in w.founded
    assert any(r.kind == "dm" and "Todavía no" in r.text for r in out)
    char.quests["la_fundacion_del_faro"] = QuestProgress(objective=1, done=True)
    settlements.found(w, "J1", char, "el_faro")
    assert "el_faro" in w.founded
