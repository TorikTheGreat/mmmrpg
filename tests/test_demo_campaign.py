"""The demo campaign, played end to end by two simulated players.

This is the living harness the milestones feed: every mechanic the engine has
should appear in this run — creation, NPC dialogue, quests (given, automatic,
group-via-world-flags), the diegetic entry with two doors, multi-chapter
adventure with channel recycling, an in-adventure NPC, the reputation arc
(mark, public announce, redemption), combat with the turn machine, and a
mid-run save/restore. When a new mechanic lands (factions, channels, stealth),
it gets a beat here.
"""

import json

from engine.dispatch import handle_message
from engine.render import look_text
from engine.store import restore, snapshot
from helpers import new_world, with_char
from transport.base import Message


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _ch(w, node, channel, text, now=0.0):
    return handle_message(w, Message(node, "channel", channel, None, text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


def _kill(w, nodes, channel, target, deadline=200):
    """Take turns attacking on the channel until the target falls. Whoever's
    turn it isn't just gets «no es tu turno» — like a real party would."""
    for now in range(deadline):
        for node in nodes:
            replies = _ch(w, node, channel, f"!atacar {target}", float(now))
            inst = w.running.get("la_bodega_del_cuervo")
            if inst is None or target not in inst.monsters or not inst.monsters[target].alive:
                return replies
    raise AssertionError(f"{target} never died")


def test_the_demo_campaign_end_to_end():
    w = new_world(with_origins=True, world_seed=11)

    # --- two players arrive: one walks the full creation, one is seeded ---
    _dm(w, "J1", "crear Ana")
    _dm(w, "J1", "1")                       # origin
    while "J1" in w.pending and w.pending["J1"].stage == "step":
        _dm(w, "J1", "1")
    _dm(w, "J1", "Vino a saldar una deuda que no es suya.")
    ana = w.characters["J1"]
    assert ana.location == w.spawn
    with_char(w, "J2", name="Bruno", location="plaza")
    bruno = w.characters["J2"]
    ana.attack = bruno.attack = 6           # a party that can actually win
    ana.hit_chance = bruno.hit_chance = 95
    ana.hp = ana.max_hp = bruno.hp = bruno.max_hp = 40

    # --- the errand: Borin gives the quest and the key, then the doors ---
    for node in ("J1", "J2"):
        _dm(w, node, "ir tienda")
        _dm(w, node, "hablar borin")
        _dm(w, node, "1")                   # ask about the robbery
        _dm(w, node, "1")                   # accept -> flag + quest
        assert "el_hierro_de_borin" in w.characters[node].quests
    _dm(w, "J1", "1")                       # leave now -> prologue
    _dm(w, "J1", "1")                       # the front gate
    assert ana.location == "patio"
    _dm(w, "J2", "1")                       # J2 takes the loose grate instead
    replies = _dm(w, "J2", "2")
    assert bruno.location == "bodega"
    assert "pocion" in bruno.inventory      # the sneaky door's little edge
    roster = w.running["la_bodega_del_cuervo"].roster
    assert roster["J1"].door == "patio" and roster["J2"].door == "bodega"
    assert roster["J1"].home == "tienda"    # the world room they left from

    # --- chapter 1: the guard falls, the party regroups below ---
    _kill(w, ["J1"], "patio", "bandido")
    inst = w.running["la_bodega_del_cuervo"]
    assert inst.current_chapter == "la_guarida"
    assert ana.location == bruno.location == "guarida"   # both relocated
    assert "la_banda_sabe_de_ti" in w.flags              # the chapter marked the world
    # ...which advanced the GROUP quest for both, through shared world state:
    assert w.characters["J1"].quests["el_hierro_de_borin"].objective == 1
    assert w.characters["J2"].quests["el_hierro_de_borin"].objective == 1

    # --- mid-adventure restart: nothing is lost ---
    w2 = restore(json.loads(json.dumps(snapshot(w))), w.campaign, w.origins,
                 w.adventures, w.bestiary, w.npcs, w.quests)
    assert w2.running["la_bodega_del_cuervo"].current_chapter == "la_guarida"
    assert w2.characters["J2"].quests["el_hierro_de_borin"].objective == 1
    w = w2
    ana, bruno = w.characters["J1"], w.characters["J2"]

    # --- the moral beat: Ana frees Tolo; Bruno leaves him — publicly ---
    _dm(w, "J1", "hablar prisionero")
    _dm(w, "J1", "1")
    assert "liberaste_a_tolo" in ana.flags
    _dm(w, "J2", "hablar prisionero")
    replies = _dm(w, "J2", "2")
    assert "rep.abandono_al_aprendiz" in bruno.flags
    assert any(r.kind == "channel" and r.target == "guarida" and "Tolo" in r.text
               for r in replies)                          # the room witnessed it
    assert "limpiar_tu_nombre" in bruno.quests            # the redemption quest auto-started

    # --- chapter 2: the boss falls; both quests complete on the world flag ---
    replies = _kill(w, ["J1", "J2"], "guarida", "cuervo")
    assert "la_bodega_del_cuervo" not in w.running        # victory tore it down
    assert "hierro_recuperado" in w.flags
    assert ana.location == "plaza" and bruno.location == "plaza"
    assert w.characters["J1"].quests["el_hierro_de_borin"].done
    assert w.characters["J2"].quests["el_hierro_de_borin"].done
    assert "rep.heroe_del_pueblo" in ana.flags
    assert any("héroe" in r.text for r in replies if r.kind == "channel")

    # --- the world remembers: Borin's dialogue changed ---
    _dm(w, "J1", "ir tienda")
    replies = _dm(w, "J1", "hablar borin")
    assert "cuervos" in _texts(replies).lower()           # world.* condition now shows it
    assert "robo" not in _texts(replies).lower()           # and the job is gone (not.)

    # --- redemption: Bruno pays his penance and the mark is erased ---
    _dm(w, "J2", "ir taberna")
    _dm(w, "J2", "hablar tabernero")
    shown = w.pending["J2"].shown
    step = w.npcs["tabernero"].dialogue.steps["saludo"]
    penance = next(i for i in shown if step.options[i].text.startswith("Pagar ronda"))
    replies = _dm(w, "J2", str(shown.index(penance) + 1))
    assert bruno.quests["limpiar_tu_nombre"].done
    assert "rep.abandono_al_aprendiz" not in bruno.flags             # clean again
    assert "vuelven a mirarte" in _texts(replies)

    # --- factions: the town splits, and the world treats them apart ---
    _dm(w, "J1", "hablar borin")                          # Ana joins the militia
    _answer(w, "J1", "borin", "mostrador", "¿Y la Milicia?")
    _answer(w, "J1", "borin", "milicia", "Unirse")
    _dm(w, "J2", "hablar encapuchado")                    # Bruno takes the mark
    _answer(w, "J2", "encapuchado", "sombra", "Escuchar")
    _answer(w, "J2", "encapuchado", "oferta", "Aceptar la marca")
    assert ana.faction == "milicia" and bruno.faction == "cuervos"
    # ...and the mark brings the nest's key: a real secret, held only by crows
    assert "J2" in w.secrets["el_nido"].holders
    assert "J1" not in w.secrets["el_nido"].holders

    from engine import raids
    _dm(w, "J1", "ir plaza")
    _dm(w, "J2", "ir plaza")
    ana_gold, bruno_gold = ana.gold, bruno.gold
    raids.rearm(w, now=10_000.0)
    replies = raids.tick(w, now=w.raid_next["patrulla_de_cuervos"] + 1)
    assert ana.gold < ana_gold                            # the militia pays the toll
    assert bruno.gold == bruno_gold                       # nobody robs a cuervo
    assert any(r.kind == "channel" and r.target == "plaza" for r in replies)

    # --- the prize: Ana walks the founding chain and El Faro rises ---
    ana.gold = 60
    _dm(w, "J1", "ir tienda")
    _dm(w, "J1", "hablar borin")
    _answer(w, "J1", "borin", "mostrador", "Hablar de El Faro")
    _answer(w, "J1", "borin", "faro", "Tomar la empresa")
    _dm(w, "J1", "hablar borin")
    _answer(w, "J1", "borin", "mostrador", "Hablar de El Faro")
    replies = _answer(w, "J1", "borin", "faro", "Aportar materiales")
    assert "el_faro" in w.founded                         # the world grew
    assert "J1" in w.secrets["el_faro"].holders           # the militia holds the key
    assert "J2" not in w.secrets["el_faro"].holders       # the crow does not
    _dm(w, "J1", "ir el_faro")
    assert ana.location == "el_faro"                      # and the town is walkable

    # --- stealth: the crow slips into the militia's town, unseen ---
    bruno.stealth = 200                                   # a professional, tonight
    replies = _dm(w, "J2", "colarse el_faro")
    assert bruno.location == "el_faro"
    assert not any(r.kind == "channel" and r.target == "el_faro" for r in replies)
    assert "Bruno" not in look_text(w, "J1", ana)         # Ana never saw him come in
    replies = _dm(w, "J2", "ir plaza")                    # walking out openly blows it
    assert any("oculto" in r.text for r in replies if r.kind == "channel")


def test_the_tutorial_walks_a_newcomer_through_the_core_loop():
    """The fourth use of the interaction graph, pure content: Mira's lessons
    become verifiable quest objectives (each one an action that leaves a
    DSL-readable trace), and the first objective completes during the very
    dialogue that granted the quest — instant feedback IS the tutorial."""
    w = new_world()
    char = with_char(w, "J1", name="Nova", location="plaza", gold=10)
    _dm(w, "J1", "hablar pregonera")
    replies = _dm(w, "J1", "1")                      # "Sí, explícame"
    assert "primeros_pasos" in char.quests
    assert any("mirar" in r.text for r in replies)   # the lesson itself
    _dm(w, "J1", "1")                                # lesson two: moving
    _dm(w, "J1", "ir tienda")
    _dm(w, "J1", "comprar pocion")
    assert char.quests["primeros_pasos"].objective == 2   # has.pocion advanced it
    _dm(w, "J1", "ir plaza")
    _dm(w, "J1", "hablar pregonera")
    replies = _answer(w, "J1", "pregonera", "saludo", "Ya compré")
    assert char.quests["primeros_pasos"].done
    assert "rep.vecino" in char.flags
    # ...and the mark buys something: the vecino-only option now shows.
    _dm(w, "J1", "9")                                # still in her lessons: leave first
    _dm(w, "J1", "hablar pregonera")
    replies = _answer(w, "J1", "pregonera", "saludo", "¿Algo para un vecino?")
    assert any("encapuchado" in r.text for r in replies)


def _answer(w, node, npc, step_id, prefix):
    """Answer a pending dialogue with the option whose text starts with `prefix`."""
    step = w.npcs[npc].dialogue.steps[step_id]
    target = next(i for i, o in enumerate(step.options) if o.text.startswith(prefix))
    return _dm(w, node, str(w.pending[node].shown.index(target) + 1))


def test_defeat_also_marks_the_world():
    """Both endings leave a trace — the emergent overarching story."""
    w = new_world()
    with_char(w, "J1", location="tienda", hit_chance=0)   # doomed: never hits
    w.characters["J1"].hp = 1
    _dm(w, "J1", "hablar borin")
    _dm(w, "J1", "1")
    _dm(w, "J1", "1")
    _dm(w, "J1", "1")
    _dm(w, "J1", "1")                                     # front gate, hp 1
    _ch(w, "J1", "patio", "!atacar bandido")              # the guard answers...
    assert not w.characters["J1"].alive
    assert "la_bodega_del_cuervo" not in w.running
    assert "la_banda_se_envalentona" in w.flags


def test_every_chapter_fits_the_channel_budget():
    """A guard for ALL content, present and future: no chapter may declare more
    rooms than there are adventure channel slots, and the world must fit its
    pool — a room past the budget broadcasts into the void (transport drops
    it). This is the test that will catch the alpha campaign too."""
    from transport.channels import ADVENTURE_CHANNELS, WORLD_CHANNELS

    w = new_world()
    # static rooms only: founded settlements ride their own slot pool
    assert len(w.campaign.world.locations) <= len(WORLD_CHANNELS)
    for aid, adventure in w.adventures.items():
        for cid, chapter in adventure.chapters.items():
            assert len(chapter.locations) <= len(ADVENTURE_CHANNELS), \
                f"adventure '{aid}' chapter '{cid}' declares {len(chapter.locations)} " \
                f"rooms but only {len(ADVENTURE_CHANNELS)} adventure channels exist"
