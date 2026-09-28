"""What a player reads when they look: `mirar`, `estado`, `inventario`,
`misiones` — where you are, who is here, where you can go, what you carry."""

from helpers import dm, enter_adventure, new_world, texts, with_char


def test_quests_shows_active_and_done_separately():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar pregonera")
    dm(w, "J1", "1")
    char.quests["primeros_pasos"].done = True
    assert "primeros pasos" not in texts(dm(w, "J1", "misiones")).lower()
    assert "primeros pasos" in texts(dm(w, "J1", "misiones cumplidas")).lower()


def test_status_says_where_you_are():
    w = new_world()
    with_char(w, "J1", location="tienda")
    assert "en Tienda de Borin" in texts(dm(w, "J1", "estado"))


def test_look_shows_exits_and_creatures():
    """Playtest 2026-09-24: arriving at the bodega showed two descriptions and
    no way forward; `mirar` said «Estás solo aquí» with a bandit in the room."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    text = texts(dm(w, "J1", "mirar"))
    assert "Hay aquí: Goblin" in text
    assert "puedes ir a" in text.lower()


def test_look_says_other_players_not_alone():
    """Playtest 2026-09-25: «Estás solo aquí» with Mira standing right there."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    out = texts(dm(w, "J1", "mirar"))
    assert "No hay otros jugadores aquí." in out and "Mira" in out
    with_char(w, "J2", name="Bruno", location="plaza")
    assert "Otros jugadores aquí: Bruno." in texts(dm(w, "J1", "mirar"))


def test_items_always_show_the_id_to_type():
    """Playtest 2026-09-25: the shop showed «(espada_corta)», the inventory
    and rewards did not — every place an item is shown now says it."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.inventory += ["pocion", "pocion", "espada_corta"]
    out = texts(dm(w, "J1", "inventario"))
    assert "Poción (pocion) x2" in out and "Espada corta (espada_corta)" in out
