"""Every option of every conversation, walked (see tools/content_explorer.py).

Marco, 2026-09-25: «revisa todas las posibles opciones que los personajes
pueden tomar, cada camino y cada diálogo». This keeps that true for whatever
content comes next — the alpha campaign included.
"""

from mmmrpg.engine import conditions
from tools import content_explorer as ce


def test_every_option_of_every_conversation_is_walked_cleanly():
    report = ce.explore_all()
    assert report.issues == []
    assert report.total and report.total <= report.exercised


def test_the_explorer_notices_a_broken_answer(monkeypatch):
    """The explorer must be able to fail: plant a character the radios can't
    show in one answer and it has to be reported."""
    real = ce.new_world

    def planted(**kw):
        w = real(**kw)
        w.npcs["borin"].dialogue.steps["mostrador"].options[0].lore = "Borin — sin tilde"
        return w
    monkeypatch.setattr(ce, "new_world", planted)
    report = ce.Report()
    ce.explore_world_npcs(report)
    assert any("non-Latin-1" in issue and "borin" in issue for issue in report.issues)


def test_the_explorer_notices_an_option_nobody_can_see(monkeypatch):
    real = ce.new_world

    def planted(**kw):
        w = real(**kw)
        opt = w.npcs["tabernero"].dialogue.steps["saludo"].options[0]
        opt.conditions = ["flag.x", "not.flag.x"]           # a contradiction
        return w
    monkeypatch.setattr(ce, "new_world", planted)
    report = ce.explore_all()
    assert any("no profile ever saw it" in issue and "tabernero" in issue
               for issue in report.issues)


def test_the_explorer_can_make_every_condition_verb_true():
    """A verb the explorer can't set up would leave every option it gates
    unexplored — and reported as unseeable, with no hint why."""
    assert set(ce.MAKE_TRUE) == set(conditions.VERBS)


def test_the_explorer_walks_a_trade_both_ways(monkeypatch):
    """An option that takes items is answered carrying them (the trade must
    go through cleanly) and again without (refused, still talking) — a
    trade whose success message the radios can't show is caught."""
    real = ce.new_world

    def planted(**kw):
        w = real(**kw)
        opt = w.npcs["tabernero"].dialogue.steps["saludo"].options[0]
        opt.take_items = ["pocion", "pocion"]
        opt.lore = "Trato — hecho"                             # only said on success
        return w
    monkeypatch.setattr(ce, "new_world", planted)
    report = ce.Report()
    ce.explore_world_npcs(report)
    assert any("tabernero" in issue and "non-Latin-1" in issue for issue in report.issues)
    assert not any("refused trade ended" in issue for issue in report.issues)


def test_the_explorer_uses_every_item_and_trades_every_shop_line(monkeypatch):
    """Review 2026-09-30: items and shops are walked too — a use whose
    message the radios can't show, and a shop line that crashes, are caught."""
    real = ce.new_world

    def planted(**kw):
        w = real(**kw)
        w.campaign.items["pocion"].use.lore = "Sabe a menta — y a promesas"
        w.campaign.items["espada_corta"].name = "Espada “corta”"
        return w
    monkeypatch.setattr(ce, "new_world", planted)
    report = ce.Report()
    ce.explore_items(report)
    ce.explore_shops(report)
    assert any("item 'pocion' usar" in i and "non-Latin-1" in i for i in report.issues)
    assert any("shop 'tienda_de_borin' comprar espada_corta" in i and "non-Latin-1" in i
               for i in report.issues)
    assert ("item 'pocion'", "use", 0) in report.total
    assert {("shop 'tienda_de_borin'", side, i) for side, i in
            (("sells", 0), ("sells", 1), ("buys", 0))} <= report.total
