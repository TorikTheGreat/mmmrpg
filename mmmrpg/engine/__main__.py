"""Content runner: load, validate, and print a summary of the world.

    python -m mmmrpg.engine content/demo/campaign.toml

Everything else is loaded from the directories next to the campaign —
`items/`, `bestiary/`, `adventures/`, `origins/`, `npcs/`, `quests/`, `factions/` —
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
        print("usage: python -m mmmrpg.engine <campaign.toml>")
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
    c = content.campaign
    print(f"Campaign: {c.name}")
    if c.description:
        print(f"  {c.description}")
    print(f"  key phrase: {c.key_phrase}   ·   turn limit: {c.turn_limit}s")

    print(f"\nWorld ({len(c.world.locations)} rooms, always active — no story graph):")
    for lid in c.world.locations:
        loc = c.locations.get(lid)
        mark = "  [spawn]" if lid == c.world.spawn_room else ""
        print(f"  - {lid}{mark}: {loc.name if loc else '??'}")

    print(f"\nItems ({len(c.items)}) · equipment slots: {', '.join(c.equipment_slots) or '—'}")
    for iid, it in c.items.items():
        if it.slot:
            kind = f"worn in '{it.slot}'" + "".join(f", {k} {v:+d}" for k, v in it.bonus.items())
        elif it.use is not None:
            effects = ", ".join(f"{k} {v}" for k, v in it.use.effects.items())
            kind = "usable" + (f" ({effects})" if effects else "") + \
                ("" if it.consumed else ", not spent")
        else:
            kind = "carried"
        print(f"  - {it.name} ({iid}) — {kind}")

    for sid, shop in c.shops.items():
        print(f"\nShop '{sid}' at '{shop.location}':")
        for o in shop.sells:
            stock = "" if o.stock is None else f"  (stock {o.stock})"
            print(f"  sells {o.item} for {o.price}g{stock}")
        for o in shop.buys:
            print(f"  buys {o.item} for {o.price}g")

    print(f"\nBestiary ({len(content.bestiary)}) — definitions only; adventures place them:")
    for mid, m in content.bestiary.items():
        print(f"  - {m.name} ({mid}) — hp {m.hp}, dmg {m.damage}, acc {m.hit_chance}%")

    print(f"\nAdventures ({len(content.adventures)}):")
    for aid, a in content.adventures.items():
        hook = " ∧ ".join(a.entry) or "— (no hook declared: unreachable)"
        print(f"  - {a.title} ({aid})")
        print(f"      hook: {hook}")
        for cid, ch in a.chapters.items():
            marks = ("  [start]" if cid == a.start_chapter else "") + \
                    ("  [terminal]" if ch.terminal else "")
            rooms = ", ".join(ch.locations) or "—"
            print(f"      · {cid}{marks}: {ch.title}  · rooms: {rooms}")
            for e in ch.encounters:
                death = f"  -> flag.{e.on_death}" if e.on_death else ""
                print(f"          places {e.monster} in {e.location}{death}")
            for p in ch.paths:
                cond = " ∧ ".join(p.conditions) or "?"
                print(f"          → {p.to}   if {cond}")

    print(f"\nNPCs ({len(content.npcs)}):")
    placements = list(c.npcs) + [
        p for a in content.adventures.values() for ch in a.chapters.values() for p in ch.npcs]
    for nid, n in content.npcs.items():
        where = ", ".join(p.location for p in placements if p.npc == nid) or "unplaced"
        print(f"  - {n.name} ({nid}) — {len(n.dialogue.steps)} steps  · stands in: {where}")

    print(f"\nFactions ({len(content.factions)}):")
    for fid, fa in content.factions.items():
        print(f"  - {fa.name} ({fid})")

    if c.raids:
        print(f"\nRaids ({len(c.raids)}):")
        for r in c.raids:
            mods = ", ".join(f"{fid} {st.chance_mod:+d}%" for fid, st in r.factions.items())
            print(f"  - {r.id}: every ~{r.every}s through {r.locations}  "
                  f"({r.chance}% for {r.amount} gold{'; ' + mods if mods else ''})")

    print(f"\nQuests ({len(content.quests)}):")
    for qid, q in content.quests.items():
        auto = "  · auto-starts: " + " ∧ ".join(q.start_when) if q.start_when else ""
        print(f"  - {q.name} ({qid}) — {len(q.objectives)} objectives{auto}")

    print(f"\nOrigins ({len(content.origins)}):")
    for oid, o in content.origins.items():
        print(f"  - {o.name} ({oid}) — {len(o.graph.steps)} steps, enters at '{o.graph.start}'")


if __name__ == "__main__":
    raise SystemExit(main())
