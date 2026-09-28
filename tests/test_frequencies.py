"""Adventure frequencies: adventure rooms ride neutral channels
(aventura1/aventura2) instead of room names that lie once a chapter
moves on; an adventure may name and key its own; the loader refuses
clashes; the chapter news says where to play now."""

import pytest

from mmmrpg.engine.loader import load_content
from helpers import CAMPAIGN, ch, dm, load_all, new_world, texts, with_char


def _into_the_bodega(w, node="J1"):
    char = with_char(w, node, location="plaza", hit_chance=100, attack=100)
    char.flags.add("acepte_el_encargo")
    w.admit(node, "la_bodega_del_cuervo", force=True, at="patio")
    return char


def test_adventure_rooms_ride_neutral_frequencies():
    """Playtest 2026-09-24: `patio` carried the guarida and lied.
    Now: aventura1/aventura2."""
    w = new_world()
    _into_the_bodega(w)
    assert w.channel_label("patio") == "aventura1"
    assert w.channel_label("bodega") == "aventura2"
    assert "canal aventura1" in texts(dm(w, "J1", "mirar"))


def test_every_adventure_shares_the_campaign_frequencies():
    campaign, adventures, *_ = load_all()
    for aid in adventures:
        assert [campaign.frequency(i) for i in range(2)] == ["aventura1", "aventura2"]


def test_the_chapter_change_is_announced_with_where_to_play():
    w = new_world()
    _into_the_bodega(w)
    replies = ch(w, "J1", "patio", "!atacar bandido")
    news = [r for r in replies if r.kind == "channel" and "los espera" in r.text]
    assert news, "the arrival narration was broadcast"
    assert "Ahora se juega en: La guarida del Cuervo, canal aventura1" in news[0].text
    # every frequency the adventure used hears it (patio=aventura1, bodega=aventura2)
    assert {r.target for r in news} >= {"guarida", "bodega"}
    # the room itself goes where the group now stands, once, for everyone
    staged = next(r for r in news if r.target == "guarida")
    assert "La guarida del Cuervo" in staged.text and "Aquí: " in staged.text
    assert "Puedes hablar con: Tolo" in staged.text
    # ...and by DM only a pointer (2026-09-25: no longer the whole text twice)
    dms = [r for r in replies if r.kind == "dm" and r.target == "J1"]
    assert any("sigue en el canal aventura1" in r.text for r in dms)
    assert not any("los espera" in r.text for r in dms)


# --- an adventure's own frequencies ------------------------------------------

def _adventure_with(tmp_path, lines):
    from mmmrpg.engine.loader import load_adventure
    src = (CAMPAIGN.parent / "adventures" / "cripta_del_goblin.toml").read_text()
    path = tmp_path / "a.toml"
    path.write_text(src.replace('[adventure]\n', '[adventure]\n' + lines, 1))
    return load_adventure(path, load_content(CAMPAIGN).bestiary)


def test_an_adventure_may_name_and_key_its_own_frequencies(tmp_path):
    """Marco, 2026-09-24: generic by default, but the option stays open — a
    frequency whose name is a secret to learn (the post-apocalyptic setting)."""
    a = _adventure_with(tmp_path, 'channels = ["eco7", "bunker"]\nkey_phrase = "radioMuerta"\n')
    w = new_world()
    assert w.campaign.frequency(0, a) == "eco7"
    assert w.campaign.adventure_key(a) == "radioMuerta"
    assert w.campaign.frequency(1) == "aventura2"          # the generic stays the default
    assert w.campaign.adventure_key() == w.campaign.key_phrase


def test_an_adventures_own_frequencies_are_what_the_dm_says():
    w = new_world()
    w.adventures["la_bodega_del_cuervo"].channels = ["eco7", "bunker"]
    _into_the_bodega(w)
    assert w.channel_label("patio") == "eco7"
    assert "canal eco7" in texts(dm(w, "J1", "mirar"))


@pytest.mark.parametrize("lines, match", [
    ('channel_base = "cripta"\n', "channel_base"),
    ('key_phrase = "otraClave"\n', "needs own `channels`"),
    ('channels = ["eco7"]\n', "exactly 2"),
    ('channels = ["eco7", "eco7"]\n', "repeats"),
])
def test_own_frequencies_are_checked(tmp_path, lines, match):
    from mmmrpg.engine.errors import ContentError
    with pytest.raises(ContentError, match=match):
        _adventure_with(tmp_path, lines)


def test_own_frequencies_cannot_clash_with_other_radio_names():
    from mmmrpg.engine.errors import ContentError
    from mmmrpg.engine.loader import Content, validate_content
    campaign, adventures, _, npcs, quests, factions = load_all()
    adventures["la_bodega_del_cuervo"].channels = ["plaza", "bunker"]
    with pytest.raises(ContentError, match="world room"):
        validate_content(Content(campaign, adventures=adventures,
                                 npcs=npcs, quests=quests, factions=factions))
    adventures["la_bodega_del_cuervo"].channels = ["aventura1", "bunker"]
    with pytest.raises(ContentError, match="campaign"):
        validate_content(Content(campaign, adventures=adventures,
                                 npcs=npcs, quests=quests, factions=factions))


# --- the loader refuses ------------------------------------------------------

def test_a_bad_adventure_channel_is_refused(tmp_path):
    from mmmrpg.engine.errors import ContentError
    from mmmrpg.engine.loader import load_campaign
    src = CAMPAIGN.read_text().replace('adventure_channel = "aventura"',
                                       'adventure_channel = "Sala Grande"')
    bad = tmp_path / "c.toml"
    bad.write_text(src)
    with pytest.raises(ContentError, match="adventure_channel"):
        load_campaign(bad)


def test_an_adventure_channel_with_capitals_is_refused(tmp_path):
    from mmmrpg.engine.errors import ContentError
    from mmmrpg.engine.loader import load_campaign
    bad = tmp_path / "c.toml"
    bad.write_text(CAMPAIGN.read_text().replace('adventure_channel = "aventura"',
                                                'adventure_channel = "Sala"'))
    with pytest.raises(ContentError, match="lowercase"):
        load_campaign(bad)


def test_a_frequency_cannot_reuse_a_world_room_name():
    from mmmrpg.engine.errors import ContentError
    from mmmrpg.engine.loader import Content, validate_content
    campaign, adventures, _, npcs, quests, factions = load_all()
    campaign.world.locations.append("aventura1")
    with pytest.raises(ContentError, match="world room"):
        validate_content(Content(campaign, adventures=adventures,
                                 npcs=npcs, quests=quests, factions=factions))


def test_a_chapter_with_more_rooms_than_frequencies_is_rejected(tmp_path):
    from mmmrpg.engine.errors import ContentError
    from mmmrpg.engine.loader import load_adventure, load_bestiary
    bestiary = load_bestiary(CAMPAIGN.parent / "bestiary")
    src = (CAMPAIGN.parent / "adventures" / "la_bodega_del_cuervo.toml").read_text()
    src = src.replace('locations = ["guarida"]', 'locations = ["guarida", "patio", "bodega"]')
    path = tmp_path / "a.toml"
    path.write_text(src)
    with pytest.raises(ContentError, match="frequencies"):
        load_adventure(path, bestiary)
