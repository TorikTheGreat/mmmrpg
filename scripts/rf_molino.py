#!/usr/bin/env python3
"""A scripted THREE-player playtest over real RF of the demo expansion
(the night of 2026-09-25): one DM radio, player radios for as many as there
are (the rest simulated inside the host).

Where rf_party.py walks the original demo, this walks what was written to
test MULTIPLAYER, all of it with existing mechanics:
  - the bread (el_pan_del_invierno): one part per player — it takes two;
  - Aurelia's hook: one gathers the group, all enter the mill by
    different doors (two frequencies at once);
  - the mill's coordination puzzle: each player works a machine in their own
    room; the chapter moves only when both halves are done;
  - Jacinta's PUBLIC decision: each decides, one walks off (move_to);
  - the vigía's parley (a bribe), the boss as a group, the homecoming and
    Aurelia's reward.

    MESH_DM_PORT=/dev/ttyACM0 MESH_PLAYERS=/dev/ttyACM1,/dev/ttyUSB0,/dev/ttyUSB1 \\
        python scripts/rf_molino.py         # add --sim to run it without radios

Bench tuning (logged, in-memory only): the creatures' accuracy is lowered so
the run tests the machinery, not the balance.
"""

from __future__ import annotations

from rf_bench import Bench, run            # first: it puts the repo root on sys.path
from mmmrpg.engine.state import PendingDialogue

ADVENTURE = "el_molino_quemado"


def tune(bench: Bench) -> None:
    for mid in ("vigia", "tizon"):
        bench.world.adventures[ADVENTURE].monsters[mid].hit_chance = 25
        bench.log(f"bench tuning: {mid} hit -> 25%")


def plan(bench: Bench) -> None:
    world, char, inst = bench.world, bench.char, bench.inst
    step, pick, ch, wait, log = bench.step, bench.pick, bench.ch, bench.wait, bench.log
    talk, goto, leave = bench.talk, bench.goto, bench.leave
    a, b, c = nodes = bench.nodes
    name_of = bench.name_of
    # 1. Creation, all three, is the harness's (Bench.create_all).

    # 2. The bread: each gives one part; it completes for both.
    for n in nodes:                  # Cai signs up too, but gives no part
        talk(n, "Aurelia")
        pick(n, "¿Y el pan?", lambda n=n: world.pending[n].step == "pan")
        pick(n, "Me apunto", lambda n=n: world.pending[n].step == "tareas")
    pick(a, "Poner la colecta", lambda: "colecta_reunida" in world.flags)
    for n in nodes:
        leave(n, f"{name_of[n]} leaves Aurelia")
    goto(b, "taberna")
    talk(b, "Fermin")
    pick(b, "Pagar el carro", lambda: all(
        char(n).quests.get("el_pan_del_invierno") and char(n).quests["el_pan_del_invierno"].done
        for n in nodes))
    log(f"bread done for all three (Cai gave nothing): {[char(n).gold for n in nodes]}")
    goto(b, "plaza")

    # 3. Aurelia's hook: Ana gathers, Bruno goes first; all enter, by two doors.
    talk(a, "Aurelia")
    pick(a, "¿Y el molino?", lambda: world.pending[a].step == "molino")
    pick(a, "Reunir un grupo", lambda: "oyo_el_molino" in char(a).flags)
    leave(a, "Ana leaves Aurelia")
    talk(b, "Aurelia")
    pick(b, "¿Y el molino?", lambda: world.pending[b].step == "molino")
    pick(b, "Ir ya al molino", lambda: world.pending[b].kind == "prologue")
    pick(b, "Entrar por la puerta", lambda: char(b).adventure == ADVENTURE)
    talk(a, "Aurelia")
    pick(a, "Ir al molino", lambda: world.pending.get(a) is not None
         and world.pending[a].kind == "prologue")
    pick(a, "Bajar por la acequia", lambda: char(a).adventure == ADVENTURE)
    talk(c, "Aurelia")
    pick(c, "¿Y el molino?", lambda: world.pending[c].step == "molino")
    pick(c, "Ir ya al molino", lambda: world.pending[c].kind == "prologue")
    pick(c, "Bajar por la acequia", lambda: char(c).adventure == ADVENTURE)
    bench.log_rooms()

    # 4. The coordination puzzle: each works a machine in their own room.
    for n, room in ((a, "acequia"), (b, "molienda")):
        goto(n, room)
    talk(a, "Ruperta")
    pick(a, "Girar la manivela", lambda: "compuerta_abierta" in inst().flags)
    log(f"half done, chapter still {inst().current_chapter}")
    talk(b, "Nando")
    pick(b, "Tirar de la palanca", lambda: inst().current_chapter == "el_sotano")

    # 5. Jacinta's public decision: each decides; Bruno walks off to the vigía.
    for n in nodes:
        goto(n, "granero")
    ch(a, "!hablar Jacinta")
    wait("the scene with Jacinta is open", lambda: isinstance(world.pending.get(a), PendingDialogue)
         and world.pending[a].mode == "scene", lambda: ch(a, "!hablar Jacinta"))
    pick(a, "¿Qué hay en ese cofre?", lambda: all(
        isinstance(world.pending.get(n), PendingDialogue) and world.pending[n].mode == "decision"
        for n in nodes), public=True)
    pick(a, "Dejarla para Ruperta", lambda: "rep.honrado_del_molino" in char(a).flags)
    pick(c, "Guardarte tu parte", lambda: "rep.bolsillo_tiznado" in char(c).flags, public=True)
    pick(b, "No hay tiempo", lambda: char(b).location == "escalera", public=True)

    # 6. The vigía's parley: a bribe opens the oven.
    step(b, "hablar vigia", lambda: isinstance(world.pending.get(b), PendingDialogue)
         and world.pending[b].kind == "parley")
    pick(b, "Ofrecerle 8 monedas", lambda: inst() is not None
         and inst().current_chapter == "el_horno")

    # 7. The boss, as a group.
    bench.fight("tizon")
    bench.homecoming()
    if "molino_liberado" in world.flags and char(a).alive:
        talk(a, "Aurelia")
        gold = char(a).gold
        pick(a, "Vuelvo del molino", lambda: char(a).gold > gold)


if __name__ == "__main__":
    raise SystemExit(run("molino", plan, adventure=ADVENTURE, tune=tune))
