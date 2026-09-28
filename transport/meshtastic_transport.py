"""Real Meshtastic transport over a serial-connected radio.

Implements the same `Transport` contract as the simulator, so the engine runs
**unchanged** over real RF.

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
  - Locations map to a small pool of physical secondary channels, recycled per
    chapter via `set_channels` (the current chapter's active locations get the
    physical slots).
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
from .channels import PRIMARY_CHANNEL   # LongFast — NEVER used for game broadcasts

BROADCAST_NUM = 0xFFFFFFFF  # Meshtastic broadcast address (a packet "to" everyone)

MAX_TEXT_BYTES = 180
# Conservative single-packet budget: the firmware's raw payload cap is ~237
# bytes, but PKC-encrypted DMs and protocol overhead eat into it, and the
# library raises "Data payload too big" past the line. Content is designed for
# brevity (DESIGN §3) and the loader warns when a composed message exceeds the
# budget — this split is the safety net that keeps a long text from crashing
# the node, never the excuse to write long texts.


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


class MeshtasticTransport(Transport):
    """The real radio, behind the same interface as the simulator.

    Everything Meshtastic-specific stays inside this class: serial I/O, the
    channel-index table, PKC encryption, ACK verdicts, payload chunking and
    airtime throttling. The engine above sees only `broadcast` / `send_dm` /
    `receive` — which is what makes the whole game testable without hardware
    and portable to another mesh platform.
    """

    def __init__(self, port: str, location_channels: dict[str, int], dm_channel: int,
                 send_gap: float = 0.0, debug: bool = False, telemetry=None,
                 dm_tries: int = 3) -> None:
        if dm_channel == PRIMARY_CHANNEL:
            raise ValueError("refusing to send DMs on channel 0 (LongFast)")
        self.dm_channel = dm_channel
        self.dm_tries = dm_tries        # resend a DM only on an EXPLICIT firmware failure verdict
        #                                 (Marco, 2026-09-25: an occasional duplicate beats a loss)
        #                                 (routing MAX_RETRANSMIT), never on a timeout — a slow but
        #                                 eventually-successful ACK must not trigger a duplicate
        self.debug = debug              # log every received text packet + the accept/drop decision,
        #                                 and log-and-accept (rather than drop) suspicious DMs
        self.telemetry = telemetry      # optional Telemetry: a CSV row per rx/tx/ack for later analysis
        self.send_gap = send_gap        # min seconds between our transmissions (airtime courtesy)
        self._last_send = 0.0
        self._inbox: deque[Message] = deque()
        self._lock = threading.Lock()   # guards the channel map: written on the main thread,
        #                                 read by _on_receive on the meshtastic reader thread
        self.set_channels(location_channels)
        self.lost = False               # set when the library reports the link gone
        self._newcomer = False          # heard a radio introduce itself for the first
        #                                 time this session (see take_newcomer)
        self._introduced: set[int] = set()   # senders already counted once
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
        """Update the location->channel mapping. Physical secondary channels are
        recycled across chapters, so this is called on each chapter transition."""
        if PRIMARY_CHANNEL in location_channels.values():
            raise ValueError("refusing to broadcast game traffic on channel 0 (LongFast)")
        with self._lock:
            self.location_channels = location_channels
            self.channel_locations = {idx: loc for loc, idx in location_channels.items()}

    def announce(self) -> None:
        """Tell the game channel who we are: our NodeInfo, public key included.

        A radio that has never heard the DM's key cannot PKC-encrypt a DM to
        it, and the DM is silently never reached (bench run 2026-09-24: two
        freshly provisioned T-Echos could not talk to the T-Beam). The
        firmware only volunteers NodeInfo every few hours, and on channel 0
        — which the game never transmits on. So the host says it here, on
        the game's DM channel, asking listeners to answer with theirs.

        The firmware also delivers a locally sent broadcast to itself, and
        its NodeInfo module then OVERWRITES the radio's own NodeDB entry with
        this User. So it must be the radio's full own User, MAC included: an
        entry with a zeroed MAC makes the next boot believe its node number
        is taken by someone else and draw a random one (fw 2.7.15, 2026-09-26:
        the T-Beam's id changed on every reboot until this carried the MAC)."""
        user = self._iface.getMyUser() or {}
        info = mesh_pb2.User(
            id=user.get("id", self.node), long_name=user.get("longName", ""),
            short_name=user.get("shortName", ""),
            macaddr=base64.b64decode(user.get("macaddr", "") or ""),
            public_key=base64.b64decode(user.get("publicKey", "") or ""))
        if not any(info.macaddr):
            # Without our MAC this would corrupt our own entry (see above);
            # the firmware's own NodeInfo broadcast still covers channel 0.
            print("[announce] skipped: the radio reported no MAC for itself", flush=True)
            return
        hw = user.get("hwModel")
        if hw in mesh_pb2.HardwareModel.keys():
            info.hw_model = mesh_pb2.HardwareModel.Value(hw)
        role = user.get("role")
        if role in config_pb2.Config.DeviceConfig.Role.keys():
            info.role = config_pb2.Config.DeviceConfig.Role.Value(role)
        if "isUnmessagable" in user:
            info.is_unmessagable = bool(user["isUnmessagable"])
        info.is_licensed = bool(user.get("isLicensed", False))
        self._throttle()
        if self.telemetry:
            self.telemetry.log("tx_nodeinfo", direction="out", channel=str(self.dm_channel))
        self._iface.sendData(info.SerializeToString(), destinationId="^all",
                             portNum=portnums_pb2.PortNum.NODEINFO_APP,
                             wantResponse=True, channelIndex=self.dm_channel)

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
                print(f"[ack-rx] to={node} routing={err} (+{latency:.1f}s) attempt {attempt}",
                      flush=True)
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
            # Only a radio introducing itself to everyone counts: the replies
            # to OUR announcement come addressed to us, and counting them would
            # make the host re-announce every minute forever.
            frm = packet.get("from")
            if frm not in (None, self._my_num) and packet.get("to") != self._my_num:
                with self._lock:
                    # Once per sender per session: a radio's periodic
                    # re-introductions, or a stranger's on the public mesh,
                    # must not turn into an announcement every minute.
                    if frm not in self._introduced:
                        self._introduced.add(frm)
                        self._newcomer = True
            return
        if not decoded or decoded.get("portnum") != "TEXT_MESSAGE_APP":
            return                     # only text messages are game traffic
        text = decoded.get("text")
        if text is None:
            try:
                text = decoded["payload"].decode("utf-8")
            except (KeyError, UnicodeDecodeError):
                return
        frm = packet.get("from")
        if frm is None:
            return                     # malformed packet (common on lossy LoRa) — ignore
        sender = node_id(frm)
        link = link_fields(packet)     # link quality of this rx, as telemetry columns

        to = packet.get("to")
        if to == self._my_num:
            # A DM to us. Accept it only if it is PKC-encrypted or arrived on a
            # game channel; a plaintext direct message on channel 0 (LongFast)
            # is public-mesh traffic, never a game command.
            channel = packet.get("channel", 0)
            pki = bool(packet.get("pkiEncrypted") or packet.get("pki_encrypted"))
            plaintext_longfast = channel == PRIMARY_CHANNEL and not pki
            if self.debug:
                verdict = "WOULD-DROP (plaintext LongFast)" if plaintext_longfast else "accept"
                print(f"[rx dm] from={sender} ch={channel} pki={pki} {verdict} {text!r}", flush=True)
            if self.telemetry:
                self.telemetry.log("rx_dm", direction="in", node=sender, channel=channel, pki=pki,
                                   **link,
                                   detail=("plaintext_longfast" if plaintext_longfast else ""),
                                   text=text)
            if plaintext_longfast and not self.debug:
                return
            self._inbox.append(Message(sender, "dm", None, self.node, text))
            return
        if to != BROADCAST_NUM:
            return                     # a DM addressed to someone else — not ours

        channel = packet.get("channel", 0)
        if channel == PRIMARY_CHANNEL:
            if self.debug:
                print(f"[rx drop] LongFast broadcast from={sender} {text!r}", flush=True)
            if self.telemetry:
                self.telemetry.log("rx_drop", direction="in", node=sender, channel=channel,
                                   **link, detail="longfast_broadcast", text=text)
            return                     # ignore LongFast broadcast chatter
        with self._lock:
            location = self.channel_locations.get(channel)
        if self.debug:
            print(f"[rx chan] from={sender} ch={channel} loc={location} {text!r}", flush=True)
        if self.telemetry:
            self.telemetry.log("rx_chan", direction="in", node=sender,
                               channel=f"{channel}:{location}", **link, text=text)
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
