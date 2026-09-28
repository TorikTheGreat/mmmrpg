"""Real Meshtastic transport over a serial-connected radio.

Implements the same `Transport` contract as the simulator, so the engine runs
**unchanged** over real RF. Used by the host (the DM radio), the player
client's radio tabs, and the RF scripts.

Safety and channels:
  - **Broadcasts never use channel index 0** (the public LongFast / default
    primary): they go only on private secondary channels (index >= 1), and any
    index-0 traffic is ignored on receive. `channelIndex` is always passed
    explicitly (its library default is 0).
  - **DMs are addressed to a node and PKC-encrypted** (nodes carry public
    keys), so they never appear as chat on any channel and need no channel
    index — only the destination node. On receive we accept an addressed
    message only if it is PKC-encrypted or arrived on a game channel; a
    plaintext direct message on channel 0 (LongFast) is ignored, so an outsider
    on the public channel can never drive the game.
  - Rooms map to a small pool of physical secondary slots; the host hands
    over the live room -> slot map with `set_channels` whenever it changes.
"""

from __future__ import annotations

import base64
import threading
import time
from collections import deque
from collections.abc import Iterator

from meshtastic.protobuf import config_pb2, mesh_pb2, portnums_pb2
from meshtastic.serial_interface import SerialInterface
from pubsub import pub

from engine.message import Message

from .base import Transport
from .channels import PRIMARY_SLOT   # LongFast — NEVER used for game broadcasts

BROADCAST_NUM = 0xFFFFFFFF  # Meshtastic broadcast address (a packet "to" everyone)

# The radio's single-packet limit, as this transport enforces it: the
# firmware's raw payload cap is ~237 bytes, but PKC-encrypted DMs and protocol
# overhead eat into it, and the library raises "Data payload too big" past the
# line. The engine packages its replies under its own budget
# (engine/delivery.PACKET_BUDGET), a game rule sized to fit inside this one —
# it cannot import it from here, so a test keeps the two in step. This split
# is only the safety net that keeps an over-long text from crashing the node.
MAX_TEXT_BYTES = 180


def _console(text: str) -> None:
    print(text, flush=True)


def split_payload(text: str, limit: int = MAX_TEXT_BYTES) -> list[str]:
    """Split text into chunks that each fit one LoRa packet.

    Prefers breaking at the last newline before the limit, then the last
    space; splits mid-word only when a single word exceeds the whole budget.
    Boundaries are computed on the UTF-8 encoding (accented Spanish is 2
    bytes/char) and never land inside a multi-byte sequence."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return [text]
    chunks: list[str] = []
    while len(raw) > limit:
        cut = limit
        while cut > 0 and (raw[cut] & 0xC0) == 0x80:   # back off a continuation byte
            cut -= 1
        window = raw[:cut]
        newline = window.rfind(b"\n")
        space = window.rfind(b" ")
        best = newline if newline > 0 else space
        if best > 0:
            cut = best
        chunks.append(raw[:cut].decode("utf-8").rstrip())
        raw = raw[cut:].lstrip()
    if raw:
        chunks.append(raw.decode("utf-8"))
    return [c for c in chunks if c]


def node_id(num: int) -> str:
    """Meshtastic node number -> the engine's opaque string node id."""
    return f"!{num & 0xFFFFFFFF:08x}"


def link_fields(packet: dict) -> dict:
    """The received packet's radio metadata, as telemetry columns.

    Hops used = hopStart - hopLimit (each relay decrements hopLimit;
    hopStart keeps the original). Old firmware may omit hopStart, so a
    missing half yields blank rather than a bogus number. Blanks (not None)
    keep the CSV clean.
    """
    start, limit = packet.get("hopStart"), packet.get("hopLimit")
    both_ints = isinstance(start, int) and isinstance(limit, int)
    return {
        "snr": _blank_if_none(packet.get("rxSnr")),
        "rssi": _blank_if_none(packet.get("rxRssi")),
        "hops": start - limit if both_ints else "",
    }


def _blank_if_none(value):
    return "" if value is None else value


def _packet_text(decoded: dict) -> str | None:
    """A text packet's text: decoded by the library, or from the raw payload."""
    text = decoded.get("text")
    if text is not None:
        return text
    try:
        return decoded["payload"].decode("utf-8")
    except (KeyError, UnicodeDecodeError):
        return None


