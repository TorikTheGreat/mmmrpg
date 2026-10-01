"""Every content check refuses what it guards (coverage + mutmut, 2026-09-24).

The loader's checks are what stand between a campaign designer's typo and a
game that breaks mid-session; a check no test trips could be deleted without
anyone noticing. One healthy content load, then one mistake at a time.
"""

import pytest

from mmmrpg.engine import loader
from mmmrpg.engine.errors import ContentError
from mmmrpg.engine.loader.adventures import _validate_adventure
from mmmrpg.engine.loader.campaign import _validate_campaign
from mmmrpg.engine.loader.interactions import _validate_interaction
from mmmrpg.engine.model import (
    Edge, Encounter, Interaction, InteractionOption, InteractionStep, NpcPlacement, Raid,
)
from helpers import load_all


# --- interaction graphs -------------------------------------------------------

def _graph(**steps):
    return Interaction(start="a", steps={sid: InteractionStep(id=sid, prompt="?", options=opts)
                                         for sid, opts in steps.items()})


def _opt(**kw):
    return InteractionOption(text="x", **kw)


GRAPHS = [
    ("start missing", Interaction(start="nada", steps={"a": InteractionStep(
        id="a", prompt="?", options=[_opt()])}), "start"),
    ("step without options", _graph(a=[]), "no options"),
    ("next to nowhere", _graph(a=[_opt(next="b")]), "does not exist"),
    ("next and an ending", _graph(a=[_opt(next="a", enter="x")]), "continue or end"),
    ("enter and prologue", _graph(a=[_opt(enter="x", prologue="y")]), "pick one"),
    ("prologue with rewards", _graph(a=[_opt(prologue="y", give_items=["pocion"])]),
     "cannot carry"),
    ("at without enter", _graph(a=[_opt(at="patio")]), "without `enter`"),
    ("bad effect", _graph(a=[_opt(effects={"fuerza": "+1"})]), "unknown stat"),
    ("unreachable step", _graph(a=[_opt()], b=[_opt()]), "unreachable"),
    ("no way out", _graph(a=[_opt(next="a")]), "no reachable ending"),
]


@pytest.mark.parametrize("what, graph, match", GRAPHS, ids=[g[0] for g in GRAPHS])
def test_a_broken_dialogue_graph_is_refused(what, graph, match):
    with pytest.raises(ContentError, match=match):
        _validate_interaction(graph, "npc x")


# --- the world -----------------------------------------------------------------

def _campaign_case(mutate):
    campaign, *_ = load_all()
    mutate(campaign)
    return campaign


WORLD = [
    ("no rooms", lambda c: c.world.locations.clear(), "at least one location"),
    ("room not declared", lambda c: c.world.locations.append("nada"), "not in \\[locations\\]"),
    ("spawn elsewhere", lambda c: setattr(c.world, "spawn", "nada"), "spawn"),
    ("shop elsewhere", lambda c: setattr(c.shop, "location", "nada"), "\\[shop\\]"),
    ("npc elsewhere", lambda c: c.npcs.append(NpcPlacement(npc="borin", location="nada")),
     "\\[\\[npcs\\]\\]"),
    ("raid through nowhere", lambda c: c.raids.append(Raid(id="r", description="",
                                                          locations=["nada"])), "passes through"),
    ("raid with no rooms", lambda c: c.raids.append(Raid(id="r", description="")),
     "at least one location"),
    ("settlement in no region", lambda c: setattr(next(iter(c.settlements.values())),
                                                  "region", "nada"), "region"),
    ("settlement named like a room", lambda c: c.settlements.update(
        plaza=next(iter(c.settlements.values()))), "collides"),
]


@pytest.mark.parametrize("what, mutate, match", WORLD, ids=[w[0] for w in WORLD])
def test_a_broken_world_is_refused(what, mutate, match):
    campaign = _campaign_case(mutate)
    with pytest.raises(ContentError, match=match):
        _validate_campaign(campaign, "campaign.toml")


# --- adventures ----------------------------------------------------------------

def _bodega(adventures):
    return adventures["la_bodega_del_cuervo"]


def _patio(a):
    return a.chapters["el_patio"]


ADVENTURES = [
    ("start is no chapter", lambda a: setattr(a, "start_chapter", "nada"), "start_chapter"),
    ("path to nowhere", lambda a: _patio(a).paths.append(Edge(to="nada")), "path points"),
    ("room not declared", lambda a: _patio(a).locations.append("nada"), "not in \\[locations\\]"),
    ("creature placed twice", lambda a: _patio(a).encounters.append(
        Encounter(monster="bandido", location="patio")), "twice"),
    ("unknown creature", lambda a: _patio(a).encounters.append(
        Encounter(monster="dragon", location="patio")), "unknown monster"),
    ("creature in an inactive room", lambda a: setattr(_patio(a).encounters[0], "location",
                                                       "guarida"), "not active"),
    ("npc in an inactive room", lambda a: _patio(a).npcs.append(
        NpcPlacement(npc="borin", location="guarida")), "not active"),
    ("chapter with no room", lambda a: _patio(a).locations.clear() or _patio(a).encounters.clear(),
     "nowhere to stand"),
    ("no hook", lambda a: a.entry.clear(), "entry"),
    ("terminal start", lambda a: setattr(_patio(a), "terminal", True), "terminal"),
    ("unreachable chapter", lambda a: [c.paths.clear() for c in a.chapters.values()],
     "unreachable"),
]


@pytest.mark.parametrize("what, mutate, match", ADVENTURES, ids=[a[0] for a in ADVENTURES])
def test_a_broken_adventure_is_refused(what, mutate, match):
    _, adventures, bestiary, *_ = load_all()
    a = _bodega(adventures)
    mutate(a)
    with pytest.raises(ContentError, match=match):
        _validate_adventure(a, "bodega.toml", bestiary)


