"""The host's knobs: where its files live, its timings, and what the
environment can tune (MESH_REPLY_DELAY, MESH_DEBUG, MESH_TELEMETRY)."""

import os
from pathlib import Path

from mmmrpg.transport.telemetry import Telemetry

ROOT = Path(__file__).resolve().parents[2]   # the repo root (mmmrpg/<pkg>/this.py)
TELEMETRY_PATH = ROOT / "telemetry.csv"   # one CSV row per rx/tx/ack/chapter, for later analysis
SAVES_DIR = ROOT / "saves"                # one save per campaign id, gitignored
BLOCKLIST_PATH = ROOT / "blocklist.json"  # JSON array of node ids; deployment config, not state
POLL_SECONDS = 1.0
ANNOUNCE_EVERY = 1800.0       # s between the DM's NodeInfo announcements (key for DMs)
ANNOUNCE_MIN_GAP = 60.0       # ...and at least this apart when answering a newcomer
LIVE_PROVISION_ATTEMPTS = 2   # in-loop provisioning; backoff retries later
RECONNECT_FIRST_WAIT = 5.0    # s before retrying a lost radio; doubles per failure
RECONNECT_MAX_WAIT = 60.0
# Wait this long after receiving a player's message before answering, so their
# radio has left its transmit/ACK window (LoRa half-duplex). Telemetry: a reply
# landing in a free window is ACKed in ~3s; one landing in a busy window takes
# ~30s and often MAX_RETRANSMITs, then costs a resend — so a slightly longer
# wait is counter-intuitively FASTER end to end. The best value depends on the
# environment (mesh size, hops, distance), hence tunable per deployment.
REPLY_DELAY = float(os.environ.get("MESH_REPLY_DELAY", "3.0"))
DEBUG = os.environ.get("MESH_DEBUG") == "1"   # log every message/reply (for playtests)
# Telemetry is ON unless explicitly disabled: "we forgot to enable logging
# during the playtest" loses irreplaceable field data, while an unwanted CSV
# costs a few MB. Opt out (bench noise, disk-poor nodes) with MESH_TELEMETRY=0.
TELEMETRY_ON = os.environ.get("MESH_TELEMETRY") != "0"


def default_telemetry() -> Telemetry | None:
    """The telemetry a radio session records — the same for every front-end
    (the host and the cockpit): field sessions are data."""
    return Telemetry(TELEMETRY_PATH) if TELEMETRY_ON else None
