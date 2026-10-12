"""Walk EVERY option of every conversation in the content (Marco, 2026-09-25:
«revisa todas las posibles opciones que los personajes pueden tomar, cada
camino y cada diálogo»).

For each conversation — world NPCs, adventure NPCs, parleys, prologues and
origins — the explorer builds character PROFILES from the conditions its
options read (so every gated option gets a character that can see it), then
walks the graph depth-first, answering EVERY visible option on its own copy
of the world. Each answer is checked:
  - it doesn't crash;
  - every packet, as packed for the air, fits the budget and is Latin-1;
  - the conversation either continues on a real step or ends saying «[fin]».
Checks (`check = {...}`) are walked both ways (pass and fail); options that
cost gold are also tried with an empty purse, and options that take items
are answered carrying them (a trade must be makeable) and again without. Finally it reports options no
profile could ever see.

A content-QA tool for authors, not engine code: it drives the game only
through its public entry points (handle_message and the world state), like a
player. Run it on its own (`python tools/content_explorer.py [campaign.toml]`
— the demo by default; exit 1 on any issue, 2 when the campaign doesn't
load); tests/test_content_explorer.py runs it as part of the suite.

Beyond conversations it also uses every usable item of the registry
(carrying it, under the profiles its `use` conditions need — and once
without what it takes) and buys and sells every line of every shop, in
the shop's own room, with the same crash and packet checks.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __name__ == "__main__":        # run on its own: make the repo importable
    sys.path.insert(0, str(ROOT))

import copy
import functools
import pickle
import random
from contextlib import contextmanager
from dataclasses import dataclass, field

from mmmrpg.engine import conditions, interaction, quests, reserved_flags, story, vocab
from mmmrpg.engine.delivery import PACKET_BUDGET, pack
from mmmrpg.engine.dispatch import handle_message
from mmmrpg.engine.errors import ContentError
from mmmrpg.engine.interaction import LEAVE_CHOICE
from mmmrpg.engine.loader import load_content
from mmmrpg.engine.message import Message
from mmmrpg.engine.state import PendingCreation, PendingDialogue, QuestProgress, WorldState, new_character

CAMPAIGN = ROOT / "content" / "demo" / "campaign.toml"     # the default; argv[1] overrides
MAX_DEPTH = 14
MAX_BRANCHES = 4000          # per conversation; hitting it is itself reported
RICH = 200                   # gold for "can afford anything" profiles


@functools.cache
def _campaign_bytes(path: Path) -> bytes:
    """The campaign, loaded ONCE per run and kept pickled: a run starts
    hundreds of worlds, and parsing the TOML for each was most of its time."""
    return pickle.dumps(load_content(path))


def new_world(*, with_origins: bool = False) -> WorldState:
    """A fresh world over its own private copy of the campaign (origins only
    when asked for) — a world may change its content (the explorer's tests
    plant defects in it) without the next one seeing it."""
    content = pickle.loads(_campaign_bytes(CAMPAIGN))
    return content.new_world() if with_origins else content.new_world(origins={})


def _home(world: WorldState) -> str:
    """The campaign's birth room: where a profile with nowhere better to be
    stands (any campaign — not the demo's «plaza»)."""
    return world.spawn_room


def with_char(world: WorldState, node: str, *, location: str, **stats):
    """Put a character in `world` at `location`, with `stats` set."""
    char = new_character("Grognak", world.campaign.character_start, seed=1)
    char.location = location
    for stat, value in stats.items():
        setattr(char, stat, value)
    world.characters[node] = char
    return char


@dataclass
class Report:
    issues: list[str] = field(default_factory=list)
    exercised: set = field(default_factory=set)      # (graph label, step, option index)
    total: set = field(default_factory=set)
    branches: int = 0

    def issue(self, where: str, what: str) -> None:
        self.issues.append(f"{where}: {what}")


# --- conditions -> profiles ----------------------------------------------------

def _atoms(conds):
    """(verb, arg, wanted_truth) for every condition, `not.` unwrapped — read
    by the engine's own grammar (mmmrpg/engine/conditions.py)."""
    for cond in conds:
        negated, verb, arg = conditions.split(cond)
        yield verb, arg, not negated


def _positive(option):
    return {(v, a) for v, a, want in _atoms(option.conditions) if want}


def _negative(option):
    return {(v, a) for v, a, want in _atoms(option.conditions) if not want}


def _profiles(graph, per_step=24):
    """Profiles that can SEE every option: the positive atoms of the option
    itself PLUS those of a path of options leading to its step (to see «Sellar
    la tregua» you first had to be shown «Lo de la tregua»). Paths whose
    atoms contradict (one option needs what another forbids) are dropped.
    Negated atoms are simply left unset."""
    reach = {graph.start: [frozenset()]}
    frontier = [graph.start]
    while frontier:
        sid = frontier.pop()
        for opt in graph.steps[sid].options:
            if not opt.next or opt.next not in graph.steps:
                continue
            for base in reach[sid]:
                if base & _negative(opt):
                    continue
                grown = base | _positive(opt)
                bucket = reach.setdefault(opt.next, [])
                if grown not in bucket and len(bucket) < per_step:
                    bucket.append(grown)
                    frontier.append(opt.next)
    out, seen = [()], {()}
    for sid, bases in reach.items():
        for base in bases:
            for opt in graph.steps[sid].options:
                if base & _negative(opt):
                    continue
                profile = tuple(sorted(base | _positive(opt)))
                if profile not in seen:
                    seen.add(profile)
                    out.append(profile)
    return out


# How to make each verb of the condition grammar true for a character (each
# says whether it could) — one entry per `conditions.VERBS`; a test keeps the
# two in step, so a new verb can't leave its options unexplored.

def _raise_flag(world, char, arg) -> bool:
    char.flags.add(arg)
    return True


def _raise_world_flag(world, char, arg) -> bool:
    world.flags.add(arg)
    return True


def _hold(world, char, arg) -> bool:
    char.inventory.append(arg)
    return True


def _join(world, char, arg) -> bool:
    char.faction = "" if arg == conditions.NO_FACTION else arg
    return True


def _finish_quest(world, char, arg) -> bool:
    char.quests[arg] = QuestProgress(objective=0, done=True)
    return True


def _earn_milestones(world, char, arg) -> bool:
    threshold = conditions.milestone_threshold(arg)
    if threshold is None:
        return False                     # malformed: nothing makes it true
    category, count = threshold
    for i in range(count):
        char.flags.add(f"{reserved_flags.MILESTONE}{category}.explorer{i}")
    return True


def _stand_settlement(world, char, arg) -> bool:
    # A profile only needs the town to stand; the chain that founds it in
    # play is explored on its own (the founding option).
    if arg not in world.founded:
        world.founded.append(arg)
    return True


MAKE_TRUE = {
    "flag": _raise_flag,
    "world": _raise_world_flag,
    "has": _hold,
    "faction": _join,
    "quest": _finish_quest,
    reserved_flags.MILESTONES: _earn_milestones,
    "settlement": _stand_settlement,
}


def _apply_profile(world, node, char, profile) -> bool:
    """Make the profile's atoms true; False if one can't be made so here."""
    for verb, arg in profile:
        make_true = MAKE_TRUE.get(verb)
        if make_true is None or not make_true(world, char, arg):
            return False
    return True


# --- running one answer on its own copy -------------------------------------------

def _copy_world(world):
    """Deep-copy the live state only; content (immutable at runtime) is shared."""
    memo = {id(world.campaign): world.campaign, id(world.adventures): world.adventures,
            id(world.bestiary): world.bestiary, id(world.npcs): world.npcs,
            id(world.origins): world.origins, id(world.quests): world.quests,
            id(world.factions): world.factions}
    return copy.deepcopy(world, memo)


@contextmanager
def _rolls(value):
    original = random.Random.randint
    random.Random.randint = lambda self, a, b: value
    try:
        yield
    finally:
        random.Random.randint = original


def _answer(world, node, text, *, channel=None):
    if channel and not text.startswith("!"):
        text = f"!{text}"                            # on a channel, answers are «!n»
    msg = (Message(node, "channel", channel, None, text) if channel
           else Message(node, "dm", None, "DM", text))
    return pack(world, handle_message(world, msg, 0.0))


def _check_packets(report, where, packets):
    for r in packets:
        size = len(r.text.encode("utf-8"))
        if size > PACKET_BUDGET:
            report.issue(where, f"packet of {size} bytes: {r.text[:60]!r}")
        bad = {c for c in r.text if ord(c) > 0xFF}
        if bad:
            report.issue(where, f"non-Latin-1 {''.join(sorted(bad))!r}")


# --- walking a conversation ----------------------------------------------------------

def _state_key(world, node):
    char = world.characters.get(node)
    pending = world.pending.get(node)
    step = getattr(pending, "step", None)
    return (type(pending).__name__, step, getattr(pending, "stage", None),
            frozenset(char.flags) if char else None, frozenset(world.flags),
            char.faction if char else None, tuple(sorted(char.inventory)) if char else None)


def _walk(report, label, world, node, *, channel=None, depth=0, seen=None):
    """Answer every visible option of the open question, each on its own copy."""
    seen = set() if seen is None else seen
    pending = world.pending.get(node)
    if not isinstance(pending, (PendingDialogue, PendingCreation)) or depth > MAX_DEPTH:
        return
    key = _state_key(world, node)
    if key in seen:
        return
    seen.add(key)
    if report.branches >= MAX_BRANCHES:
        report.issue(label, f"stopped after {MAX_BRANCHES} branches")
        return

    if isinstance(pending, PendingCreation):
        options = _creation_choices(world, pending)
    else:
        step = interaction.current_step(world, pending)
        if step is None:
            report.issue(label, f"pending on unknown step {pending.step!r}")
            return
        options = [(n, (label, step.id, i), step.options[i])
                   for n, i in enumerate(pending.shown, start=1)]
        _leave_once(report, label, world, node, channel, step.id)

    for number, key_, option in options:
        variants = [None]
        if option is not None and option.check_you:
            variants = [1, 100]                      # pass, then fail
        for roll in variants:
            w2 = _copy_world(world)
            if option is not None and option.take_items:
                _carry(w2.characters.get(node), option.take_items)
            report.branches += 1
            where = f"{label} [{key_[1]}] option {number}" + (
                f" (roll {roll})" if roll else "")
            try:
                if roll:
                    with _rolls(roll):
                        packets = _answer(w2, node, str(number), channel=channel)
                else:
                    packets = _answer(w2, node, str(number), channel=channel)
            except Exception as e:                   # noqa: BLE001 — that's the finding
                report.issue(where, f"CRASH {type(e).__name__}: {e}")
                continue
            if key_ is not None:
                report.exercised.add(key_)
            _check_packets(report, where, packets)
            after = w2.pending.get(node)
            if not isinstance(after, (PendingDialogue, PendingCreation)) \
                    and isinstance(pending, PendingDialogue) \
                    and not any(vocab.END_MARK in r.text for r in packets):
                report.issue(where, "the conversation ended without «[fin]»")
            _walk(report, label, w2, node, channel=channel, depth=depth + 1, seen=seen)
        if option is not None and _costs_gold(option):
            _broke(report, label, world, node, number, channel)
        if option is not None and option.take_items:
            _empty_handed(report, label, world, node, number, channel, option.take_items)


def _leave_once(report, label, world, node, channel, step_id):
    w2 = _copy_world(world)
    try:
        packets = _answer(w2, node, str(LEAVE_CHOICE), channel=channel)
    except Exception as e:                           # noqa: BLE001
        report.issue(f"{label} [{step_id}] «{LEAVE_CHOICE}»", f"CRASH {type(e).__name__}: {e}")
        return
    _check_packets(report, f"{label} [{step_id}] «{LEAVE_CHOICE}»", packets)
    if node in w2.pending and isinstance(w2.pending[node], PendingDialogue):
        report.issue(f"{label} [{step_id}] «{LEAVE_CHOICE}»", "leaving did not end the talk")


def _costs_gold(option):
    gold = option.effects.get("gold", "")
    return isinstance(gold, str) and gold.strip().startswith("-")


def _broke(report, label, world, node, number, channel):
    """The same answer with an empty purse: refused politely, still talking."""
    w2 = _copy_world(world)
    w2.characters[node].gold = 0
    where = f"{label} option {number} (no gold)"
    try:
        _check_packets(report, where, _answer(w2, node, str(number), channel=channel))
    except Exception as e:                           # noqa: BLE001
        report.issue(where, f"CRASH {type(e).__name__}: {e}")


def _carry(char, items):
    """Make `char` carry every copy `items` asks for (a trade's profile: the
    condition grammar can't say "two waters", the option can)."""
    if char is None:
        return
    pack = list(char.inventory)
    for item in items:
        if item in pack:
            pack.remove(item)
        else:
            char.inventory.append(item)


def _empty_handed(report, label, world, node, number, channel, wanted):
    """The same trade without the goods: refused politely, still talking."""
    w2 = _copy_world(world)
    char = w2.characters[node]
    char.inventory = [i for i in char.inventory if i not in wanted]
    where = f"{label} option {number} (without the items)"
    try:
        packets = _answer(w2, node, str(number), channel=channel)
    except Exception as e:                           # noqa: BLE001
        report.issue(where, f"CRASH {type(e).__name__}: {e}")
        return
    _check_packets(report, where, packets)
    if not isinstance(w2.pending.get(node), PendingDialogue):
        report.issue(where, "a refused trade ended the conversation")


def _creation_choices(world, pending):
    if pending.stage == "describe":
        return [("-", ("creation", "describe", 0), None)]
    if pending.stage == "choose_origin":
        return [(n, ("creation", "origin", n), None)
                for n in range(1, len(world.origins) + 1)]
    origin = world.origins[pending.origin]
    step = origin.graph.steps[pending.step]
    return [(n, (f"origin '{origin.id}'", step.id, i), step.options[i])
            for n, i in enumerate(pending.shown, start=1)]


# --- the sources of conversation ---------------------------------------------------------

def _count_options(report, label, graph):
    for step in graph.steps.values():
        for i in range(len(step.options)):
            report.total.add((label, step.id, i))


def explore_world_npcs(report):
    world0 = new_world()
    for placement in world0.campaign.npcs:
        npc = world0.npcs[placement.npc]
        label = f"npc '{npc.id}'"
        _count_options(report, label, npc.dialogue)
        for profile in _profiles(npc.dialogue):
            w = new_world()
            char = with_char(w, "J1", location=placement.location, gold=RICH)
            if not _apply_profile(w, "J1", char, profile):
                continue
            _answer(w, "J1", f"hablar {npc.id}")
            _walk(report, label, w, "J1")


def _where_placed(world, *, npc=None, monster=None):
    """(adventure id, chapter id, room) for every chapter placing it."""
    for aid, adv in world.adventures.items():
        for cid, ch in adv.chapters.items():
            if npc:
                for p in ch.npcs:
                    if p.npc == npc:
                        yield aid, cid, p.location
            if monster:
                for e in ch.encounters:
                    if e.monster == monster:
                        yield aid, cid, e.location


def _inside(world, node, aid, cid, room, **stats):
    char = with_char(world, node, location=_home(world), gold=RICH, **stats)
    world.admit(node, aid, force=True)
    inst = world.running[aid]
    if inst.current_chapter != cid:
        story._enter_chapter(world, inst, cid)
    char.location = room
    return char


def explore_adventure_npcs(report):
    world0 = new_world()
    npc_ids = {p.npc for adv in world0.adventures.values()
               for ch in adv.chapters.values() for p in ch.npcs}
    for npc_id in sorted(npc_ids):
        npc = world0.npcs[npc_id]
        label = f"npc '{npc_id}'"
        _count_options(report, label, npc.dialogue)
        for aid, cid, room in _where_placed(world0, npc=npc_id):
            for profile in _profiles(npc.dialogue):
                w = new_world()
                char = _inside(w, "J1", aid, cid, room)
                if not _apply_profile(w, "J1", char, profile):
                    continue
                _answer(w, "J1", f"hablar {npc_id}")
                _walk(report, label, w, "J1")
            # the public scene: two players, the decision each way
            for profile in _profiles(npc.dialogue):
                w = new_world()
                for n in ("J1", "J2"):
                    char = _inside(w, n, aid, cid, room)
                    _apply_profile(w, n, char, profile)
                _answer(w, "J1", f"!hablar {npc_id}", channel=room)
                _walk(report, f"{label} (scene)", w, "J1", channel=room)
                if isinstance(w.pending.get("J2"), PendingDialogue):
                    _walk(report, f"{label} (scene, 2nd player)", w, "J2")


def explore_parleys(report):
    world0 = new_world()
    for aid, adv in world0.adventures.items():
        for mid, graph in adv.parleys.items():
            label = f"parley '{aid}/{mid}'"
            _count_options(report, label, graph)
            for _, cid, room in _where_placed(world0, monster=mid):
                if _ != aid:
                    continue
                for profile in _profiles(graph):
                    w = new_world()
                    char = _inside(w, "J1", aid, cid, room)
                    if not _apply_profile(w, "J1", char, profile):
                        continue
                    _answer(w, "J1", f"hablar {mid}")
                    _walk(report, label, w, "J1")


def explore_prologues(report):
    world0 = new_world()
    for aid, adv in world0.adventures.items():
        if adv.prologue is None:
            continue
        label = f"prologue '{aid}'"
        _count_options(report, label, adv.prologue)
        for profile in _profiles(adv.prologue):
            w = new_world()
            char = with_char(w, "J1", location=_home(w), gold=RICH)
            hook = [(v, a) for v, a, want in _atoms(adv.entry) if want]
            if not _apply_profile(w, "J1", char, tuple(hook) + tuple(profile)):
                continue
            interaction.start_prologue(w, "J1", char, aid)
            _walk(report, label, w, "J1")


def explore_origins(report):
    w = new_world(with_origins=True)
    for oid, origin in w.origins.items():
        _count_options(report, f"origin '{oid}'", origin.graph)
    _answer(w, "J1", "crear Explora")
    _walk(report, "creation", w, "J1")


def explore_chapter_paths(report):
    """Every chapter edge of every adventure, taken with two members inside:
    the transition (and a terminal chapter's homecoming) must not crash and
    its news must fit the air."""
    world0 = new_world()
    for aid, adv in world0.adventures.items():
        for cid, ch in adv.chapters.items():
            if ch.terminal:
                continue
            for k, edge in enumerate(ch.paths):
                where = f"adventure '{aid}' [{cid}] path {k + 1} -> {edge.to}"
                report.total.add((f"adventure '{aid}'", cid, f"path{k}"))
                w = new_world()
                for n in ("J1", "J2"):
                    _inside(w, n, aid, cid, ch.locations[0] if ch.locations else _home(w))
                inst = w.running[aid]
                for verb, arg, want in _atoms(edge.conditions):
                    if want and verb == "flag":
                        inst.flags.add(arg)
                    elif want and verb == "world":
                        w.flags.add(arg)
                try:
                    packets = pack(w, story.advance_story(w))
                except Exception as e:                   # noqa: BLE001
                    report.issue(where, f"CRASH {type(e).__name__}: {e}")
                    continue
                report.exercised.add((f"adventure '{aid}'", cid, f"path{k}"))
                _check_packets(report, where, packets)
                moved = aid not in w.running or w.running[aid].current_chapter != cid
                if not moved:
                    report.issue(where, "its conditions held but the chapter didn't change")


def explore_quests(report):
    """Every objective of every quest, completed in order by a holder: the
    advance/complete messages must not crash and must fit the air."""
    world0 = new_world()
    for qid, quest in world0.quests.items():
        w = new_world()
        char = with_char(w, "J1", location=_home(w), gold=RICH)
        packets = pack(w, quests.grant(w, "J1", char, qid))
        _check_packets(report, f"quest '{qid}' start", packets)
        for k, objective in enumerate(quest.objectives):
            where = f"quest '{qid}' objective {k + 1} ({objective.id})"
            report.total.add((f"quest '{qid}'", objective.id, k))
            profile = tuple((v, a) for v, a, want in _atoms(objective.done_when) if want)
            if not _apply_profile(w, "J1", char, profile):
                report.issue(where, "its done_when can't be set up by the explorer")
                continue
            try:
                packets = pack(w, quests.advance(w))
            except Exception as e:                       # noqa: BLE001
                report.issue(where, f"CRASH {type(e).__name__}: {e}")
                continue
            report.exercised.add((f"quest '{qid}'", objective.id, k))
            _check_packets(report, where, packets)
        if not char.quests.get(qid) or not char.quests[qid].done:
            report.issue(f"quest '{qid}'", "all objectives met, but it never completed")


def _try(report, where, world, node, text, *, expect: str = ""):
    """One command on `world`, checked like an answer: no crash, packets that
    fit and are Latin-1 — and, when `expect` is given, a reply saying it.
    Returns whether it ran cleanly."""
    try:
        packets = _answer(world, node, text)
    except Exception as e:                           # noqa: BLE001 — that's the finding
        report.issue(where, f"CRASH {type(e).__name__}: {e}")
        return False
    _check_packets(report, where, packets)
    said = "\n".join(r.text for r in packets)
    if expect and expect not in said:
        report.issue(where, f"expected «{expect}», got {said[:80]!r}")
        return False
    return True


def explore_items(report):
    """`usar` on every usable item, carried by a character its `use`
    conditions let use it (wounded, so a healing item isn't refused at full
    health) — and, when the use takes items, once without them (refused
    politely, the item kept)."""
    world0 = new_world()
    for iid, item in world0.campaign.items.items():
        if item.use is None:
            continue
        key = (f"item '{iid}'", "use", 0)
        report.total.add(key)
        done = vocab.USE_DONE.split("{item}")[0] + item.name
        for profile in _profiles_of(item.use.conditions):
            w = new_world()
            char = with_char(w, "J1", location=_home(w), gold=RICH, hp=1)
            if not _apply_profile(w, "J1", char, profile):
                continue
            _carry(char, [iid] + item.use.take_items)
            report.branches += 1
            if _try(report, f"item '{iid}' usar", w, "J1", f"usar {iid}", expect=done):
                report.exercised.add(key)
            if item.use.take_items:
                w = new_world()
                char = with_char(w, "J1", location=_home(w), gold=RICH, hp=1)
                _apply_profile(w, "J1", char, profile)
                char.inventory.append(iid)
                _try(report, f"item '{iid}' usar (without what it takes)", w, "J1",
                     f"usar {iid}")
                if iid not in char.inventory:
                    report.issue(f"item '{iid}' usar (without what it takes)",
                                 "spent although the use was refused")


def _profiles_of(conds):
    """The profiles a flat condition list needs: just its positive atoms."""
    return [tuple(sorted({(v, a) for v, a, want in _atoms(conds) if want}))]


def _stand_in_shop(world, node, room):
    """A rich character standing in `room` — a world room, a settlement (made
    to stand), or an adventure's room (admitted to a chapter that has it).
    None when no chapter of any adventure has the room."""
    if room in world.campaign.world.locations:
        return with_char(world, node, location=room, gold=RICH)
    if room in world.campaign.settlements:
        char = with_char(world, node, location=_home(world), gold=RICH)
        _stand_settlement(world, char, room)
        char.location = room
        return char
    for aid, adv in world.adventures.items():
        for cid, ch in adv.chapters.items():
            if room in ch.locations:
                return _inside(world, node, aid, cid, room)
    return None


def explore_shops(report):
    """`comprar` every line a shop sells and `vender` every line it buys,
    standing in its room: the trade must go through and fit the air."""
    world0 = new_world()
    for sid, shop in world0.campaign.shops.items():
        lines = [("sells", i, o) for i, o in enumerate(shop.sells)]
        lines += [("buys", i, o) for i, o in enumerate(shop.buys)]
        for side, i, offer in lines:
            key = (f"shop '{sid}'", side, i)
            report.total.add(key)
            w = new_world()
            char = _stand_in_shop(w, "J1", shop.location)
            if char is None:
                report.issue(f"shop '{sid}'", f"no chapter has its room '{shop.location}'")
                break
            name = w.campaign.items[offer.item].name
            if side == "sells":
                verb, before = "comprar", char.inventory.count(offer.item)
                if offer.stock == 0:      # an empty shelf: refused, still checked
                    _try(report, f"shop '{sid}' comprar {offer.item}", w, "J1",
                         f"comprar {offer.item}")
                    report.exercised.add(key)
                    continue
            else:
                verb, before = "vender", char.gold
                char.inventory.append(offer.item)
            report.branches += 1
            if not _try(report, f"shop '{sid}' {verb} {offer.item}", w, "J1",
                        f"{verb} {offer.item}", expect=name):
                continue
            went_through = (char.inventory.count(offer.item) == before + 1 if side == "sells"
                            else char.gold == before + offer.price)
            if went_through:
                report.exercised.add(key)
            else:
                report.issue(f"shop '{sid}' {verb} {offer.item}", "the trade didn't happen")


def explore_all() -> Report:
    report = Report()
    for explore in (explore_world_npcs, explore_adventure_npcs, explore_parleys,
                    explore_prologues, explore_origins, explore_chapter_paths,
                    explore_quests, explore_items, explore_shops):
        explore(report)
    for key in sorted(report.total - report.exercised):
        report.issue(f"{key[0]} [{key[1]}] option {key[2] + 1}", "no profile ever saw it")
    return report


if __name__ == "__main__":
    if len(sys.argv) > 1:
        CAMPAIGN = Path(sys.argv[1]).resolve()
    try:
        _campaign_bytes(CAMPAIGN)
    except ContentError as e:
        print(f"the campaign doesn't load: {e}")
        sys.exit(2)
    r = explore_all()
    print(f"options: {len(r.exercised & r.total)}/{len(r.total)} exercised; "
          f"{r.branches} branches; {len(r.issues)} issues")
    for line in r.issues:
        print(" -", line)
    sys.exit(1 if r.issues else 0)
