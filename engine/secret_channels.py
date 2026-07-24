"""Secret channels: keys as game objects — minted, delivered, rotated.

The mechanic that turns the medium's hardest limit into its central economy
(14.2): a secret channel is a REAL pre-shared key. Holding it is physically
hearing a frequency; leaking it is a real, irreversible act; and the only
remedy for a leak is the one this module provides — rotate the key and hand
the new one only to those who still pass the channel's `keep` test.

Boundary note: nothing here touches a radio. Delivery is a DM carrying the
channel name and the base64 key — the player pastes both into the stock app
(§5); writing the DM node's own slot at runtime arrives with settlements.
The engine treats the PSK as an opaque string throughout.
"""

from __future__ import annotations

from . import vocab_es as vocab
from .reply import Reply
from .state import Character, SecretChannelState, WorldState, mint_psk


def declaration(world: WorldState, channel_id: str):
    """The content declaring a keyed channel — a secret channel, or a founded
    settlement (whose channel state lives under its settlement id). One
    resolver so grant/rotate/`canales` treat both alike."""
    declared = world.campaign.secret_channels.get(channel_id)
    if declared is not None:
        return declared
    return world.campaign.settlements.get(channel_id)


def grant(world: WorldState, node: str, char: Character, channel_id: str) -> list[Reply]:
    """Hand a secret channel to a character: mint the key on first use, record
    them as a holder, and DM them name + key.

    Re-granting re-sends the current key on purpose — LoRa loses messages,
    and the DM (ARQ-backed) is the reliable way to recover a lost delivery."""
    declared = declaration(world, channel_id)
    if declared is None:
        return []                     # loader-validated; defensive at runtime
    state = world.secrets.setdefault(channel_id, SecretChannelState())
    if not state.psk:
        state.psk = mint_psk()        # the secret is born the first time it matters
    state.holders.add(node)
    return [_delivery(node, declared, state)]


def rotate(world: WorldState, channel_id: str) -> list[Reply]:
    """Change the lock: mint a new key and redeliver it ONLY to holders who
    still pass the channel's `keep` conditions.

    The dropped are told nothing — a channel gone quiet is how a traitor
    learns the group noticed, and any notice would only confirm what leaked.
    Holders whose characters died or vanished drop too (the key belonged to
    someone who no longer exists to trust)."""
    declared = declaration(world, channel_id)
    state = world.secrets.get(channel_id)
    if declared is None or state is None or not state.psk:
        return []                     # never granted: nothing to rotate
    state.psk = mint_psk()
    loyal: set[str] = set()
    replies: list[Reply] = []
    for holder in sorted(state.holders):
        char = world.characters.get(holder)
        if (char is not None and char.alive
                and all(world.condition_met(char, c) for c in declared.keep)):
            loyal.add(holder)
            replies.append(_delivery(holder, declared, state))
    state.holders = loyal
    return replies


def held_lines(world: WorldState, node: str) -> str:
    """The `canales` view: every secret channel this node holds, key included —
    recovery for lost deliveries, and the player's record of what they own."""
    lines = []
    for cid, state in world.secrets.items():
        declared = declaration(world, cid)
        if declared is not None and state and node in state.holders:
            lines.append(vocab.CHANNEL_LINE.format(name=radio_name(declared),
                                                   psk=state.psk))
    return "\n".join(lines) if lines else vocab.NO_CHANNELS


def radio_name(declared) -> str:
    """What the player must TYPE into the app. Secret channels are configured
    by their display name; a settlement's radio name is its id — the same
    convention every room follows (rooms are provisioned by id), and what the
    DM's own slot is written with."""
    from .model import SecretChannel
    return declared.name if isinstance(declared, SecretChannel) else declared.id


def _delivery(node: str, declared, state: SecretChannelState) -> Reply:
    return Reply("dm", node, vocab.CHANNEL_DELIVERED.format(
        name=radio_name(declared), psk=state.psk))
