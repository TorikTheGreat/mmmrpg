#!/usr/bin/env python3
"""Render interaction graphs (NPC dialogues, origins, prologues, creature
parleys) as Mermaid.

A design tool for whoever writes campaign content: see the conversation tree
you are editing instead of simulating it in your head. Reads the same TOML the
engine loads (so what you see IS what will run — including validation errors),
and emits a Markdown document with one Mermaid flowchart per interaction.
Mermaid renders on GitHub, in most editors, and in web viewers, with no
dependencies here.

    python tools/dialogue_graph.py content/demo/npcs/borin.toml
    python tools/dialogue_graph.py content              # everything, one document
    python tools/dialogue_graph.py content -o design_docs/dialogos.md

Reading the diagrams:
    - boxes are steps (the DM's prompt); arrows are the player's options
    - 🔒 the option is hidden unless the condition holds
    - ⚑+ / ⚑- sets / clears a character flag  ·  🌍 sets a world flag
    - Δ stat effects  ·  🎒+ / 🎒− gives / takes items (a trade: all of them,
      or the option fails)  ·  📜 gives a quest  ·  📣 announces publicly on
      the room's channel
    - rounded terminals are endings: plain end, ENTRA (admitted into an
      adventure, through its hook) or PRÓLOGO (chains into an entry prologue)
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mmmrpg.engine.errors import ContentError                       # noqa: E402
from mmmrpg.engine.loader import (                                  # noqa: E402
    load_adventure, load_bestiary, load_npc, load_origin,
)
from mmmrpg.engine.model import Interaction, InteractionOption      # noqa: E402

LEGEND = ("> 🔒 condición · ⚑+/⚑− flag de personaje · 🌍 flag de mundo · "
          "Δ efectos · 🎒+/🎒− da/pide objetos · 📜 quest · 📣 anuncio público")


def _label(text: str) -> str:
    """Text safe inside a Mermaid quoted label."""
    return text.replace('"', "”").replace("|", "/").strip()


def _clip(text: str, width: int = 60) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def _markers(opt: InteractionOption) -> list[str]:
    """The option's consequences, compressed into legend symbols."""
    out = []
    if opt.conditions:
        out.append("🔒 " + " ∧ ".join(opt.conditions))
    if opt.effects:
        out.append("Δ " + ", ".join(f"{k} {v}" for k, v in opt.effects.items()))
    out += [f"⚑+ {f}" for f in opt.set_flags]
    out += [f"⚑− {f}" for f in opt.clear_flags]
    out += [f"🌍 {f}" for f in opt.set_world_flags]
    if opt.take_items:
        out.append("🎒− " + ", ".join(opt.take_items))
    if opt.give_items:
        out.append("🎒+ " + ", ".join(opt.give_items))
    if opt.give_quest:
        out.append(f"📜 {opt.give_quest}")
    if opt.announce:
        out.append("📣")
    return out


def mermaid(inter: Interaction) -> str:
    """One interaction as a Mermaid flowchart (top-down)."""
    lines = ["```mermaid", "flowchart TD"]
    for sid, step in inter.steps.items():
        prompt = _label(_clip(step.prompt or sid))
        lines.append(f'  {sid}["{prompt}"]')
    ends = 0
    for sid, step in inter.steps.items():
        for opt in step.options:
            edge = _label(_clip(opt.text, 40))
            extra = "<br/>".join(_label(m) for m in _markers(opt))
            label = f"{edge}<br/>{extra}" if extra else edge
            if opt.next is not None:
                lines.append(f'  {sid} -->|"{label}"| {opt.next}')
                continue
            ends += 1
            end_id = f"fin{ends}"
            if opt.enter:
                where = f" @ {opt.at}" if opt.at else ""
                lines.append(f'  {end_id}(["ENTRA: {opt.enter}{where}"])')
            elif opt.prologue:
                lines.append(f'  {end_id}(["PRÓLOGO: {opt.prologue}"])')
            else:
                lines.append(f'  {end_id}(["fin"])')
            lines.append(f'  {sid} -->|"{label}"| {end_id}')
    lines.append(f'  {inter.start}:::start')
    lines.append("  classDef start stroke-width:3px")
    lines.append("```")
    return "\n".join(lines)


def _sections(path: Path) -> list[tuple[str, Interaction]]:
    """(title, graph) for every interaction a content file holds."""
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ContentError(f"{path}: {e}") from e
    if "npc" in raw:
        npc = load_npc(path)
        return [(f"NPC — {npc.name} (`{npc.id}`)", npc.dialogue)]
    if "origin" in raw:
        origin = load_origin(path)
        return [(f"Origen — {origin.name} (`{origin.id}`)", origin.graph)]
    if "adventure" in raw:
        # An adventure validates its encounters against the bestiary, which
        # lives in the sibling directory of the standard content layout.
        bestiary = load_bestiary(path.parent.parent / "bestiary")
        adventure = load_adventure(path, bestiary)
        sections = []
        if adventure.prologue is not None:
            sections.append((f"Prólogo — {adventure.title} (`{adventure.id}`)",
                             adventure.prologue))
        sections += [(f"Parlamento — {creature} en {adventure.title}", graph)
                     for creature, graph in sorted(adventure.parleys.items())]
        return sections
    return []


def _content_files(target: Path) -> list[Path]:
    """A single file, or every interaction-bearing file under a content dir
    (npcs + origins + adventures — the three places dialogues live)."""
    if target.is_file():
        return [target]
    dirs = [target / "npcs", target / "origins", target / "adventures"]
    return [f for d in dirs if d.is_dir() for f in sorted(d.glob("*.toml"))]


def render(paths: list[Path]) -> str:
    """The full Markdown document: legend first, one titled diagram per
    interaction found. Raises ContentError when nothing renderable exists so
    the CLI can fail with words instead of an empty file."""
    chunks = ["# Árboles de conversación", "", LEGEND, ""]
    found = 0
    for path in paths:
        for title, inter in _sections(path):
            found += 1
            chunks += [f"## {title}", f"*{path}*", "", mermaid(inter), ""]
    if not found:
        raise ContentError("no interactions found (expected [npc]/[origin]/[adventure] files)")
    return "\n".join(chunks)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("target", help="a content file, or a content/ directory for everything")
    ap.add_argument("-o", "--out", help="write the Markdown here (default: stdout)")
    args = ap.parse_args(argv)
    try:
        doc = render(_content_files(Path(args.target)))
    except ContentError as e:
        print(f"content error: {e}", file=sys.stderr)
        return 1
    if args.out:
        Path(args.out).write_text(doc, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(doc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
