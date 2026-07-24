"""Secret channels (Hito 13): keys minted at runtime, delivered by DM,
rotated past traitors. The milestone bar: a secret channel can be created,
handed to a subset of players, and rotated to leave anyone out — all without
editing code. And no DRM: leaving keeps your key; rotation is the remedy.
"""

import base64
import json

from engine.dispatch import handle_message
from engine.store import restore, snapshot
from helpers import new_world, with_char
from transport.base import Message


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


def _pick(w, node, npc, step_id, prefix):
    step = w.npcs[npc].dialogue.steps[step_id]
    target = next(i for i, o in enumerate(step.options) if o.text.startswith(prefix))
    return _dm(w, node, str(w.pending[node].shown.index(target) + 1))


def _join_cuervos(w, node):
    """The content path into the nest: take the mark, receive the key."""
    with_char(w, node, name=node, location="taberna")
    _dm(w, node, "hablar encapuchado")
    _pick(w, node, "encapuchado", "sombra", "Escuchar")
    return _pick(w, node, "encapuchado", "oferta", "Aceptar la marca")


# --- mint and deliver ---------------------------------------------------

def test_the_key_is_minted_on_first_grant_and_delivered_by_dm():
    w = new_world()
    replies = _join_cuervos(w, "J1")
    state = w.secrets["el_nido"]
    assert "J1" in state.holders
    raw = base64.b64decode(state.psk)
    assert len(raw) == 32                              # AES256, never the readable kind
    dm = next(r for r in replies if r.kind == "dm" and "clave" in r.text)
    assert state.psk in dm.text and "nido" in dm.text  # name + key, pasteable
    assert not any(r.kind == "channel" and state.psk in r.text for r in replies)
    #                                                  # the key NEVER rides a channel


def test_keys_use_real_entropy_not_the_world_seed():
    """Two worlds with the same seed mint different keys — a key derivable
    from the seed would be no secret (the documented determinism exception)."""
    w1, w2 = new_world(world_seed=1), new_world(world_seed=1)
    _join_cuervos(w1, "J1")
    _join_cuervos(w2, "J1")
    assert w1.secrets["el_nido"].psk != w2.secrets["el_nido"].psk


def test_canales_recovers_a_lost_delivery():
    """LoRa loses messages; the key must be re-askable over the reliable DM."""
    w = new_world()
    _join_cuervos(w, "J1")
    replies = _dm(w, "J1", "canales")
    assert w.secrets["el_nido"].psk in _texts(replies)

    w2 = new_world()
    with_char(w2, "J9")
    assert "no tienes" in _texts(_dm(w2, "J9", "canales")).lower()


# --- rotation: the remedy for a leak ------------------------------------

def test_rotation_leaves_the_traitor_out_in_silence():
    w = new_world()
    for node in ("J1", "J2", "J3"):
        _join_cuervos(w, node)
    old_psk = w.secrets["el_nido"].psk

    _dm(w, "J2", "hablar encapuchado")                 # J2 walks out of the band...
    _pick(w, "J2", "encapuchado", "sombra", "«Quiero salirme")
    assert "J2" in w.secrets["el_nido"].holders        # ...but KEEPS the key (no DRM)

    _dm(w, "J1", "hablar encapuchado")                 # J1 smells a snitch
    replies = _pick(w, "J1", "encapuchado", "sombra", "«Hay un soplón")
    state = w.secrets["el_nido"]
    assert state.psk != old_psk                        # the lock changed
    assert state.holders == {"J1", "J3"}               # loyalty = the keep condition
    for node in ("J1", "J3"):
        assert any(r.kind == "dm" and r.target == node and state.psk in r.text
                   for r in replies)                   # the loyal get the new key
    assert not any(r.target == "J2" for r in replies)  # the dropped hear NOTHING


def test_a_regrant_after_rotation_lets_a_prodigal_back_in():
    w = new_world()
    _join_cuervos(w, "J1")
    _join_cuervos(w, "J2")
    _dm(w, "J2", "hablar encapuchado")
    _pick(w, "J2", "encapuchado", "sombra", "«Quiero salirme")
    _dm(w, "J1", "hablar encapuchado")
    _pick(w, "J1", "encapuchado", "sombra", "«Hay un soplón")
    assert "J2" not in w.secrets["el_nido"].holders

    _dm(w, "J2", "hablar encapuchado")                 # J2 re-takes the mark:
    _pick(w, "J2", "encapuchado", "sombra", "Escuchar")
    replies = _pick(w, "J2", "encapuchado", "oferta", "Aceptar la marca")
    assert "J2" in w.secrets["el_nido"].holders        # welcomed back...
    assert w.secrets["el_nido"].psk in _texts(replies)  # ...with the CURRENT key


