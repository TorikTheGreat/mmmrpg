"""Runner de contenido: carga, valida e imprime un resumen del mundo.

    python -m engine content/poc_adventure.toml

Los orígenes se cargan del directorio `origins/` junto a la campaña.
"""

import sys
from pathlib import Path

from .errors import ContentError
from .loader import load_campaign, load_origins
from .model import Campaign, Origin


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("uso: python -m engine <campaña.toml>")
        return 2

    campaign_path = Path(argv[0])
    try:
        campaign = load_campaign(campaign_path)
        origins = load_origins(campaign_path.parent / "origins")
    except ContentError as e:
        print(f"ERROR de contenido: {e}")
        return 1

    _print_summary(campaign, origins)
    return 0


def _print_summary(c: Campaign, origins: dict[str, Origin]) -> None:
    print(f"Campaña: {c.name}")
    if c.description:
        print(f"  {c.description}")
    print(f"  inicio: {c.start_node}")

    print(f"\nCapítulos ({len(c.chapters)}):")
    for cid, ch in c.chapters.items():
        flag = "  [terminal]" if (ch.terminal or not ch.paths) else ""
        locs = ", ".join(ch.locations) or "—"
        print(f"  - {cid}{flag}: {ch.title}  · ubicaciones: {locs}")
        for p in ch.paths:
            cond = " ∧ ".join(p.conditions) or "?"
            print(f"      → {p.to}   si {cond}")

    print(f"\nUbicaciones ({len(c.locations)}): {', '.join(c.locations) or '—'}")

    if c.shop:
        print(f"\nTienda en '{c.shop.location}':")
        for it in c.shop.items:
            extra = ", ".join(f"{k}={v}" for k, v in it.props.items())
            print(f"  - {it.name} ({it.id}) — {it.price}o  {extra}".rstrip())

    print(f"\nMonstruos ({len(c.monsters)}):")
    for mid, m in c.monsters.items():
        where = ", ".join(m.locations) or "—"
        print(f"  - {m.name} ({mid}) — hp {m.hp}, daño {m.damage}, prec {m.hit_chance}%  @ {where}")

    print(f"\nOrígenes ({len(origins)}):")
    for oid, o in origins.items():
        print(f"  - {o.name} ({oid}) — {len(o.steps)} pasos, entra por '{o.start}'")


if __name__ == "__main__":
    raise SystemExit(main())
