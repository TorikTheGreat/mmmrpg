"""Using what you carry (`usar`): potions heal and are spent, in a fight
they are your turn's action, equipment points to `equipar`; and every
place an item is shown names the id to type."""

from helpers import ch, dm, enter_adventure, new_world, texts, with_char


def test_using_a_potion_heals_and_spends_it():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("pocion")
    char.hp = 5
    replies = dm(w, "J1", "usar Pocion")
    assert char.hp == 11                            # hp +6 in the demo's items/
    assert "pocion" not in char.inventory
    assert texts(replies) == "Usas Poción (PV +6).  Tienes 11/20 PV."


def test_using_at_full_health_keeps_the_potion():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("pocion")
    dm(w, "J1", "usar pocion")
    assert "pocion" in char.inventory


def test_healing_stops_at_max_hp():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.hp = char.max_hp - 1
    char.inventory.append("pocion")
    dm(w, "J1", "usar pocion")
    assert char.hp == char.max_hp


def test_using_what_you_do_not_carry():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "no llevas «pocion»" in texts(dm(w, "J1", "usar pocion"))


def test_a_potion_in_combat_is_your_turns_action():
    """Playtest 2026-09-24, Marco: using an item in a fight spends the turn
    («¿curo o pego?»)."""
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    char.inventory.append("pocion")
    ch(w, "J1", "cripta", "!atacar goblin")        # opens the fight
    fight = w.combats["cripta"]
    fight.current = fight.order.index("J1")
    char.hp = 3
    replies = ch(w, "J1", "cripta", "!usar pocion")
    text = texts(replies)
    assert "usa Poción" in text and "pocion" not in char.inventory
    # The turn passed: the goblin acted, and the machine announced J1 again.
    assert text.index("usa Poción") < text.index("Goblin")
    assert "Turno de" in text


def test_a_potion_off_turn_is_refused():
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    char.inventory.append("pocion")
    ch(w, "J1", "cripta", "!atacar goblin")
    fight = w.combats["cripta"]
    fight.current = fight.order.index("goblin")
    char.hp = 3
    assert "no es tu turno" in texts(ch(w, "J1", "cripta", "!usar pocion"))
    assert "pocion" in char.inventory


def test_using_equipment_points_to_equipar():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("espada_corta")
    assert "equipar espada_corta" in texts(dm(w, "J1", "usar espada"))
    assert "espada_corta" in char.inventory


def test_a_reward_names_the_id_too():
    from mmmrpg.engine import interaction
    from mmmrpg.engine.model import InteractionOption
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    out = interaction.apply_block(w, "J1", char, InteractionOption(
        text="", give_items=["pocion"]))
    assert "Recibes: Poción (pocion)." in texts(out)


# --- the `use` block: the option vocabulary (Marco, 2026-09-30) ------------------

def _usable(w, item_id="amuleto", *, consumed=True, **use):
    """Register an item whose `use` block says `use` (an InteractionOption)."""
    from mmmrpg.engine.model import InteractionOption, Item
    w.campaign.items[item_id] = Item(id=item_id, name=item_id.capitalize(),
                                     use=InteractionOption(text="", **use),
                                     consumed=consumed)
    return w.campaign.items[item_id]


def test_a_use_speaks_the_option_vocabulary():
    w = new_world()
    _usable(w, lore="Brilla un momento.", set_flags=["bendecido"],
            set_world_flags=["amuleto_usado"], give_items=["pocion"])
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("amuleto")
    out = texts(dm(w, "J1", "usar amuleto"))
    assert out == "Usas Amuleto.  Brilla un momento.  Recibes: Poción (pocion)."
    assert "bendecido" in char.flags and "amuleto_usado" in w.flags
    assert char.inventory == ["pocion"]                  # spent, and the gift arrived


def test_a_use_whose_conditions_do_not_hold_is_refused_and_kept():
    w = new_world()
    _usable(w, conditions=["flag.iniciado"], set_flags=["bendecido"])
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("amuleto")
    assert texts(dm(w, "J1", "usar amuleto")) == "Ahora no puedes usar Amuleto."
    assert char.inventory == ["amuleto"] and "bendecido" not in char.flags
    char.flags.add("iniciado")
    dm(w, "J1", "usar amuleto")
    assert "bendecido" in char.flags and char.inventory == []


