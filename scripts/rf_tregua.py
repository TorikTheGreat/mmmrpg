#!/usr/bin/env python3
"""A scripted THREE-player playtest over real RF of the faction content of
the demo expansion (2026-09-25): la tregua del camino.

Ana joins the Milicia (Borin), Bruno the Cuervos (the encapuchado, who hands
him the secret channel by DM), Cai stays unaligned. Both factions hear of the
truce from Fermín; the Cuervo gives his word, the miliciana seals it; both
collect. Then the Cuervos' patrol is forced through the taberna a few times
(the GM cockpit's op): with the truce sealed it must leave the Milicia alone
— and it never touches its own — while the unaligned Cai stays fair game.

    MESH_DM_PORT=/dev/ttyACM0 MESH_PLAYERS=/dev/ttyACM1,/dev/ttyUSB0,/dev/ttyUSB1 \\
        python scripts/rf_tregua.py         # add --sim to run it without radios
"""

from __future__ import annotations

import time

from rf_bench import Bench, run            # first: it puts the repo root on sys.path
from mmmrpg.engine import gm

PATROL_PASSES = 5
PATROL_GAP = 30                  # s of host loop between passes: the news must go out


def plan(bench: Bench) -> None:
    world, char, dm_texts = bench.world, bench.char, bench.dm_texts
    pick, wait, log = bench.pick, bench.wait, bench.log
    talk, goto, leave = bench.talk, bench.goto, bench.leave
    a, b, c = nodes = bench.nodes
    name_of = bench.name_of
    # 1. Creation, all three, is the harness's (Bench.create_all).

    # 2. Two factions: Ana to the Milicia, Bruno to the Cuervos (and the nest's key).
    goto(a, "tienda"); talk(a, "Borin")
    pick(a, "¿Y la Milicia?", lambda: world.pending[a].step == "milicia")
    pick(a, "Unirse a la Milicia", lambda: char(a).faction == "milicia")
    leave(a)
    goto(b, "taberna"); talk(b, "encapuchado")
    pick(b, "Escucharlo", lambda: world.pending[b].step == "oferta")
    pick(b, "Aceptar la marca", lambda: char(b).faction == "cuervos")
    leave(b)
    wait("Bruno got the nest's key by DM", lambda: any("nido" in t for t in dm_texts[b]), None,
         timeout=120)

    # 3. Fermín tells both sides.
    goto(a, "taberna")
    for n, how in ((a, "Hablaré con Ulla"), (b, "Hablaré con el encapuchado")):
        talk(n, "Fermin")
        pick(n, "La tregua", lambda n=n: world.pending[n].step == "tregua")
        pick(n, how, lambda n=n: "sabe_de_la_tregua" in char(n).flags)
        leave(n)

    # 4. The Cuervo gives his word; the miliciana seals it.
    talk(b, "encapuchado")
    pick(b, "La tregua", lambda: world.pending[b].step == "tregua")
    pick(b, "Dar mi palabra", lambda: "palabra_de_los_cuervos" in world.flags)
    leave(b)
    goto(a, "tienda"); talk(a, "Ulla")
    pick(a, "Lo de la tregua", lambda: world.pending[a].step == "tregua")
    pick(a, "Sellar la tregua", lambda: "tregua_sellada" in world.flags)
    leave(a)

    # 5. Both collect from Fermín.
    goto(a, "taberna")
    for n in (a, b):
        talk(n, "Fermin")
        gold = char(n).gold
        pick(n, "Cobrar la tregua", lambda n=n, g=gold: char(n).gold > g)
        leave(n)

    # 6. The patrol, forced through the taberna with all three there.
    goto(c, "taberna")
    losses = {n: 0 for n in nodes}
    raid = world.campaign.raids[0]
    raid.locations[:] = ["taberna"]            # (bench: make every pass hit the room)
    for k in range(PATROL_PASSES):
        before = {n: char(n).gold for n in nodes}
        bench.session.gm_apply(gm.force_raid(world, raid.id, time.monotonic()))
        for n in nodes:
            losses[n] += before[n] - char(n).gold
        log(f"patrol pass {k + 1}: gold {[char(n).gold for n in nodes]}")
        bench.idle(PATROL_GAP)
    log(f"PATROL: gold lost over {PATROL_PASSES} passes: " + ", ".join(
        f"{name_of[n]} ({char(n).faction or 'sin bando'}) {losses[n]}" for n in nodes))


if __name__ == "__main__":
    raise SystemExit(run("tregua", plan))