def test_rotation_before_any_grant_is_a_quiet_noop():
    w = new_world()
    with_char(w, "J1", location="taberna")
    w.characters["J1"].faction = "cuervos"
    _dm(w, "J1", "hablar encapuchado")
    _pick(w, "J1", "encapuchado", "sombra", "«Hay un soplón")
    assert "el_nido" not in w.secrets                  # no key was ever born


# --- persistence and validation -----------------------------------------

def test_the_secret_survives_a_restart():
    w = new_world()
    _join_cuervos(w, "J1")
    psk = w.secrets["el_nido"].psk
    w2 = restore(json.loads(json.dumps(snapshot(w))), w.campaign, w.origins,
                 w.adventures, w.bestiary, w.npcs, w.quests, w.factions)
    assert w2.secrets["el_nido"].psk == psk            # the key IS state: it survives
    assert "J1" in w2.secrets["el_nido"].holders


def test_a_save_naming_an_undeclared_channel_is_refused():
    import pytest

    from engine.errors import SaveError

    w = new_world()
    _join_cuervos(w, "J1")
    data = snapshot(w)
    data["secrets"]["canal_borrado"] = data["secrets"].pop("el_nido")
    with pytest.raises(SaveError, match="canal_borrado"):
        restore(data, w.campaign, w.origins, w.adventures, w.bestiary,
                w.npcs, w.quests, w.factions)


# --- content guardrails -------------------------------------------------

def test_channel_names_over_the_radio_cap_are_rejected(tmp_path):
    """Meshtastic truncates names past 11 bytes; the hash would never match
    and the channel would be undiscoverably dead."""
    import pytest

    from engine.errors import ContentError
    from engine.loader import load_campaign

    src = ('[campaign]\nid = "x"\nname = "X"\nkey_phrase = "x"\n'
           '[world]\nlocations = ["plaza"]\n[locations.plaza]\nname = "Plaza"\n'
           '[character_start]\nmax_hp = 1\ngold = 1\nattack = 1\nhit_chance = 1\n'
           '[secret_channels.x]\nname = "nombre_demasiado_largo"\n')
    (tmp_path / "c.toml").write_text(src, encoding="utf-8")
    with pytest.raises(ContentError, match="11 bytes"):
        load_campaign(tmp_path / "c.toml")


# --- review regressions -------------------------------------------------

def test_restore_refuses_holders_without_a_key():
    """grant() mints before the first holder, so this state is impossible
    live; restoring it would deliver blank keys and mute rotation."""
    import pytest

    from engine.errors import SaveError

    w = new_world()
    _join_cuervos(w, "J1")
    data = snapshot(w)
    data["secrets"]["el_nido"]["psk"] = ""
    with pytest.raises(SaveError, match="no psk"):
        restore(data, w.campaign, w.origins, w.adventures, w.bestiary,
                w.npcs, w.quests, w.factions)
    data["secrets"]["el_nido"]["psk"] = None
    with pytest.raises(SaveError, match="string"):
        restore(data, w.campaign, w.origins, w.adventures, w.bestiary,
                w.npcs, w.quests, w.factions)


def test_empty_and_duplicate_secret_names_are_rejected(tmp_path):
    import pytest

    from engine.errors import ContentError
    from engine.loader import load_campaign

    base = ('[campaign]\nid = "x"\nname = "X"\nkey_phrase = "x"\n'
            '[world]\nlocations = ["plaza"]\n[locations.plaza]\nname = "Plaza"\n'
            '[character_start]\nmax_hp = 1\ngold = 1\nattack = 1\nhit_chance = 1\n')
    (tmp_path / "empty.toml").write_text(
        base + '[secret_channels.x]\nname = ""\n', encoding="utf-8")
    with pytest.raises(ContentError, match="non-empty"):
        load_campaign(tmp_path / "empty.toml")

    (tmp_path / "dup.toml").write_text(
        base + '[secret_channels.a]\nname = "nido"\n'
               '[secret_channels.b]\nname = "nido"\n', encoding="utf-8")
    with pytest.raises(ContentError, match="share the name"):
        load_campaign(tmp_path / "dup.toml")


def test_an_empty_keep_means_every_living_holder_survives():
    """keep = []: no test, no filter — pinned so a refactor can't flip it to
    'empty keep drops everyone'."""
    w = new_world()
    w.campaign.secret_channels["el_nido"].keep = []
    for node in ("J1", "J2"):
        _join_cuervos(w, node)
    w.characters["J2"].hp = 0                          # the dead still drop
    old = w.secrets["el_nido"].psk
    _dm(w, "J1", "hablar encapuchado")
    _pick(w, "J1", "encapuchado", "sombra", "«Hay un soplón")
    assert w.secrets["el_nido"].psk != old
    assert w.secrets["el_nido"].holders == {"J1"}
