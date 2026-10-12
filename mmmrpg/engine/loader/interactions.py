"""The interaction graph: steps with a prompt and numbered options — one shape
for origins, adventure prologues, NPC dialogue and creature parleys — plus the
option-vocabulary blocks outside a dialogue (`[abandon]`, a quest's
`[complete]`). Every file kind that carries a graph parses it here; the
cross-file references its options make (a quest, a room, an adventure) are
checked by validate.py."""

from __future__ import annotations

from .. import vocab
from ..errors import ContentError
from ..interaction import LEAVE_CHOICE, MAX_OPTIONS
from ..model import (
    CREATURE_CHECK_STATS, CREATURE_OUTCOMES, PLAYER_CHECK_STATS, Interaction,
    InteractionOption, InteractionStep,
)

from .fields import _check_effects, _reachable, _require, _str_list


def _all_interactions(npcs, origins, adventures) -> list:
    """Every interaction graph the content declares, labeled for messages —
    the one list validation and hygiene both walk (a new interaction source,
    e.g. the planned tutorial, is added here once)."""
    out = [(f"npc '{nid}'", n.dialogue) for nid, n in npcs.items()]
    out += [(f"origin '{oid}'", o.graph) for oid, o in origins.items()]
    out += [(f"adventure '{aid}' prologue", a.prologue)
            for aid, a in adventures.items() if a.prologue]
    out += [(f"adventure '{aid}' parley '{mid}'", graph)
            for aid, a in adventures.items() for mid, graph in a.parleys.items()]
    return out


# --- The interaction graph (origins, NPCs, prologues, parleys) ---------

def _option_from(opt: dict, ctx: str, *, text_required: bool = True) -> InteractionOption:
    """One option in the shared vocabulary (dialogue options, and blocks that
    speak it: an adventure's `[abandon]`)."""
    return InteractionOption(
        text=_require(opt, "text", f"{ctx} option") if text_required else opt.get("text", ""),
        lore=opt.get("lore", ""),
        effects=dict(opt.get("effects", {})),
        conditions=_str_list(opt, "conditions", ctx),
        set_flags=_str_list(opt, "set_flags", ctx),
        clear_flags=_str_list(opt, "clear_flags", ctx),
        set_world_flags=_str_list(opt, "set_world_flags", ctx),
        give_items=_str_list(opt, "give_items", ctx),
        take_items=_str_list(opt, "take_items", ctx),
        give_quest=opt.get("give_quest", ""),
        give_channel=opt.get("give_channel", ""),
        rotate_channel=opt.get("rotate_channel", ""),
        found_settlement=opt.get("found_settlement", ""),
        join_faction=opt.get("join_faction", ""),
        leave_faction=bool(opt.get("leave_faction", False)),
        announce=opt.get("announce", ""),
        next=opt.get("next"),
        enter=opt.get("enter", ""), at=opt.get("at", ""),
        prologue=opt.get("prologue", ""),
        move_to=str(opt.get("move_to", "")),
        set_adventure_flags=_str_list(opt, "set_adventure_flags", ctx),
        creature=str(opt.get("creature", "")),
        check_you=_check_of(opt, "you", ctx),
        check_vs=_check_of(opt, "vs", ctx),
        fail_lore=str(opt.get("fail_lore", "")),
        fail_next=opt.get("fail_next"),
        fail_creature=str(opt.get("fail_creature", "")),
    )


def _check_of(opt: dict, side: str, ctx: str) -> str:
    """One side of an option's `check = { you = "stealth", vs = "perception" }`."""
    check = opt.get("check")
    if check is None:
        return ""
    if not isinstance(check, dict) or set(check) != {"you", "vs"}:
        raise ContentError(f"{ctx}: `check` is {{ you = <your stat>, vs = <its stat> }}")
    return str(check[side])


def _interaction_from(steps_raw: dict, start: str, ctx: str) -> Interaction:
    """Parse a `[steps.*]` table into an Interaction graph."""
    steps: dict[str, InteractionStep] = {}
    for sid, s in steps_raw.items():
        options = [_option_from(opt, f"{ctx} [steps.{sid}]") for opt in s.get("options", [])]
        steps[sid] = InteractionStep(id=sid, prompt=s.get("prompt", ""), options=options,
                                     decision=bool(s.get("decision", False)),
                                     private_choice=bool(s.get("private_choice", False)))
    return Interaction(start=start, steps=steps)


