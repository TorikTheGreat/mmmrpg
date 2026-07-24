"""Content runner: load, validate, and print a summary of the world.

    python -m engine content/campaign.toml

The bestiary, adventures and origins are loaded from the `bestiary/`,
`adventures/` and `origins/` directories next to the campaign — the same layout
the DM host uses, so if this prints cleanly the host will load it too.
"""

import sys
from pathlib import Path

from .errors import ContentError
from .loader import (
    content_warnings, load_adventures, load_bestiary, load_campaign, load_factions,
    load_npcs, load_origins, load_quests, validate_content,
)
from .model import Adventure, Campaign, Monster, Npc, Origin


def main(argv: list[str] | None = None) -> int:
    """Load the campaign named on the command line, print a summary, and
    return a process exit code (0 ok, 1 content error, 2 bad usage)."""
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: python -m engine <campaign.toml>")
        return 2

    campaign_path = Path(argv[0])
    content = campaign_path.parent
    try:
        campaign = load_campaign(campaign_path)
        origins = load_origins(content / "origins")
        bestiary = load_bestiary(content / "bestiary")
        adventures = load_adventures(content / "adventures", bestiary)
        npcs = load_npcs(content / "npcs")
        quests = load_quests(content / "quests")
        factions = load_factions(content / "factions")
        validate_content(campaign, adventures, npcs, origins, quests, factions)
    except ContentError as e:
        print(f"content error: {e}")
        return 1

    _print_summary(campaign, origins, bestiary, adventures, npcs, quests, factions)
    for w in content_warnings(campaign, adventures, npcs, origins, quests, factions):
        print(f"\nWARNING: {w}", end="")
    print()
    return 0


def _print_summary(c: Campaign, origins: dict[str, Origin], bestiary: dict[str, Monster],
                   adventures: dict[str, Adventure], npcs: dict[str, Npc],
                   quests: dict, factions: dict) -> None:
    """Print a human-readable overview of the loaded content."""
    print(f"Campaign: {c.name}")
    if c.description:
        print(f"  {c.description}")
    print(f"  key phrase: {c.key_phrase}   ·   turn limit: {c.turn_limit}s")

    spawn = c.world.spawn or (c.world.locations[0] if c.world.locations else "")
    print(f"\nWorld ({len(c.world.locations)} rooms, always active — no story graph):")
    for lid in c.world.locations:
        loc = c.locations.get(lid)
        mark = "  [spawn]" if lid == spawn else ""
        print(f"  - {lid}{mark}: {loc.name if loc else '??'}")

    if c.shop:
        print(f"\nShop at '{c.shop.location}':")
        for it in c.shop.items:
            extra = ", ".join(f"{k}={v}" for k, v in it.props.items())
            print(f"  - {it.name} ({it.id}) — {it.price}g  {extra}".rstrip())

    print(f"\nBestiary ({len(bestiary)}) — definitions only; adventures place them:")
    for mid, m in bestiary.items():
        print(f"  - {m.name} ({mid}) — hp {m.hp}, dmg {m.damage}, acc {m.hit_chance}%")

    print(f"\nAdventures ({len(adventures)}):")
    for aid, a in adventures.items():
        hook = " ∧ ".join(a.entry) or "— (no hook declared: unreachable)"
        print(f"  - {a.title} ({aid})   key phrase: {a.key_phrase}")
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

    print(f"\nNPCs ({len(npcs)}):")
    placements = list(c.npcs) + [p for a in adventures.values()
                                 for ch in a.chapters.values() for p in ch.npcs]
    for nid, n in npcs.items():
        where = ", ".join(p.location for p in placements if p.npc == nid) or "unplaced"
        print(f"  - {n.name} ({nid}) — {len(n.dialogue.steps)} steps  · stands in: {where}")

    print(f"\nFactions ({len(factions)}):")
    for fid, fa in factions.items():
        print(f"  - {fa.name} ({fid})")
    if c.raids:
        print(f"\nRaids ({len(c.raids)}):")
        for r in c.raids:
            mods = ", ".join(f"{fid} {st.chance_mod:+d}%" for fid, st in r.factions.items())
            print(f"  - {r.id}: every ~{r.every}s through {r.locations}  "
                  f"({r.chance}% for {r.amount} gold{'; ' + mods if mods else ''})")

    print(f"\nQuests ({len(quests)}):")
    for qid, q in quests.items():
        auto = "  · auto-starts: " + " ∧ ".join(q.start_when) if q.start_when else ""
        print(f"  - {q.name} ({qid}) — {len(q.objectives)} objectives{auto}")

    print(f"\nOrigins ({len(origins)}):")
    for oid, o in origins.items():
        print(f"  - {o.name} ({oid}) — {len(o.graph.steps)} steps, "
              f"enters at '{o.graph.start}'")


if __name__ == "__main__":
    raise SystemExit(main())
