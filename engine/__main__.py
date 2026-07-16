"""Content runner: load, validate, and print a summary of the world.

    python -m engine content/poc_adventure.toml

Origins are loaded from the `origins/` directory next to the campaign.
"""

import sys
from pathlib import Path

from .errors import ContentError
from .loader import load_campaign, load_origins
from .model import Campaign, Origin


def main(argv: list[str] | None = None) -> int:
    """Load the campaign named on the command line, print a summary, and
    return a process exit code (0 ok, 1 content error, 2 bad usage)."""
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: python -m engine <campaign.toml>")
        return 2

    campaign_path = Path(argv[0])
    try:
        campaign = load_campaign(campaign_path)
        origins = load_origins(campaign_path.parent / "origins")
    except ContentError as e:
        print(f"content error: {e}")
        return 1

    _print_summary(campaign, origins)
    return 0


def _print_summary(c: Campaign, origins: dict[str, Origin]) -> None:
    """Print a human-readable overview of the loaded world."""
    print(f"Campaign: {c.name}")
    if c.description:
        print(f"  {c.description}")
    print(f"  start: {c.start_node}")

    print(f"\nChapters ({len(c.chapters)}):")
    for cid, ch in c.chapters.items():
        flag = "  [terminal]" if (ch.terminal or not ch.paths) else ""
        locs = ", ".join(ch.locations) or "—"
        print(f"  - {cid}{flag}: {ch.title}  · locations: {locs}")
        for p in ch.paths:
            cond = " ∧ ".join(p.conditions) or "?"
            print(f"      → {p.to}   if {cond}")

    print(f"\nLocations ({len(c.locations)}): {', '.join(c.locations) or '—'}")

    if c.shop:
        print(f"\nShop at '{c.shop.location}':")
        for it in c.shop.items:
            extra = ", ".join(f"{k}={v}" for k, v in it.props.items())
            print(f"  - {it.name} ({it.id}) — {it.price}g  {extra}".rstrip())

    print(f"\nMonsters ({len(c.monsters)}):")
    for mid, m in c.monsters.items():
        where = ", ".join(m.locations) or "—"
        print(f"  - {m.name} ({mid}) — hp {m.hp}, dmg {m.damage}, acc {m.hit_chance}%  @ {where}")

    print(f"\nOrigins ({len(origins)}):")
    for oid, o in origins.items():
        print(f"  - {o.name} ({oid}) — {len(o.steps)} steps, enters at '{o.start}'")


if __name__ == "__main__":
    raise SystemExit(main())