def test_an_item_that_is_not_consumed_stays():
    w = new_world()
    _usable(w, consumed=False, effects={"gold": "+1"})
    char = with_char(w, "J1", location="plaza", gold=0)
    char.inventory.append("amuleto")
    dm(w, "J1", "usar amuleto")
    dm(w, "J1", "usar amuleto")
    assert char.gold == 2 and char.inventory == ["amuleto"]


def test_a_use_that_takes_items_needs_all_of_them():
    """The barter rule holds for a use too: a lamp burns two oils or none."""
    w = new_world()
    _usable(w, "lampara", consumed=False, take_items=["pocion", "pocion"],
            set_flags=["luz"])
    char = with_char(w, "J1", location="plaza")
    char.inventory += ["lampara", "pocion"]
    out = texts(dm(w, "J1", "usar lampara"))
    assert "Te falta: Poción (pocion)." in out
    assert char.inventory == ["lampara", "pocion"] and "luz" not in char.flags
    char.inventory.append("pocion")
    assert "Entregas: Poción (pocion) x2." in texts(dm(w, "J1", "usar lampara"))
    assert char.inventory == ["lampara"] and "luz" in char.flags


def test_a_use_that_costs_gold_is_refused_when_broke():
    w = new_world()
    _usable(w, effects={"gold": "-5"}, set_flags=["pagado"])
    char = with_char(w, "J1", location="plaza", gold=3)
    char.inventory.append("amuleto")
    assert "No te alcanza" in texts(dm(w, "J1", "usar amuleto"))
    assert char.gold == 3 and char.inventory == ["amuleto"] and "pagado" not in char.flags


def test_a_use_announce_is_heard_in_the_room():
    w = new_world()
    _usable(w, announce="Un destello ciega la plaza.")
    with_char(w, "J1", location="plaza").inventory.append("amuleto")
    out = dm(w, "J1", "usar amuleto")
    assert any(r.kind == "channel" and r.target == "plaza" and "destello" in r.text
               for r in out)


def test_an_item_without_a_use_does_nothing():
    w = new_world()
    from mmmrpg.engine.model import Item
    w.campaign.items["trofeo"] = Item(id="trofeo", name="Trofeo")
    with_char(w, "J1", location="plaza").inventory.append("trofeo")
    assert "no tiene un uso directo" in texts(dm(w, "J1", "usar trofeo"))


def test_the_full_health_guard_only_spares_pure_healing():
    """At full health a potion is kept (it would only be wasted); an item
    that heals AND does something else is used all the same."""
    w = new_world()
    _usable(w, effects={"hp": "+3"}, set_flags=["bendecido"])
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("amuleto")
    dm(w, "J1", "usar amuleto")
    assert "bendecido" in char.flags and char.hp == char.max_hp


# --- the `hp` effect ------------------------------------------------------------

def test_hp_out_of_a_fight_never_drops_below_one():
    """Claude's default (revisable): a conversation, a quest or an item used
    in peace wounds at worst to 1 — it never kills."""
    w = new_world()
    _usable(w, "veneno", effects={"hp": "-50"})
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("veneno")
    out = texts(dm(w, "J1", "usar veneno"))
    assert char.hp == 1 and "Tienes 1/20 PV." in out


def test_hp_in_a_fight_can_kill():
    w = new_world()
    _usable(w, "veneno", effects={"hp": "-50"})
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    char.inventory.append("veneno")
    ch(w, "J1", "cripta", "!atacar goblin")
    fight = w.combats["cripta"]
    fight.current = fight.order.index("J1")
    ch(w, "J1", "cripta", "!usar veneno")
    assert char.hp == 0


def test_hp_in_any_grant_is_capped_and_floored():
    """`hp` goes wherever effects go: an option, a quest's [complete], an
    [abandon] — all through engine/grants.py."""
    from mmmrpg.engine import grants
    from mmmrpg.engine.model import InteractionOption
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.hp = 5
    grants.apply(w, char, InteractionOption(text="", effects={"hp": "+100"}))
    assert char.hp == char.max_hp
    grants.apply(w, char, InteractionOption(text="", effects={"hp": "-100"}))
    assert char.hp == 1
    # Raised in the same grant, the new max is what the gain is capped to.
    grants.apply(w, char, InteractionOption(text="", effects={"hp": "+100", "max_hp": "+5"}))
    assert char.hp == char.max_hp == 25


def test_hp_in_a_dialogue_option_reads_as_pv():
    from mmmrpg.engine import interaction
    from mmmrpg.engine.model import InteractionOption
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.hp = 10
    out = interaction.apply_block(w, "J1", char, InteractionOption(
        text="", lore="Te vendan la herida.", effects={"hp": "+4"}))
    assert texts(out) == "Te vendan la herida.  (PV +4)" and char.hp == 14