# --- across bundles --------------------------------------------------------------

def _first_option(npcs):
    """A plain ending option (no `next`, no door) to break: Roque's round."""
    return next(o for o in npcs["tabernero"].dialogue.steps["saludo"].options
                if o.next is None and not (o.enter or o.prologue))


CROSS = [
    ("unknown npc in a chapter", lambda c, a, n, q, f: _patio(_bodega(a)).npcs.append(
        NpcPlacement(npc="nadie", location="patio")), "unknown npc"),
    ("encounter stance for unknown faction", lambda c, a, n, q, f: _patio(_bodega(a))
     .encounters[0].factions.update(nadie=None), "unknown faction"),
    ("unknown npc in the world", lambda c, a, n, q, f: c.npcs.append(
        NpcPlacement(npc="nadie", location="plaza")), "unknown npc"),
    ("raid stance for unknown faction", lambda c, a, n, q, f: c.raids.append(Raid(
        id="r", description="", locations=["plaza"], factions={"nadie": None})),
     "unknown faction"),
    ("gives unknown quest", lambda c, a, n, q, f: setattr(_first_option(n), "give_quest",
                                                          "nada"), "unknown quest"),
    ("joins unknown faction", lambda c, a, n, q, f: setattr(_first_option(n), "join_faction",
                                                            "nada"), "unknown faction"),
    ("unknown keyed channel", lambda c, a, n, q, f: setattr(_first_option(n), "give_channel",
                                                            "nada"), "keyed channel"),
    ("move_to and next", lambda c, a, n, q, f: setattr(
        n["borin"].dialogue.steps["mostrador"].options[0], "move_to", "plaza"), "move_to"),
    ("move_to nowhere", lambda c, a, n, q, f: setattr(_first_option(n), "move_to", "nada"),
     "unknown room"),
    ("founds unknown settlement", lambda c, a, n, q, f: setattr(
        _first_option(n), "found_settlement", "nada"), "unknown settlement"),
    ("gives unknown item", lambda c, a, n, q, f: _first_option(n).give_items.append("nada"),
     "unknown item"),
    ("ending to unknown adventure", lambda c, a, n, q, f: setattr(_first_option(n), "enter",
                                                                  "nada"), "unknown adventure"),
    ("quest rewards unknown item", lambda c, a, n, q, f: next(iter(q.values()))
     .complete.give_items.append("nada"), "unknown item"),
    ("quest founds unknown settlement", lambda c, a, n, q, f: setattr(
        next(iter(q.values())).complete, "found_settlement", "nada"), "unknown settlement"),
    ("settlement of unknown faction", lambda c, a, n, q, f: setattr(
        next(iter(c.settlements.values())), "faction", "nada"), "unknown faction"),
    ("settlement named like an adventure room", lambda c, a, n, q, f: c.settlements.update(
        patio=next(iter(c.settlements.values()))), "collides"),
]


@pytest.mark.parametrize("what, mutate, match", CROSS, ids=[c[0] for c in CROSS])
def test_a_broken_reference_across_bundles_is_refused(what, mutate, match):
    campaign, adventures, _, npcs, quests, factions = load_all()
    mutate(campaign, adventures, npcs, quests, factions)
    with pytest.raises(ContentError, match=match):
        loader.validate_content(loader.Content(campaign, adventures=adventures,
                                               npcs=npcs, quests=quests, factions=factions))


# --- list fields: a forgotten pair of brackets fails loudly ---------------

@pytest.mark.parametrize("old, new", [
    ('conditions = ["flag.goblin_muerto"]', 'conditions = "flag.goblin_muerto"'),
    ('locations = ["cripta", "tunel"]', 'locations = "cripta"'),
])
def test_a_bare_string_in_an_adventure_list_field_is_refused(tmp_path, old, new):
    """`conditions = "flag.x"` on a chapter edge used to become one condition
    per character — each an unknown verb, the edge silently dead."""
    import shutil
    from pathlib import Path
    root = tmp_path / "c"
    shutil.copytree(Path(__file__).resolve().parent.parent / "content" / "demo", root)
    adventure = root / "adventures" / "cripta_del_goblin.toml"
    text = adventure.read_text(encoding="utf-8")
    assert old in text
    adventure.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ContentError, match="must be a list"):
        loader.load_content(root / "campaign.toml")


def test_a_quest_and_an_adventure_cannot_share_an_id():
    """Both leave `abandoned.<id>` when walked out of: one id, two meanings."""
    campaign, adventures, _, npcs, quests, factions = load_all()
    quests = dict(quests)
    quests["cripta_del_goblin"] = next(iter(quests.values()))
    with pytest.raises(ContentError, match="share an id"):
        loader.validate_content(loader.Content(campaign, adventures=adventures,
                                               npcs=npcs, quests=quests, factions=factions))


def test_a_world_with_more_rooms_than_channels_is_refused(tmp_path):
    """The host used to drop the fourth room silently; now the loader says so."""
    import shutil
    from pathlib import Path
    root = tmp_path / "c"
    shutil.copytree(Path(__file__).resolve().parent.parent / "content" / "demo", root)
    path = root / "campaign.toml"
    text = path.read_text(encoding="utf-8")
    old = 'locations = ["plaza", "tienda", "taberna"]'
    assert old in text
    path.write_text(text.replace(old, 'locations = ["plaza", "tienda", "taberna", "muelle"]'),
                    encoding="utf-8")
    with pytest.raises(ContentError, match="channels"):
        loader.load_campaign(path)
