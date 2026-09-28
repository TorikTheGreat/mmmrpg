"""Which radio slot carries which room — by role.

The persistent world holds the world slots forever; founded settlements
ride their own pool; a running adventure takes the adventure slots,
recycled as its chapters advance. The engine knows only how MANY rooms each
role gets (engine.model); the slot numbers are the radio's
(transport.channels). This module joins the two.
"""

import base64
import sys
from collections.abc import Iterable

from engine.model import ADVENTURE_FREQUENCIES, WORLD_ROOMS, Adventure, Campaign
from engine.state import WorldState
from transport.channels import (
    ADVENTURE_CHANNELS, SETTLEMENT_SLOTS, WORLD_CHANNELS, allocate, readable_psk,
    warn_unallocated,
)

# The game's channel budget and the radio's slot layout must agree, or rooms
# would silently go unrouted.
assert len(WORLD_CHANNELS) == WORLD_ROOMS and len(ADVENTURE_CHANNELS) == ADVENTURE_FREQUENCIES

# One live world per process; the cache avoids re-deriving the slot map (and
# re-printing its warnings) every second at idle. Keyed by id(world) so a
# restore mid-session can't serve a stale map.
_MAP_CACHE: dict[int, tuple] = {}


def channel_map(world: WorldState) -> dict[str, int]:
    """Map every live room onto its physical slot **by role**.

    The persistent world always holds the world slots; each running adventure
    takes the adventure slots, recycled as its chapters advance. Rooms past a
    pool are left unmapped — `broadcast` would drop their traffic silently, so
    we say so loudly instead.
    """
    key = _map_key(world)
    cached = _MAP_CACHE.get(id(world))
    if cached is not None and cached[0] == key:
        return dict(cached[1])
    static_rooms = list(world.campaign.world.locations)
    mapping = allocate(static_rooms, WORLD_CHANNELS)
    warn_unallocated("the world", static_rooms, WORLD_CHANNELS)
    # Founded settlements ride their own slot pool, in founding order — never
    # the world pool (they would silently displace static rooms).
    mapping.update(allocate(list(world.founded), SETTLEMENT_SLOTS))
    warn_unallocated("founded settlements", list(world.founded), SETTLEMENT_SLOTS)
    for inst in world.running.values():
        mapping.update(allocate(inst.locations(), ADVENTURE_CHANNELS))
        warn_unallocated(f"adventure '{inst.id}'", inst.locations(), ADVENTURE_CHANNELS)
    if len(world.running) > 1:
        print(f"WARNING: {len(world.running)} adventures running but only one set of "
              f"adventure channels; they are sharing slots", file=sys.stderr)
    _MAP_CACHE[id(world)] = (key, dict(mapping))
    return mapping


def player_layout(campaign: Campaign, adventure: Adventure | None = None
                  ) -> list[tuple[int, str, bytes]]:
    """What a player's radio holds: (slot, channel name, raw key) for the
    world's rooms (by id, on the world slots, under the campaign key) and the
    adventure frequencies (generic, or `adventure`'s own with its key).

    THE plan: `setup_channels.py` writes it, the join QR carries it, the
    front-ends and RF scripts listen by it, and the DM radio mirrors it —
    one function, so a player's radio and the DM's can never disagree."""
    world_key = base64.b64decode(readable_psk(campaign.key_phrase))
    plan = [(slot, room, world_key)
            for room, slot in allocate(list(campaign.world.locations), WORLD_CHANNELS).items()]
    adventure_key = base64.b64decode(readable_psk(campaign.adventure_key(adventure)))
    plan += [(slot, campaign.frequency(i, adventure), adventure_key)
             for i, slot in enumerate(ADVENTURE_CHANNELS)]
    return plan


def player_rooms(campaign: Campaign, adventures: Iterable[Adventure] = ()) -> dict[str, int]:
    """Channel name -> slot for a player's radio: the world rooms and the
    generic frequencies, plus every set of `adventures`' own frequencies the
    radio could have been provisioned with (they share the same slots)."""
    rooms = {name: slot for slot, name, _ in player_layout(campaign)}
    for adventure in adventures:
        rooms.update({name: slot for slot, name, _ in player_layout(campaign, adventure)})
    return rooms


def refresh_labels(world: WorldState, channels: dict[str, int]) -> None:
    """Tell the engine which radio-channel name carries each live room.

    The players' radios keep the channel names they were provisioned with
    (`player_layout`: the world's rooms by id, and the adventure's neutral
    frequencies `<base>1`, `<base>2`). So the label for a room is the
    *provisioned* name of the slot it currently rides — the name the stock
    app shows, and what a player needs to type `!atacar` in the right place.
    (For adventure rooms the engine derives the same name itself:
    `WorldState.channel_label`.)
    """
    provisioned = {slot: name
                   for slot, name, _ in player_layout(world.campaign, _running_adventure(world))}
    provisioned.update({slot: room
                        for room, slot in allocate(list(world.founded),
                                                   SETTLEMENT_SLOTS).items()})
    world.location_labels = {room: provisioned[slot]
                             for room, slot in channels.items() if slot in provisioned}


def settlement_channel_plan(world: WorldState) -> list[tuple[int, str, str]]:
    """(slot, channel-name, psk-base64) the DM radio must hold so founded
    settlements' rooms actually route.

    Channel name = settlement id (rooms are provisioned by id everywhere) and
    the key is the settlement's minted secret — so the room's traffic is only
    hearable by keyholders, which is the entire point of earning it. Pure and
    testable; the serial writing lives in transport.provision."""
    plan = []
    slots = allocate(list(world.founded), SETTLEMENT_SLOTS)
    for sid, slot in slots.items():
        state = world.secrets.get(sid)
        if state and state.psk:
            plan.append((slot, sid, state.psk))
    return plan


def adventure_channel_plan(world: WorldState, adventure: Adventure | None = None,
                           *, running: bool = True) -> list[tuple[int, str, str]]:
    """(slot, channel-name, psk-base64) for the adventure slots: by default
    the running adventure's own frequencies if it names them, else the
    campaign's generic ones — what `setup_channels.py` writes, so also what
    the DM radio is assumed to hold at boot. `running=False` gives the plan
    for `adventure` itself (None: the generic frequencies)."""
    if running:
        adventure = _running_adventure(world)
    return [(slot, name, base64.b64encode(key).decode())
            for slot, name, key in player_layout(world.campaign, adventure)
            if slot in ADVENTURE_CHANNELS]


def _running_adventure(world: WorldState) -> Adventure | None:
    """The adventure in progress (at most one runs: the frequencies are shared)."""
    inst = next(iter(world.running.values()), None)
    return inst.adventure if inst else None


def _map_key(world: WorldState) -> tuple:
    """What the channel map is a pure function of: the founded settlements
    and each running adventure's active rooms."""
    return (tuple(world.founded),
            tuple(sorted((aid, tuple(inst.locations()))
                         for aid, inst in world.running.items())))
