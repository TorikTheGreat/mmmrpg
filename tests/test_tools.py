"""Design tools (tools/): they must keep working as the schema evolves."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(*args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "dialogue_graph.py"),
                           *args], capture_output=True, text=True, cwd=ROOT)


def test_dialogue_graph_renders_an_npc():
    out = _run("content/demo/npcs/borin.toml")
    assert out.returncode == 0, out.stderr
    assert "```mermaid" in out.stdout
    assert "mostrador" in out.stdout                      # the steps are nodes
    assert "PRÓLOGO: la_bodega_del_cuervo" in out.stdout  # endings are visible
    assert "el_hierro_de_borin" in out.stdout             # consequences annotated


def test_dialogue_graph_renders_everything_in_a_content_dir():
    out = _run("content/demo")
    assert out.returncode == 0, out.stderr
    # every interaction kind appears: NPCs, origins, prologues, creature parleys
    for header in ("NPC — ", "Origen — ", "Prólogo — ", "Parlamento — "):
        assert header in out.stdout


def test_dialogue_graph_fails_readably_on_bad_content(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('[npc]\nid = "x"\nstart = "nada"\n[steps.otro]\n'
                   '[[steps.otro.options]]\ntext = "y"\n', encoding="utf-8")
    out = _run(str(bad))
    assert out.returncode == 1
    assert "content error" in out.stderr                  # the loader's words, not a traceback


def test_dialogue_graph_marks_what_an_option_gives_and_takes():
    sys.path.insert(0, str(ROOT / "tools"))
    import dialogue_graph
    from mmmrpg.engine.model import InteractionOption
    marks = dialogue_graph._markers(InteractionOption(
        text="Dos aguas por un coco.", take_items=["agua", "agua"], give_items=["coco"]))
    assert "🎒− agua, agua" in marks and "🎒+ coco" in marks