def _validate_interaction(inter: Interaction, ctx: str, *, parley: bool = False) -> None:
    """Check an interaction graph: the start step exists, every option's `next`
    resolves, effects are well-formed, ending fields are consistent, every step
    is reachable, and at least one *ending* is reachable (a graph with none
    would trap the player in the flow forever)."""
    if inter.start not in inter.steps:
        raise ContentError(
            f"{ctx}: start '{inter.start}' is not a step (available: {sorted(inter.steps)})")

    for sid, st in inter.steps.items():
        if not st.options:
            raise ContentError(f"{ctx} [steps.{sid}]: has no options")
        if len(st.options) > MAX_OPTIONS:
            raise ContentError(f"{ctx} [steps.{sid}]: {len(st.options)} options; at most "
                               f"{MAX_OPTIONS} — «{LEAVE_CHOICE}) {vocab.OPTION_LEAVE}» is the engine's")
        for opt in st.options:
            if opt.next is not None and opt.next not in inter.steps:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option jumps to '{opt.next}', which does not exist")
            if opt.next is not None and (opt.enter or opt.prologue or opt.at):
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option has `next` and an ending "
                    f"(enter/at/prologue) — it must either continue or end")
            if opt.enter and opt.prologue:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option has both `enter` and `prologue`; "
                    f"pick one ending")
            if opt.prologue and (opt.give_items or opt.take_items or opt.effects):
                # Chaining only *starts* the prologue — entry is not assured
                # (the player may walk out and re-chain), so a grant here would
                # be collectible again and again, and a payment taken for a
                # door that may never open. `enter` endings are safe: the
                # engine pays and grants only once the player is through.
                raise ContentError(
                    f"{ctx} [steps.{sid}]: a `prologue` option cannot carry "
                    f"give_items/take_items/effects — put them inside the "
                    f"prologue, on its `enter` endings")
            if opt.at and not opt.enter:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option has `at` without `enter` — "
                    f"`at` chooses the room of the adventure being entered")
            _check_effects(opt.effects, f"{ctx} [steps.{sid}]")
            _validate_parley_fields(opt, f"{ctx} [steps.{sid}]", inter, parley)

    reachable = _reachable(
        inter.start, lambda n: [s for o in inter.steps[n].options
                                for s in (o.next, o.fail_next) if s])
    orphans = sorted(set(inter.steps) - reachable)
    if orphans:
        raise ContentError(f"{ctx}: steps unreachable from '{inter.start}': {orphans}")
    if not any(o.next is None for sid in reachable for o in inter.steps[sid].options):
        raise ContentError(
            f"{ctx}: no reachable ending (every option has `next`) — "
            f"the player could never leave this interaction")


def _validate_parley_fields(opt: InteractionOption, ctx: str, inter: Interaction,
                            parley: bool) -> None:
    """Checks and creature outcomes only make sense facing a creature."""
    uses = opt.creature or opt.check_you or opt.fail_creature or opt.fail_next or opt.fail_lore
    if uses and not parley:
        raise ContentError(f"{ctx}: `creature`, `check` and `fail_*` are for a `[parley]` "
                           f"(talking to a creature), not this dialogue")
    for field_name, value in (("creature", opt.creature), ("fail_creature", opt.fail_creature)):
        if value not in CREATURE_OUTCOMES:
            named = " or ".join(repr(o) for o in CREATURE_OUTCOMES if o)   # "": it stays
            raise ContentError(f"{ctx}: {field_name} must be {named}, got '{value}'")
    if opt.check_you:
        if opt.check_you not in PLAYER_CHECK_STATS:
            raise ContentError(f"{ctx}: check you = '{opt.check_you}' — use one of "
                               f"{list(PLAYER_CHECK_STATS)}")
        if opt.check_vs not in CREATURE_CHECK_STATS:
            raise ContentError(f"{ctx}: check vs = '{opt.check_vs}' — use one of "
                               f"{list(CREATURE_CHECK_STATS)}")
    elif opt.fail_next or opt.fail_creature or opt.fail_lore:
        raise ContentError(f"{ctx}: `fail_*` needs a `check` (nothing can fail without one)")
    if opt.fail_next is not None and opt.fail_next not in inter.steps:
        raise ContentError(f"{ctx}: fail_next '{opt.fail_next}' does not exist")
    if opt.creature and opt.next is not None:
        raise ContentError(f"{ctx}: once the creature {opt.creature[:-1]}s, the talk is "
                           f"over — `creature` goes on an ending (no `next`)")
    if opt.fail_creature and opt.fail_next is not None:
        raise ContentError(f"{ctx}: `fail_creature` ends the talk — drop `fail_next`")


# The blocks that speak the option vocabulary outside a dialogue, and what
# each may say. Anything else is refused by name rather than ignored.
ABANDON_FIELDS = ("lore", "effects", "set_flags", "clear_flags", "set_world_flags",
                  "announce")

COMPLETE_FIELDS = ABANDON_FIELDS + ("give_items", "found_settlement")

# An item's `use` block (`usar`): it may be refused (its `conditions`, a
# purse or a pack that falls short), so — unlike the two above — it may
# take items too; and, like an option, mark the adventure it is used in
# (used outside one, that mark goes nowhere).
USE_FIELDS = ABANDON_FIELDS + ("conditions", "give_items", "take_items",
                                "set_adventure_flags")


def _grant_block_from(raw: dict, ctx: str, allowed: tuple[str, ...]) -> InteractionOption:
    """An `[abandon]`, `[complete]` or item `use` block, read as an option
    (it is applied by engine/grants.py like any option)."""
    if "take_items" in raw and "take_items" not in allowed:
        # Taking is all-or-nothing and retried when it falls short — which
        # only a choice can be: walking out or finishing a quest can't be
        # refused, so there is no "try again" to fall back on.
        raise ContentError(f"{ctx}: `take_items` is not allowed here — this block "
                           f"can't be refused or retried when the items aren't "
                           f"carried; take them in a dialogue option instead")
    unsupported = sorted(k for k in raw if k not in allowed)
    if unsupported:
        raise ContentError(f"{ctx}: unsupported field(s) {unsupported} — this block "
                           f"takes {', '.join(allowed)}")
    block = _option_from(raw, ctx, text_required=False)
    _check_effects(block.effects, ctx)
    return block
