"""The three layers stay apart: engine · host · transport (DESIGN §8).

The engine is the game and knows nothing of radios; a transport is a mesh
and knows nothing of the game; the host joins them. That is what makes the
game portable to another mesh by writing a new transport (Marco, 2026-09-27).
The separation had quietly broken in four places before a review found it —
this test makes the next break loud.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _imports(path: Path) -> set[str]:
    """Every module a file imports, as written (relative ones as '.x')."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add("." * node.level + (node.module or ""))
    return found


def _top(module: str) -> str:
    return module.split(".")[0]


@pytest.mark.parametrize("path", sorted((ROOT / "engine").rglob("*.py")),
                         ids=lambda p: str(p.relative_to(ROOT)))
def test_the_engine_imports_no_radio_and_no_host(path):
    forbidden = {"transport", "host", "ui", "meshtastic", "pubsub", "serial"}
    leaks = {m for m in _imports(path) if _top(m) in forbidden}
    assert not leaks, f"{path.relative_to(ROOT)} imports {sorted(leaks)}"


@pytest.mark.parametrize("path", sorted((ROOT / "transport").rglob("*.py")),
                         ids=lambda p: str(p.relative_to(ROOT)))
def test_a_transport_knows_only_the_engines_message_envelope(path):
    imported = _imports(path)
    game = {m for m in imported if _top(m) == "engine" and m != "engine.message"}
    above = {m for m in imported if _top(m) in {"host", "ui"}}
    assert not game | above, f"{path.relative_to(ROOT)} imports {sorted(game | above)}"
