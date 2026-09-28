#!/usr/bin/env python3
"""A scripted PARTY playtest over real RF: one DM radio, three player radios.

This drives a group
through the paths the 2026-09-24 playtest reshaped, over the air:

  - creation for three players, `estado`, `repetir` (a whole burst resent);
  - buying, `equipar` (the sword adds to ATQ), a potion for later;
  - Borin's errand and the adventure's two doors (two by the gate, one
    through the loose grate — a split party on `aventura1`/`aventura2`);
  - a turn-based fight on a shared frequency, `!!` re-running the last attack;
  - the chapter news on every frequency;
  - the PUBLIC scene with Tolo: one player opens it on the channel, EACH
    player decides (on the channel or by DM) and carries their own choice;
  - the boss fight, the homecoming.

The harness (rf_bench.py) runs the production host, confirms each step
against the DM's world state and reports, per player, how many DM packets
the host sent and how many arrived — the delivery ratio at bench range.

    MESH_DM_PORT=/dev/ttyACM0 MESH_PLAYERS=/dev/ttyACM1,/dev/ttyACM2,/dev/ttyUSB0 \\
        python scripts/rf_party.py          # add --sim to run it without radios

Bench tuning (logged, in-memory only): monsters' accuracy is lowered so the
run tests the machinery, not the balance; turns are long so RF latency never
expires them. The world starts fresh in a scratch save.
"""

from __future__ import annotations

from rf_bench import Bench, run            # first: it puts the repo root on sys.path
from engine.state import PendingDialogue

ADVENTURE = "la_bodega_del_cuervo"


def tune(bench: Bench) -> None:
    for mid in ("bandido", "cuervo"):
        bench.world.bestiary[mid].hit_chance = 25
        bench.log(f"bench tuning: {mid} hit -> 25%")


def plan(bench: Bench) -> None:
    world, char, got = bench.world, bench.char, bench.got
    step, pick, ch, wait, log = bench.step, bench.pick, bench.ch, bench.wait, bench.log
    a, b, c = nodes = bench.nodes
    # 1. Creation, all three, is the harness's (Bench.create_all).

    # 2. Reading one's sheet, and `repetir` resending a whole burst.
    before = got[a]
    step(a, "estado", lambda: got[a] > before, "Ana reads estado")
    burst = len(world.last_burst.get(a, []))
    before = got[a]
    step(a, "repetir", lambda: got[a] >= before + burst, f"Ana gets {burst} packet(s) again")

    # 3. Shopping and equipment.
    for n in nodes:
        step(n, "ir tienda", lambda n=n: char(n).location == "tienda")
    step(a, "comprar espada", lambda: "espada_corta" in char(a).inventory)
    step(a, "equipar espada", lambda: char(a).equipped.get("arma") == "espada_corta")
    log(f"Ana ATQ {char(a).attack} -> effective {world.attack_of(char(a))}")
    step(b, "comprar pocion", lambda: "pocion" in char(b).inventory)

    # 4. Borin's errand; two go by the gate, one by the grate.
    for n, door in ((a, "Entrar por el portón"), (b, "Entrar por el portón"),
                    (c, "Forzar la reja")):
        step(n, "hablar borin", lambda n=n: isinstance(world.pending.get(n), PendingDialogue))
        pick(n, "Preguntar por el robo", lambda n=n: world.pending[n].step == "encargo")
        pick(n, "Aceptar el encargo", lambda n=n: world.pending[n].step == "salida")
        pick(n, "Salir ahora", lambda n=n: world.pending.get(n) is not None
             and world.pending[n].kind == "prologue")
        pick(n, door, lambda n=n: char(n).adventure == ADVENTURE)
    bench.log_rooms()
    step(c, "ir patio", lambda: char(c).location == "patio")

    # 5. The bandit, on a shared frequency.
    bench.fight("bandido")
    wait("chapter: la_guarida",
         lambda: world.running[ADVENTURE].current_chapter == "la_guarida", None, timeout=120)

    # 6. The public scene: Ana opens it; each decides for themselves.
    ch(a, "!hablar tolo")
    wait("the decision is open for everyone",
         lambda: all(isinstance(world.pending.get(n), PendingDialogue)
                     and world.pending[n].mode == "decision" for n in nodes),
         lambda: ch(a, "!hablar tolo"))
    pick(a, "Cortarle", lambda: "liberaste_a_tolo" in char(a).flags, public=True)
    pick(b, "Cortarle", lambda: "liberaste_a_tolo" in char(b).flags, public=True)
    pick(c, "Dejarlo atado", lambda: "rep.abandono_al_aprendiz" in char(c).flags)

    # 7. The boss.
    bench.fight("cuervo")
    wait("homecoming", lambda: all(char(n).adventure == "" for n in nodes if char(n).alive),
         None, timeout=300)


if __name__ == "__main__":
    raise SystemExit(run("party", plan, adventure=ADVENTURE, tune=tune))
