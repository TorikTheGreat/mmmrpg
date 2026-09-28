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
    assert char.hp == 11                            # heal = 6 in the demo shop
    assert "pocion" not in char.inventory
    assert "recuperas 6 PV" in texts(replies)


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
