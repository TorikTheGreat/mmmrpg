"""Canonical physical-channel layout for the MMMRPG mesh.

Single source of truth shared by the DM host, the player client, the
provisioning script and the RF test runner, so the mapping can never drift
between them. The game rides a small pool of private *secondary* channels;
index 0 (LongFast / primary) is never used for game traffic.

The pool is recycled per chapter: a chapter's active locations are assigned to
these physical slots in order (see `chapter_channels`).
"""

GAME_CHANNEL_NAMES = ["mmm-a", "mmm-b", "mmm-c", "mmm-d"]
GAME_CHANNELS = [2, 3, 4, 5]                          # physical secondary slot indices; never 0
GAME = dict(zip(GAME_CHANNEL_NAMES, GAME_CHANNELS))   # {"mmm-a": 2, "mmm-b": 3, ...}
DM_CHANNEL = GAME_CHANNELS[0]                         # DMs ride this shared game channel's key
SEND_GAP = 3.0                                        # min seconds between our transmissions (airtime courtesy)
