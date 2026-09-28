"""Quests (`quests/*.toml`): ordered objectives read by the condition
language, and the `[complete]` block that rewards them (checked for what
exists across files — items, settlements — by validate.py)."""

from __future__ import annotations

from ..errors import ContentError
from ..model import Quest, QuestObjective

from .fields import _keyed, _load_dir, _read_toml, _require, _str_list
from .interactions import COMPLETE_FIELDS, _grant_block_from


def load_quests(directory) -> dict[str, Quest]:
    """Load every `*.toml` in a quests directory."""
    return _load_dir(directory, lambda f: _keyed(load_quest(f)), "quest")


def load_quest(path) -> Quest:
    """Load and validate a single sidequest file.

    `done_when`/`start_when` conditions are free strings (unknown = false, so
    a quest may aspirationally wait on a mechanic that doesn't exist yet);
    everything the completion *grants* is validated strictly — a reward must
    exist to be granted."""
    raw = _read_toml(path)
    ctx = str(path)
    q = _require(raw, "quest", ctx)
    qid = _require(q, "id", f"{ctx} [quest]")

    objectives = []
    seen_ids: set[str] = set()
    for i, o in enumerate(raw.get("objectives", [])):
        octx = f"{ctx} objective #{i + 1}"
        _require(o, "done_when", octx)
        oid = o.get("id", f"objective_{i + 1}")
        if oid in seen_ids:
            # Objective ids are the persistence key (saves name the current
            # objective by id): a duplicate — including an explicit id
            # colliding with a later auto-generated one — would silently
            # rewind restored progress onto the first match.
            raise ContentError(f"{ctx}: duplicate objective id '{oid}'")
        seen_ids.add(oid)
        objectives.append(QuestObjective(
            id=oid,
            description=_require(o, "description", octx),
            done_when=_str_list(o, "done_when", octx),
        ))
    if not objectives:
        raise ContentError(f"{ctx}: a quest needs at least one [[objectives]]")

    return Quest(
        id=qid, name=q.get("name", qid), description=q.get("description", ""),
        start_when=_str_list(q, "start_when", f"{ctx} [quest]"),
        objectives=objectives,
        complete=_grant_block_from(raw.get("complete", {}), f"{ctx} [complete]",
                                   COMPLETE_FIELDS),
    )