# --- the adversarial review (2026-09-30) ----------------------------------------

def _my_turn(w, node="J1"):
    """Open a fight in the crypt and hand `node` the turn."""
    ch(w, node, "cripta", "!atacar goblin")
    fight = w.combats["cripta"]
    fight.current = fight.order.index(node)
    return fight


def test_a_use_in_a_fight_is_also_told_privately():
    """The room sees that you used it; only you learn what it said and gave."""
    w = new_world()
    _usable(w, "cofre", lore="Dentro hay algo.", give_items=["pocion"],
            effects={"hp": "+1"})
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    char.inventory.append("cofre")
    _my_turn(w)
    char.hp = 5
    out = ch(w, "J1", "cripta", "!usar cofre")
    assert out[0].kind == "channel" and "usa Cofre" in out[0].text
    private = [r.text for r in out if r.kind == "dm" and r.target == "J1"]
    assert private == ["Usas Cofre (PV +1).  Dentro hay algo.  Recibes: Poción (pocion)."
                       "  Tienes 6/20 PV."]


def test_dying_by_an_item_in_a_fight_is_announced_like_a_kill():
    w = new_world()
    _usable(w, "veneno", effects={"hp": "-50"})
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    char.inventory.append("veneno")
    _my_turn(w)
    out = ch(w, "J1", "cripta", "!usar veneno")
    assert any(r.kind == "channel" and r.text == "Grognak cae." for r in out)
    assert any(r.kind == "dm" and "estás muerto" in r.text for r in out)
    assert "cripta" not in w.combats                   # nobody left standing: it's over


def test_out_of_a_fight_max_hp_never_drops_below_one():
    from mmmrpg.engine import grants
    from mmmrpg.engine.model import InteractionOption
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.max_hp = char.hp = 3
    grants.apply(w, char, InteractionOption(text="", effects={"hp": "-5", "max_hp": "-3"}))
    assert (char.hp, char.max_hp) == (1, 1)
    grants.apply(w, char, InteractionOption(text="", effects={"max_hp": "-50"}))
    assert (char.hp, char.max_hp) == (1, 1)


def test_in_a_fight_a_max_hp_drop_can_kill_but_hp_stays_within_max():
    from mmmrpg.engine import grants
    from mmmrpg.engine.model import InteractionOption
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.max_hp = char.hp = 3
    grants.apply(w, char, InteractionOption(text="", effects={"max_hp": "-10"}), lethal=True)
    assert char.hp == char.max_hp == 0 and not char.alive


def test_the_full_health_guard_ignores_lore_and_announce():
    """Words are flavour: a potion that only heals is kept at full health
    even when it says something as it is drunk."""
    w = new_world()
    _usable(w, effects={"hp": "+3"}, lore="Sabe a menta.", announce="Alguien bebe.")
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("amuleto")
    assert texts(dm(w, "J1", "usar amuleto")) == "Ya estás al máximo de PV; guardas Amuleto."
    assert char.inventory == ["amuleto"]


def test_a_use_can_raise_an_adventure_flag():
    w = new_world()
    _usable(w, set_adventure_flags=["altar_encendido"])
    char = with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    char.inventory.append("amuleto")
    dm(w, "J1", "usar amuleto")
    assert "altar_encendido" in w.running["cripta_del_goblin"].flags


def test_a_use_tells_what_you_hand_over_before_what_you_receive():
    """The same order as a dialogue's narration: «Entregas», then «Recibes»."""
    w = new_world()
    _usable(w, take_items=["pocion"], give_items=["espada_corta"])
    char = with_char(w, "J1", location="plaza")
    char.inventory += ["amuleto", "pocion"]
    out = texts(dm(w, "J1", "usar amuleto"))
    assert out == ("Usas Amuleto.  Entregas: Poción (pocion).  "
                   "Recibes: Espada corta (espada_corta).")


def test_a_use_that_takes_what_you_wear_says_so():
    w = new_world()
    _usable(w, take_items=["espada_corta"], lore="La forja se la traga.")
    char = with_char(w, "J1", location="plaza")
    char.inventory += ["amuleto", "espada_corta"]
    dm(w, "J1", "equipar espada")
    out = texts(dm(w, "J1", "usar amuleto"))
    assert "Ya no usas: Espada corta (espada_corta)." in out and char.equipped == {}
