"""Factions (Hito 12): membership through content, and affiliation read by
the three encounter mechanics — combat hit odds, targeting, and world raids.
The milestone bar: two characters of different factions get different results
in the SAME encounter, with the difference defined only in content.
"""

import json

from engine import raids
from engine.dispatch import handle_message
from engine.store import restore, snapshot
from helpers import new_world, with_char
from transport.base import Message


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _ch(w, node, channel, text, now=0.0):
    return handle_message(w, Message(node, "channel", channel, None, text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


def _pick(w, node, npc, step_id, prefix):
    """Answer a pending dialogue with the option whose text starts with `prefix`."""
    step = w.npcs[npc].dialogue.steps[step_id]
    target = next(i for i, o in enumerate(step.options) if o.text.startswith(prefix))
    return _dm(w, node, str(w.pending[node].shown.index(target) + 1))


# --- membership: joined, refused, deserted, left — all content-gated ----

def test_recruitment_is_gated_by_faction_none():
    w = new_world()
    with_char(w, "J1", location="tienda")
    _dm(w, "J1", "hablar borin")
    _pick(w, "J1", "borin", "mostrador", "Preguntar por la Milicia")
    replies = _pick(w, "J1", "borin", "milicia", "Unirse")
    assert w.characters["J1"].faction == "milicia"
    assert "Milicia" in _texts(replies)

    # a member no longer sees the recruitment option at all
    _dm(w, "J1", "hablar borin")
    step = w.npcs["borin"].dialogue.steps["mostrador"]
    shown_texts = [step.options[i].text for i in w.pending["J1"].shown]
    assert not any(t.startswith("Preguntar por la Milicia") for t in shown_texts)


def test_defection_is_visible_only_to_the_rival_and_announces():
    w = new_world()
    with_char(w, "J1", location="taberna")
    w.characters["J1"].faction = "milicia"
    _dm(w, "J1", "hablar encapuchado")
    replies = _pick(w, "J1", "encapuchado", "sombra", "«La Milicia no paga")
    replies += _pick(w, "J1", "encapuchado", "desercion", "Desertar")
    assert w.characters["J1"].faction == "cuervos"
    assert "rep.desertor" in w.characters["J1"].flags
    assert any(r.kind == "channel" and r.target == "taberna" and "trato" in r.text
               for r in replies)                       # the room saw the gesture


def test_leaving_returns_you_to_none():
    w = new_world()
    with_char(w, "J1", location="taberna")
    w.characters["J1"].faction = "cuervos"
    _dm(w, "J1", "hablar encapuchado")
    _pick(w, "J1", "encapuchado", "sombra", "«Quiero salirme")
    assert w.characters["J1"].faction == ""
    assert w.condition_met(w.characters["J1"], "faction.none")


def test_status_line_names_your_faction():
    w = new_world()
    with_char(w, "J1")
    w.characters["J1"].faction = "milicia"
    assert "Milicia" in _texts(_dm(w, "J1", "estado"))


# --- the milestone bar: same encounter, different factions, content-only --

def _party_in_the_patio(w):
    """Two characters of rival factions standing in the same fight."""
    for node, faction in (("J1", "cuervos"), ("J2", "milicia")):
        with_char(w, node, name=node, location="plaza", hit_chance=0, attack=1)
        char = w.characters[node]
        char.flags.add("acepte_el_encargo")
        char.faction = faction
        w.admit(node, "la_bodega_del_cuervo", at="patio")
    return w.characters["J1"], w.characters["J2"]


def test_same_encounter_treats_factions_differently():
    """The bandit's stances (content): cuervos hit_mod -100 (never hit, avoided
    as a target), milicia +30 (70 -> 100: always hit, preferred)."""
    w = new_world(world_seed=3)
    cuervo_member, miliciano = _party_in_the_patio(w)
    for now in range(1, 30):
        _ch(w, "J1", "patio", "!atacar bandido", float(now))
        _ch(w, "J2", "patio", "!atacar bandido", float(now))
        if "patio" not in w.combats:
            break
    assert cuervo_member.hp == cuervo_member.max_hp   # never touched: one of ours
    assert miliciano.hp < miliciano.max_hp            # every monster turn hit the rival


def test_avoided_members_are_still_hit_when_alone():
    """"avoid" is a preference, not immunity from being the only target."""
    w = new_world(world_seed=3)
    with_char(w, "J1", location="plaza", hit_chance=0, attack=1)
    char = w.characters["J1"]
    char.flags.add("acepte_el_encargo")
    char.faction = "cuervos"
    w.admit("J1", "la_bodega_del_cuervo", at="patio")
    _ch(w, "J1", "patio", "!atacar bandido", 1.0)
    # alone, the cuervo IS the target — but the -100 hit_mod still means a miss
    assert char.hp == char.max_hp
    assert "patio" in w.combats and "J1" in w.combats["patio"].order


# --- raids: the world encounter reads affiliation -----------------------

def _raid_world():
    w = new_world(world_seed=5)
    for node, faction in (("J1", "cuervos"), ("J2", "milicia")):
        with_char(w, node, name=node, location="plaza")
        w.characters[node].faction = faction
        w.characters[node].gold = 30
    return w


def test_a_raid_robs_by_faction():
    """cuervos chance_mod -100 -> untouchable; milicia +40 -> 100%: certain."""
    w = _raid_world()
    raids.rearm(w, now=0.0)
    due = w.raid_next["patrulla_de_cuervos"]
    assert raids.tick(w, now=due - 1) == []            # not yet
    replies = raids.tick(w, now=due + 1)
    assert w.characters["J1"].gold == 30               # a cuervo is never robbed
    assert w.characters["J2"].gold < 30                # the miliciano always is
    assert any(r.kind == "channel" and r.target == "plaza" and "patrulla" in r.text.lower()
               for r in replies)                       # the pass is public
    assert any(r.kind == "dm" and r.target == "J2" and "quitan" in r.text.lower()
               for r in replies)                       # the toll is personal
    assert w.raid_next["patrulla_de_cuervos"] > due    # next pass scheduled


def test_a_raid_skips_empty_routes():
    w = new_world(world_seed=5)
    raids.rearm(w, now=0.0)                            # nobody exists at all
    due = w.raid_next["patrulla_de_cuervos"]
    assert raids.tick(w, now=due + 1) == []            # no airtime for nobody


def test_faction_and_raid_stream_survive_a_restart():
    w = _raid_world()
    raids.rearm(w, now=0.0)
    raids.tick(w, now=w.raid_next["patrulla_de_cuervos"] + 1)
    w2 = restore(json.loads(json.dumps(snapshot(w))), w.campaign, w.origins,
                 w.adventures, w.bestiary, w.npcs, w.quests, w.factions)
    assert w2.characters["J1"].faction == "cuervos"
    assert w2.raid_counter == w.raid_counter           # the seeded stream keeps its place

    import pytest

    from engine.errors import SaveError
    data = snapshot(w)
    data["characters"]["J1"]["faction"] = "borrada"
    with pytest.raises(SaveError, match="borrada"):
        restore(data, w.campaign, w.origins, w.adventures, w.bestiary,
                w.npcs, w.quests, w.factions)


# --- review regressions -------------------------------------------------

def test_a_raid_cannot_reach_into_an_adventure():
    """Room ids are local per bundle: a member standing in an adventure room
    that shares an id with the raid's route is beyond the raid's reach — and
    a route occupied ONLY by such members (or corpses) fires nothing."""
    import dataclasses

    w = _raid_world()
    adventure = w.adventures["la_bodega_del_cuervo"]
    adventure.locations["plaza"] = dataclasses.replace(
        adventure.locations["patio"], id="plaza")     # a colliding room id
    adventure.chapters["el_patio"].locations.append("plaza")
    for node in ("J1", "J2"):
        w.characters[node].flags.add("acepte_el_encargo")
        w.admit(node, "la_bodega_del_cuervo", at="plaza")
        assert w.characters[node].location == "plaza"   # inside the ADVENTURE's plaza

    raids.rearm(w, now=0.0)
    replies = raids.tick(w, now=w.raid_next["patrulla_de_cuervos"] + 1)
    assert replies == []                              # nobody world-side: no pass at all
    assert w.characters["J2"].gold == 30              # the miliciano was untouchable inside


def test_joining_a_faction_can_open_the_same_options_door():
    """An 'enroll and enter' option: join_faction is part of the door's key,
    so it must apply before the entry conditions are checked."""
    import dataclasses

    w = new_world()
    with_char(w, "J1", location="taberna")
    adventure = dataclasses.replace(
        w.adventures["la_bodega_del_cuervo"], id="cuartel",
        entry=["faction.milicia"], prologue=None)
    w.adventures["cuartel"] = adventure

    from engine.model import InteractionOption
    step = w.npcs["encapuchado"].dialogue.steps["sombra"]
    step.options.append(InteractionOption(
        text="Alistarse y marchar al cuartel.",
        join_faction="milicia", enter="cuartel", at="patio"))
    _dm(w, "J1", "hablar encapuchado")
    replies = _pick(w, "J1", "encapuchado", "sombra", "Alistarse")
    assert w.characters["J1"].faction == "milicia"    # enrolled...
    assert w.characters["J1"].adventure == "cuartel"  # ...and through the door it keys
    assert "Milicia" in _texts(replies)


def test_duplicate_raid_ids_and_zero_every_are_rejected(tmp_path):
    import pytest

    from engine.errors import ContentError
    from engine.loader import load_campaign

    base = (
        '[campaign]\nid = "x"\nname = "X"\nkey_phrase = "x"\n'
        '[world]\nlocations = ["plaza"]\n[locations.plaza]\nname = "Plaza"\n'
        '[character_start]\nmax_hp = 1\ngold = 1\nattack = 1\nhit_chance = 1\n'
    )
    dup = base + ('[[raids]]\nid = "r"\ndescription = "d"\nlocations = ["plaza"]\n'
                  'every = 10\n' ) * 2
    (tmp_path / "dup.toml").write_text(dup, encoding="utf-8")
    with pytest.raises(ContentError, match="duplicate raid"):
        load_campaign(tmp_path / "dup.toml")

    zero = base + ('[[raids]]\nid = "r"\ndescription = "d"\nlocations = ["plaza"]\n'
                   'every = 0\n')
    (tmp_path / "zero.toml").write_text(zero, encoding="utf-8")
    with pytest.raises(ContentError, match="positive"):
        load_campaign(tmp_path / "zero.toml")


def test_a_refused_door_still_announces_the_enrollment():
    """The gate effects stand when the door stays shut — and anything that
    changed must be said: a silently-joined faction reads as a bug."""
    import dataclasses

    from engine.model import InteractionOption

    w = new_world()
    with_char(w, "J1", location="taberna")
    adventure = dataclasses.replace(
        w.adventures["la_bodega_del_cuervo"], id="cuartel",
        entry=["faction.milicia"], prologue=None)
    w.adventures["cuartel"] = adventure
    step = w.npcs["encapuchado"].dialogue.steps["sombra"]
    step.options.append(InteractionOption(
        text="Alistarse y marchar al cuartel.",
        join_faction="milicia", enter="cuartel", at="patio"))

    w.max_running = 0                                 # the door cannot open now
    _dm(w, "J1", "hablar encapuchado")
    replies = _pick(w, "J1", "encapuchado", "sombra", "Alistarse")
    assert w.characters["J1"].faction == "milicia"    # enrolled, entry deferred...
    assert any("Milicia" in r.text for r in replies)  # ...and TOLD so
    assert any("más tarde" in r.text.lower() for r in replies)