class MeshtasticTransport(Transport):
    """The real radio, behind the same interface as the simulator.

    Everything Meshtastic-specific stays inside this class: serial I/O, the
    channel-index table, PKC encryption, ACK verdicts, payload chunking and
    airtime throttling. The engine above sees only `broadcast` / `send_dm` /
    `receive` — which is what makes the whole game testable without hardware
    and portable to another mesh platform.

    `debug` logs every received text packet with its accept/drop verdict,
    and accepts (logged) the suspicious DMs it would otherwise drop.
    `telemetry` (optional) gets a CSV row per rx/tx/ack. `log` is where the
    console lines go (debug traces, a skipped announcement): stdout unless
    the owner passes its own.
    """

    def __init__(self, port: str, location_channels: dict[str, int], announce_slot: int,
                 send_gap: float = 0.0, debug: bool = False, telemetry=None,
                 dm_tries: int = 3, log=_console) -> None:
        if announce_slot == PRIMARY_SLOT:
            raise ValueError("refusing to announce on channel 0 (LongFast)")
        self.announce_slot = announce_slot
        # Resend a DM only on an EXPLICIT firmware failure verdict (routing
        # MAX_RETRANSMIT), never on a timeout: a slow but eventually-successful
        # ACK must not trigger a duplicate. An occasional duplicate still
        # beats a loss (Marco, 2026-09-25).
        self.dm_tries = dm_tries
        self.debug = debug
        self.telemetry = telemetry
        self.log = log
        self.send_gap = send_gap        # min seconds between our transmissions (airtime courtesy)
        self._last_send = 0.0
        self._inbox: deque[Message] = deque()
        # Guards the channel map and the newcomer flag: written on the main
        # thread, read by _on_receive on the meshtastic reader thread.
        self._lock = threading.Lock()
        self.set_channels(location_channels)
        self.lost = False
        self._newcomer = False                  # see take_newcomer
        self._introduced: set[int] = set()      # senders already counted as newcomers
        self._iface = SerialInterface(devPath=port)
        self._my_num = self._iface.myInfo.my_node_num
        self.node = node_id(self._my_num)
        pub.subscribe(self._on_receive, "meshtastic.receive")
        pub.subscribe(self._on_lost, "meshtastic.connection.lost")

    def _on_lost(self, interface) -> None:
        """The radio vanished (USB reset, reboot, a brownout on transmit —
        the T-Beam did it 8 s into the first real playtest). Flag it; the
        host reopens. Without this the node stays up but deaf."""
        if interface is self._iface:
            self.lost = True

    def _throttle(self) -> None:
        """Space out our transmissions by at least `send_gap` seconds, so we
        never hammer the shared LoRa airtime (ours or other meshers')."""
        if not self.send_gap:
            return
        wait = self._last_send + self.send_gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_send = time.monotonic()

    def set_channels(self, location_channels: dict[str, int]) -> None:
        """Adopt the live location -> slot map. The host calls it whenever
        the map changes: slots are recycled as adventures advance and end."""
        if PRIMARY_SLOT in location_channels.values():
            raise ValueError("refusing to broadcast game traffic on channel 0 (LongFast)")
        with self._lock:
            self.location_channels = location_channels
            self.channel_locations = {idx: loc for loc, idx in location_channels.items()}

    def lora_config(self):
        """The radio's current LoRa settings (a Meshtastic Config.LoRaConfig),
        read-only: what the host compares against `radio.toml`."""
        return self._iface.localNode.localConfig.lora

    def announce(self) -> None:
        """Tell the game channel who we are: our NodeInfo, public key included.

        A radio that has never heard the DM's key cannot PKC-encrypt a DM to
        it, and the DM is silently never reached (bench run 2026-09-24: two
        freshly provisioned T-Echos could not talk to the T-Beam). The
        firmware only volunteers NodeInfo every few hours, and on channel 0
        — which the game never transmits on. So the host says it here, on
        the announce slot, asking listeners to answer with theirs."""
        info = self._own_user()
        if info is None:
            # Without our MAC this would corrupt our own entry (see
            # _own_user); the firmware's own NodeInfo broadcast still covers
            # channel 0.
            self.log("[announce] skipped: the radio reported no MAC for itself")
            return
        self._throttle()
        if self.telemetry:
            self.telemetry.log("tx_nodeinfo", direction="out", channel=str(self.announce_slot))
        self._iface.sendData(info.SerializeToString(), destinationId="^all",
                             portNum=portnums_pb2.PortNum.NODEINFO_APP,
                             wantResponse=True, channelIndex=self.announce_slot)

    def _own_user(self):
        """The radio's full own User (a mesh_pb2.User), or None without a MAC.

        The firmware also delivers a locally sent broadcast to itself, and
        its NodeInfo module then OVERWRITES the radio's own NodeDB entry with
        this User. So it must be complete, MAC included: an entry with a
        zeroed MAC makes the next boot believe its node number is taken by
        someone else and draw a random one (fw 2.7.15, 2026-09-26: the
        T-Beam's id changed on every reboot until this carried the MAC)."""
        user = self._iface.getMyUser() or {}
        info = mesh_pb2.User(
            id=user.get("id", self.node), long_name=user.get("longName", ""),
            short_name=user.get("shortName", ""),
            macaddr=base64.b64decode(user.get("macaddr", "") or ""),
            public_key=base64.b64decode(user.get("publicKey", "") or ""))
        if not any(info.macaddr):
            return None
        hw = user.get("hwModel")
        if hw in mesh_pb2.HardwareModel.keys():
            info.hw_model = mesh_pb2.HardwareModel.Value(hw)
        role = user.get("role")
        if role in config_pb2.Config.DeviceConfig.Role.keys():
            info.role = config_pb2.Config.DeviceConfig.Role.Value(role)
        if "isUnmessagable" in user:
            info.is_unmessagable = bool(user["isUnmessagable"])
        info.is_licensed = bool(user.get("isLicensed", False))
        return info

    def take_newcomer(self) -> bool:
        """Whether a new radio introduced itself since the last call (read
        and cleared atomically: the reader thread sets it)."""
        with self._lock:
            seen, self._newcomer = self._newcomer, False
        return seen

    # --- Transport contract --------------------------------------------
    def broadcast(self, location: str, text: str) -> None:
        idx = self.location_channels.get(location)
        if idx is None:
            return                     # location has no channel now — drop, never fall back to 0
        for chunk in split_payload(text):
            self._throttle()
            if self.telemetry:
                self.telemetry.log("tx_chan", direction="out", channel=f"{idx}:{location}",
                                   text=chunk)
            self._iface.sendText(chunk, channelIndex=idx)

    def send_dm(self, node: str, text: str) -> None:
        # Addressed and PKC-encrypted to the recipient (symmetric with how nodes
        # DM us), never a broadcast, never channel 0/LongFast. wantAck gives the
        # firmware's link-layer ARQ and, crucially, a definitive verdict per
        # message: routing NONE == delivered, MAX_RETRANSMIT == the firmware
        # tried and gave up. We act on that verdict, not on a clock: resend ONLY
        # on an explicit failure. A slow-but-successful ACK (seen up to ~30s)
        # thus never triggers a duplicate, while a genuine loss is recovered.
        for chunk in split_payload(text):
            self._send_dm(node, chunk, attempt=1)

    def _send_dm(self, node: str, text: str, attempt: int) -> None:
        if attempt == 1:
            self._throttle()           # resends follow a ~30s failure, already well-spaced
        if self.telemetry:
            self.telemetry.log("tx_dm", direction="out", node=node, text=text,
                               detail=(f"attempt {attempt}" if attempt > 1 else ""))
        t0 = time.monotonic()

        def _ack(packet) -> None:
            dec = packet.get("decoded", {}) or {}
            routing = dec.get("routing", {})
            err = routing.get("errorReason", "NONE") if isinstance(routing, dict) else routing
            latency = time.monotonic() - t0
            if self.debug:
                self.log(f"[ack-rx] to={node} routing={err} (+{latency:.1f}s) attempt {attempt}")
            if self.telemetry:
                self.telemetry.log("ack", direction="in", node=node, routing=err,
                                   latency_s=f"{latency:.1f}", **link_fields(packet),
                                   detail=f"attempt {attempt}")
            if err != "NONE" and attempt < self.dm_tries:
                self._send_dm(node, text, attempt + 1)   # explicit failure -> one more attempt

        self._iface.sendData(
            text.encode("utf-8"), destinationId=node,
            portNum=portnums_pb2.PortNum.TEXT_MESSAGE_APP,
            wantAck=True, pkiEncrypted=True,
            onResponse=_ack, onResponseAckPermitted=True)

    def inject(self, msg: Message) -> None:
        """Queue a message as if received — used when a transport swap must
        carry the old instance's undrained inbox over (and by tests)."""
        self._inbox.append(msg)

    def receive(self) -> Iterator[Message]:
        """Drain everything the reader thread has accepted since the last call.
        Non-blocking by design: the host owns its loop cadence, not the radio."""
        while self._inbox:
            yield self._inbox.popleft()

    # --- incoming ------------------------------------------------------
    def _on_receive(self, packet, interface) -> None:
        """The pubsub callback (meshtastic reader thread): classify one packet.

        Accept order matters — addressed-to-us first (with the plaintext-
        LongFast guard), then channel broadcasts mapped to a live room, and
        silence for everything else. This thread only ever appends to the
        inbox; the game loop consumes it on the main thread."""
        if interface is not self._iface:
            return                     # pubsub is global; only handle our own radio
        decoded = packet.get("decoded")
        if decoded and decoded.get("portnum") == "NODEINFO_APP":
            self._on_nodeinfo(packet)
            return
        if not decoded or decoded.get("portnum") != "TEXT_MESSAGE_APP":
            return                     # only text messages are game traffic
        text = _packet_text(decoded)
        if text is None:
            return
        frm = packet.get("from")
        if frm is None:
            return                     # malformed packet (common on lossy LoRa) — ignore
        sender = node_id(frm)
        to = packet.get("to")
        if to == self._my_num:
            self._accept_dm(packet, sender, text)
        elif to == BROADCAST_NUM:
            self._accept_broadcast(packet, sender, text)
        # anything else is a DM addressed to someone else — not ours

    def _on_nodeinfo(self, packet: dict) -> None:
        """Note a radio introducing itself, so the host answers it soon.

        Only an introduction to everyone counts: the replies to OUR
        announcement come addressed to us, and counting them would make the
        host re-announce every minute forever. And once per sender per
        session: a radio's periodic re-introductions, or a stranger's on the
        public mesh, must not turn into an announcement every minute."""
        frm = packet.get("from")
        if frm in (None, self._my_num) or packet.get("to") == self._my_num:
            return
        with self._lock:
            if frm not in self._introduced:
                self._introduced.add(frm)
                self._newcomer = True

    def _accept_dm(self, packet: dict, sender: str, text: str) -> None:
        """A DM to us. Accept it only if it is PKC-encrypted or arrived on a
        game channel; a plaintext direct message on channel 0 (LongFast) is
        public-mesh traffic, never a game command."""
        channel = packet.get("channel", 0)
        pki = bool(packet.get("pkiEncrypted") or packet.get("pki_encrypted"))
        plaintext_longfast = channel == PRIMARY_SLOT and not pki
        if self.debug:
            verdict = "WOULD-DROP (plaintext LongFast)" if plaintext_longfast else "accept"
            self.log(f"[rx dm] from={sender} ch={channel} pki={pki} {verdict} {text!r}")
        if self.telemetry:
            self.telemetry.log("rx_dm", direction="in", node=sender, channel=channel, pki=pki,
                               **link_fields(packet),
                               detail=("plaintext_longfast" if plaintext_longfast else ""),
                               text=text)
        if plaintext_longfast and not self.debug:
            return
        self._inbox.append(Message(sender, "dm", None, self.node, text))

    def _accept_broadcast(self, packet: dict, sender: str, text: str) -> None:
        """A channel broadcast: game traffic only on a slot mapped to a live
        room; LongFast chatter is dropped."""
        channel = packet.get("channel", 0)
        if channel == PRIMARY_SLOT:
            if self.debug:
                self.log(f"[rx drop] LongFast broadcast from={sender} {text!r}")
            if self.telemetry:
                self.telemetry.log("rx_drop", direction="in", node=sender, channel=channel,
                                   **link_fields(packet), detail="longfast_broadcast",
                                   text=text)
            return
        with self._lock:
            location = self.channel_locations.get(channel)
        if self.debug:
            self.log(f"[rx chan] from={sender} ch={channel} loc={location} {text!r}")
        if self.telemetry:
            self.telemetry.log("rx_chan", direction="in", node=sender,
                               channel=f"{channel}:{location}", **link_fields(packet), text=text)
        if location is not None:
            self._inbox.append(Message(sender, "channel", location, None, text))

    def close(self) -> None:
        # Stop listening first: the host swaps in a fresh transport on every
        # reconnect or live provisioning, and a closed one must not keep
        # receiving the library's broadcasts until the garbage collector
        # happens to drop it.
        for listener, topic in ((self._on_receive, "meshtastic.receive"),
                                (self._on_lost, "meshtastic.connection.lost")):
            if pub.isSubscribed(listener, topic):
                pub.unsubscribe(listener, topic)
        self._iface.close()
