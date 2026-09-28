"""The three layers stay apart: engine · host · transport (and ui on top).

The engine is the game and knows nothing of radios; a transport is a mesh
and knows nothing of the game; the host joins them. That is what makes the
game portable to another mesh by writing a new transport (Marco, 2026-09-27).
The separation had quietly broken in four places before a review found it —
this test makes the next break loud.

All four live under the `mmmrpg` namespace (2026-09-28, for PyPI). Relative
imports are resolved against the importing module, so `from ..host import x`
inside the engine is caught just like `from mmmrpg.host import x`.
"""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "mmmrpg"

ENGINE_FORBIDDEN = {"mmmrpg.transport", "mmmrpg.host", "mmmrpg.ui",
                    "meshtastic", "pubsub", "serial"}
TRANSPORT_ALLOWED_FROM_ENGINE = {"mmmrpg.engine.message"}


def _module_name(path: Path) -> str:
    """'mmmrpg/engine/loader/fields.py' -> 'mmmrpg.engine.loader.fields'."""
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def imports_of(source: str, module: str, is_package: bool = False) -> set[str]:
    """Every module `source` (the code of `module`) imports, as absolute
    names, relative imports resolved. `from a import b` counts as `a.b`
    (b may be a submodule or a name in `a`): what the file reaches for."""
    package = module if is_package else module.rpartition(".")[0]
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[:len(base) - (node.level - 1)]
                name = ".".join(base + ([node.module] if node.module else []))
            else:
                name = node.module or ""
            found |= {f"{name}.{alias.name}" for alias in node.names}
    return found


def _within(module: str, roots: set[str]) -> bool:
    return any(module == r or module.startswith(r + ".") for r in roots)


def engine_leaks(imported: set[str]) -> set[str]:
    return {m for m in imported if _within(m, ENGINE_FORBIDDEN)}


def transport_leaks(imported: set[str]) -> set[str]:
    """Anything from the engine but its message envelope, anything above."""
    game = {m for m in imported if _within(m, {"mmmrpg.engine"})
            and not _within(m, TRANSPORT_ALLOWED_FROM_ENGINE)}
    above = {m for m in imported if _within(m, {"mmmrpg.host", "mmmrpg.ui"})}
    return game | above


def _imports(path: Path) -> set[str]:
    return imports_of(path.read_text(encoding="utf-8"), _module_name(path),
                      is_package=path.name == "__init__.py")


@pytest.mark.parametrize("path", sorted((PKG / "engine").rglob("*.py")),
                         ids=lambda p: str(p.relative_to(ROOT)))
def test_the_engine_imports_no_radio_and_no_host(path):
    leaks = engine_leaks(_imports(path))
    assert not leaks, f"{path.relative_to(ROOT)} imports {sorted(leaks)}"


@pytest.mark.parametrize("path", sorted((PKG / "transport").rglob("*.py")),
                         ids=lambda p: str(p.relative_to(ROOT)))
def test_a_transport_knows_only_the_engines_message_envelope(path):
    leaks = transport_leaks(_imports(path))
    assert not leaks, f"{path.relative_to(ROOT)} imports {sorted(leaks)}"


def test_the_checker_flags_a_leak_in_a_fake_source():
    """The checker itself works: absolute, relative and `from mmmrpg import`
    leaks are all caught, and allowed imports are not."""
    engine_src = ("import json\n"
                  "from . import vocab\n"
                  "from ..transport.sim import SimTransport\n"
                  "from mmmrpg import host\n"
                  "import meshtastic.serial_interface\n")
    leaks = engine_leaks(imports_of(engine_src, "mmmrpg.engine.fake"))
    assert leaks == {"mmmrpg.transport.sim.SimTransport", "mmmrpg.host",
                     "meshtastic.serial_interface"}

    ok = imports_of("from mmmrpg.engine.message import Message\n"
                    "from mmmrpg.engine import message\nfrom . import base\n",
                    "mmmrpg.transport.fake")
    assert transport_leaks(ok) == set()
    bad = imports_of("from ..engine.state import World\nfrom mmmrpg import engine\n"
                     "from mmmrpg.ui import links\n", "mmmrpg.transport.fake")
    assert transport_leaks(bad) == {"mmmrpg.engine.state.World", "mmmrpg.engine",
                                    "mmmrpg.ui.links"}
