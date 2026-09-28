"""The RF playtest harness runs every scenario end to end with no radio.

`scripts/rf_bench.py --sim` puts the DM on the in-memory transport and every
player in the host, so a scenario that breaks (content moved, a harness
change) is caught here instead of at the bench with the radios out. Each
scenario takes a second or two.
"""

import importlib
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))       # the scenarios import rf_bench as a sibling

import rf_bench                        # noqa: E402


@pytest.mark.parametrize("name", ["party", "molino", "cripta", "tregua"])
def test_each_scenario_runs_through_in_sim(name, tmp_path):
    scenario = importlib.import_module(f"rf_{name}")
    log = tmp_path / "bench.log"
    rc = rf_bench.run(name, scenario.plan, adventure=getattr(scenario, "ADVENTURE", None),
                      tune=getattr(scenario, "tune", None), sim=True, log_path=log)
    text = log.read_text()
    assert rc == 0, text[-3000:]
    assert "ABORTED" not in text and "EXCEPTION" not in text
    # Nothing is lost in the simulator: every DM packet sent is received.
    for line in (ln for ln in text.splitlines() if "delivery" in ln):
        got, sent = line.split("received/sent ")[1].split(";")[0].split("/")
        assert got == sent and int(sent) > 0, line


def test_a_step_never_confirmed_aborts_quickly(tmp_path):
    def plan(bench):
        a = bench.nodes[0]
        bench.dm(a, "estado")
        bench.wait("a check that never holds", lambda: False,
                   lambda: bench.dm(a, "estado"),
                   timeout=30, resend_after=10)   # sim time: 0.3 s, resent after 0.1 s

    log = tmp_path / "bench.log"
    assert rf_bench.run("stall", plan, sim=True, log_path=log) == 1
    text = log.read_text()
    assert "[TIMEOUT] a check that never holds" in text
    assert "[resend] a check that never holds" in text      # patient, then resent
    assert "ABORTED at: a check that never holds" in text
