"""Reading TOML values strictly: required keys, integers, lists that are
really lists, directories of files, reachability of a graph — the small
readers every content file is parsed with, each failing with a
`ContentError` that names the file and field."""

from __future__ import annotations

import random
import tomllib
from collections.abc import Callable
from pathlib import Path

from ..errors import ContentError
from ..state import roll_effect
from ..model import STATS


# Meshtastic caps a channel name at 11 usable bytes; a longer name would be
# silently truncated on the radio, the hash (name+key) would never match, and
# the channel would be undiscoverably dead. Location ids double as channel
# names, so they are held to the same cap.
MAX_CHANNEL_NAME_BYTES = 11


def _valid_expr(expr: str) -> bool:
    """Whether the real parser accepts one effect/dice expression."""
    try:
        roll_effect(expr, random.Random(0))
        return True
    except (ValueError, AttributeError):
        return False


def _check_effects(effects: dict, ctx: str) -> None:
    """Validate an effect block by asking the REAL parser (state.roll_effect)
    — one grammar, one implementation, no validator/runtime drift. The store
    already validates the same way ("the real parser is the validator")."""
    for stat, e in effects.items():
        if stat not in STATS:
            raise ContentError(f"{ctx}: effect on unknown stat '{stat}' "
                               f"(valid: {list(STATS)})")
        if not _valid_expr(str(e)):
            raise ContentError(f"{ctx}: malformed effect '{stat}={e}' "
                               f"(use +2, -1, +1d4)")

# --- helpers -----------------------------------------------------------


def _read_toml(path) -> dict:
    p = Path(path)
    try:
        with p.open("rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        raise ContentError(f"content file not found: {p}")
    except OSError as e:
        raise ContentError(f"cannot read content file {p}: {e}")
    except tomllib.TOMLDecodeError as e:
        raise ContentError(f"{p}: invalid TOML — {e}")


def _require(d: dict, key: str, ctx: str):
    """Return `d[key]`, or raise a ContentError naming the missing field."""
    if key not in d:
        raise ContentError(f"{ctx}: missing required field '{key}'")
    return d[key]


def _as_int(value, key: str, ctx: str) -> int:
    """Coerce a content value to int, or raise a readable ContentError."""
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ContentError(f"{ctx}: field '{key}' must be an integer, got {value!r}")


def _require_int(d: dict, key: str, ctx: str) -> int:
    """Require `key` and coerce its value to int."""
    return _as_int(_require(d, key, ctx), key, ctx)


def _str_list(d: dict, key: str, ctx: str) -> list[str]:
    """`d[key]` as a list of strings ([] when absent).

    A bare string is refused, not iterated: `done_when = "has.espada"` (the
    natural forgot-the-brackets mistake) would otherwise explode into
    per-character conditions — each an unknown verb, each silently false —
    and the field would be dead with no diagnostics anywhere.
    """
    value = d.get(key, [])
    if not isinstance(value, list):
        raise ContentError(f"{ctx}: field '{key}' must be a list, got {value!r}")
    return [str(v) for v in value]


def _load_dir(directory, parse_file: Callable[[Path], dict], what: str) -> dict:
    """Load and merge every `*.toml` in a directory.

    `parse_file` returns the file's contributions as an id-keyed dict (one
    bundle for adventures/origins/NPCs, many creatures for a bestiary file);
    an id appearing twice across files is a content error. One loop for every
    content directory, so they can never drift apart — and the next content
    type (the planned item registry) is a one-liner."""
    d = Path(directory)
    out: dict = {}
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.toml")):
        for iid, item in parse_file(f).items():
            if iid in out:
                raise ContentError(f"duplicate {what} id '{iid}' in {f}")
            out[iid] = item
    return out


def _keyed(item) -> dict:
    """A single loaded bundle as the id-keyed dict `_load_dir` merges."""
    return {item.id: item}


def _reachable(start: str, successors: Callable[[str], list[str]]) -> set[str]:
    """Nodes reachable from `start`; `successors(node)` yields its out-neighbors."""
    seen: set[str] = set()
    frontier = [start]
    while frontier:
        n = frontier.pop()
        if n in seen:
            continue
        seen.add(n)
        frontier += successors(n)
    return seen


def _check_channel_name(name, ctx: str) -> None:
    """Anything that becomes a radio channel name must be a real, typeable name
    that fits Meshtastic's cap — an empty or truncated name means a channel
    hash that never matches: an undiscoverably dead channel."""
    if not isinstance(name, str) or not name:
        raise ContentError(f"{ctx}: channel name must be a non-empty string, "
                           f"got {name!r}")
    if len(name.encode("utf-8")) > MAX_CHANNEL_NAME_BYTES:
        raise ContentError(
            f"{ctx}: channel name '{name}' is over {MAX_CHANNEL_NAME_BYTES} bytes — "
            f"the radio would truncate it and the channel hash would never match")
