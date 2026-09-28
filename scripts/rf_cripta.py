#!/usr/bin/env python3
"""A scripted THREE-player playtest over real RF of the crypt for groups
(second round of the demo expansion, 2026-09-25).

All three hear Roque's rumor and chase the thief into the crypt: Ana and Cai
by the mouth (cripta), Bruno through the crack (tunel). In the tunnel Bruno
spies the goblin's trick with Pascual, walks into the crypt and unmasks him
IN PUBLIC (`!hablar goblin` on the channel, the no-roll option only a spy
sees): the goblin leaves, the crypt is won without a blow, all go home.

    MESH_DM_PORT=/dev/ttyACM0 MESH_PLAYERS=/dev/ttyACM1,/dev/ttyUSB0,/dev/ttyUSB1 \\
        python scripts/rf_cripta.py         # add --sim to run it without radios
"""

from __future__ import annotations

from rf_bench import Bench, run            # first: it puts the repo root on sys.path
from engine.state import PendingDialogue

ADVENTURE = "cripta_del_goblin"


def tune(bench: Bench) -> None:
    bench.world.bestiary["goblin"].hit_chance = 25
    bench.log("bench tuning: goblin hit -> 25%")


def plan(bench: Bench) -> None:
    world, char, inst = bench.world, bench.char, bench.inst
    step, pick, ch, wait, log = bench.step, bench.pick, bench.ch, bench.wait, bench.log
    a, b, c = nodes = bench.nodes
    # 1. Creation, all three, is the harness's (Bench.create_all).

    # 2. Roque's rumor, the chase, two doors.
    for n, door in ((a, "Entrar de frente"), (b, "Colarte por la grieta"), (c, "Entrar de frente")):
        bench.goto(n, "taberna")
        step(n, "hablar Roque", lambda n=n: isinstance(world.pending.get(n), PendingDialogue))
        pick(n, "¿Qué se cuenta?", lambda n=n: world.pending[n].step == "mentidero")
        pick(n, "Lo del ladrón", lambda n=n: world.pending[n].step == "rumores")
        pick(n, "Salir tras el ladrón", lambda n=n: world.pending.get(n) is not None
             and world.pending[n].kind == "prologue")
        pick(n, door, lambda n=n: char(n).adventure == ADVENTURE)
    bench.log_rooms()

    # 3. Bruno spies the trick from the tunnel.
    bench.goto(b, "tunel")
    step(b, "hablar Pascual", lambda: isinstance(world.pending.get(b), PendingDialogue))
    pick(b, "Mirar por la grieta", lambda: "vio_la_trampa_del_goblin" in char(b).flags)
    bench.leave(b, "Bruno leaves Pascual")

    # 4. ...and unmasks the goblin in public, in the crypt.
    step(b, "ir cripta", lambda: char(b).location == "cripta")
    ch(b, "!hablar goblin")
    wait("the goblin's table is open to the room",
         lambda: isinstance(world.pending.get(b), PendingDialogue)
         and world.pending[b].kind == "parley", lambda: ch(b, "!hablar goblin"))
    pick(b, "Señalar el as", lambda: inst() is None, public=True)
    wait("homecoming", lambda: all(char(n).adventure == "" for n in nodes if char(n).alive),
         None, timeout=300)
    log(f"world flags: {sorted(world.flags)}")


if __name__ == "__main__":
    raise SystemExit(run("cripta", plan, adventure=ADVENTURE, tune=tune))
