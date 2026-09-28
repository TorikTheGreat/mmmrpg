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
