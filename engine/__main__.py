"""Content runner: load, validate, and print a summary of the world.

    python -m engine content/campaign.toml

Everything else is loaded from the directories next to the campaign —
`bestiary/`, `adventures/`, `origins/`, `npcs/`, `quests/`, `factions/` —
through the same `load_content` the DM host uses, so if this prints cleanly
the host will load it too. The hygiene warnings follow the summary.
"""

import sys

from .errors import ContentError
from .loader import Content, load_content


def main(argv: list[str] | None = None) -> int:
    """Load the campaign named on the command line, print a summary, and
    return a process exit code (0 ok, 1 content error, 2 bad usage)."""
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: python -m engine <campaign.toml>")
        return 2
    try:
        content = load_content(argv[0])
    except ContentError as e:
        print(f"content error: {e}")
        return 1

    _print_summary(content)
    for w in content.warnings():
        print(f"\nWARNING: {w}", end="")
    print()
    return 0


def _print_summary(content: Content) -> None:
    """Print a human-readable overview of the loaded content."""
    for section in (_campaign_lines, _world_lines, _shop_lines, _bestiary_lines,
                    _adventure_lines, _npc_lines, _faction_lines, _raid_lines,
                    _quest_lines, _origin_lines):
        for line in section(content):
            print(line)


def _campaign_lines(content: Content):
    c = content.campaign
    yield f"Campaign: {c.name}"
    if c.description:
        yield f"  {c.description}"
    yield f"  key phrase: {c.key_phrase}   ·   turn limit: {c.turn_limit}s"


def _world_lines(content: Content):
    c = content.campaign
    yield f"\nWorld ({len(c.world.locations)} rooms, always active — no story graph):"
    for lid in c.world.locations:
        loc = c.locations.get(lid)
        mark = "  [spawn]" if lid == c.world.spawn_room else ""
        yield f"  - {lid}{mark}: {loc.name if loc else '??'}"


def _shop_lines(content: Content):
    shop = content.campaign.shop
    if not shop:
        return
    yield f"\nShop at '{shop.location}':"
    for it in shop.items:
        extra = ", ".join(f"{k}={v}" for k, v in it.props.items())
        yield f"  - {it.name} ({it.id}) — {it.price}g  {extra}".rstrip()


def _bestiary_lines(content: Content):
    yield f"\nBestiary ({len(content.bestiary)}) — definitions only; adventures place them:"
    for mid, m in content.bestiary.items():
        yield f"  - {m.name} ({mid}) — hp {m.hp}, dmg {m.damage}, acc {m.hit_chance}%"


def _adventure_lines(content: Content):
    yield f"\nAdventures ({len(content.adventures)}):"
    for aid, a in content.adventures.items():
        hook = " ∧ ".join(a.entry) or "— (no hook declared: unreachable)"
        yield f"  - {a.title} ({aid})"
        yield f"      hook: {hook}"
        for cid, ch in a.chapters.items():
            marks = ("  [start]" if cid == a.start_chapter else "") + \
                    ("  [terminal]" if ch.terminal else "")
            rooms = ", ".join(ch.locations) or "—"
            yield f"      · {cid}{marks}: {ch.title}  · rooms: {rooms}"
            for e in ch.encounters:
                death = f"  -> flag.{e.on_death}" if e.on_death else ""
                yield f"          places {e.monster} in {e.location}{death}"
            for p in ch.paths:
                cond = " ∧ ".join(p.conditions) or "?"
                yield f"          → {p.to}   if {cond}"


def _npc_lines(content: Content):
    yield f"\nNPCs ({len(content.npcs)}):"
    placements = list(content.campaign.npcs) + [
        p for a in content.adventures.values() for ch in a.chapters.values() for p in ch.npcs]
    for nid, n in content.npcs.items():
        where = ", ".join(p.location for p in placements if p.npc == nid) or "unplaced"
        yield f"  - {n.name} ({nid}) — {len(n.dialogue.steps)} steps  · stands in: {where}"


def _faction_lines(content: Content):
    yield f"\nFactions ({len(content.factions)}):"
    for fid, fa in content.factions.items():
        yield f"  - {fa.name} ({fid})"


def _raid_lines(content: Content):
    raids = content.campaign.raids
    if not raids:
        return
    yield f"\nRaids ({len(raids)}):"
    for r in raids:
        mods = ", ".join(f"{fid} {st.chance_mod:+d}%" for fid, st in r.factions.items())
        yield (f"  - {r.id}: every ~{r.every}s through {r.locations}  "
               f"({r.chance}% for {r.amount} gold{'; ' + mods if mods else ''})")


def _quest_lines(content: Content):
    yield f"\nQuests ({len(content.quests)}):"
    for qid, q in content.quests.items():
        auto = "  · auto-starts: " + " ∧ ".join(q.start_when) if q.start_when else ""
        yield f"  - {q.name} ({qid}) — {len(q.objectives)} objectives{auto}"


def _origin_lines(content: Content):
    yield f"\nOrigins ({len(content.origins)}):"
    for oid, o in content.origins.items():
        yield f"  - {o.name} ({oid}) — {len(o.graph.steps)} steps, enters at '{o.graph.start}'"


if __name__ == "__main__":
    raise SystemExit(main())
