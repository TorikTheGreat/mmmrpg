"""Structured CSV telemetry for the mesh: one timestamped row per event
(received message, transmission, ACK, chapter change), for offline
troubleshooting and tuning the RF parameters after a playtest.

Thread-safe: the meshtastic reader thread (receives, ACK callbacks) and the
main loop (sends, chapter changes) both write. Rows are flushed immediately so
a crash never loses the tail. Multi-line message text is CSV-quoted, so a row
stays a row.
"""

from __future__ import annotations

import csv
import threading
import time
from datetime import datetime
from pathlib import Path

# snr/rssi/hops/relay are first-class columns, not free text in `detail`: they are
# what post-playtest analysis actually filters on (the tx-power rule triggers
# on RSSI, `scripts/calibrate.py` reasons per hop count), and a column can be plotted
# straight from the CSV while a "snr=9.5 rssi=-28" string has to be parsed.
FIELDS = ["ts_iso", "ts_mono", "event", "direction", "node", "channel",
          "pki", "routing", "latency_s", "snr", "rssi", "hops", "relay", "detail", "text"]


class Telemetry:
    """Append-only CSV writer for RF events; one instance per session.

    Kept deliberately dumb (no buffering, no schema logic beyond the header
    check) so a crash can never cost more than the row being written."""

    def __init__(self, path) -> None:
        self._lock = threading.Lock()
        _rotate_if_schema_changed(path)
        self._file = open(path, "a", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._file, fieldnames=FIELDS, extrasaction="ignore")
        if self._file.tell() == 0:
            self._writer.writeheader()
            self._file.flush()

    def log(self, event: str, *, direction: str = "", node: str = "", channel="",
            pki="", routing: str = "", latency_s="", snr="", rssi="", hops="", relay="",
            detail: str = "", text: str = "") -> None:
        row = {
            "ts_iso": datetime.now().isoformat(timespec="milliseconds"),
            "ts_mono": f"{time.monotonic():.3f}",
            "event": event, "direction": direction, "node": node, "channel": channel,
            "pki": pki, "routing": routing, "latency_s": latency_s,
            "snr": snr, "rssi": rssi, "hops": hops, "relay": relay,
            "detail": detail, "text": text,
        }
        with self._lock:
            self._writer.writerow(row)
            self._file.flush()

    def close(self) -> None:
        with self._lock:
            try:
                self._file.close()
            except Exception:
                pass


def _rotate_if_schema_changed(path) -> None:
    """Move an existing CSV aside when its header no longer matches FIELDS.

    We append across sessions, so after a schema change the old header would
    silently mislabel every new row. The old file is kept (renamed `.old`),
    never thrown away — it is playtest data.
    """
    p = Path(path)
    try:
        with p.open("r", encoding="utf-8", newline="") as f:
            header = next(csv.reader(f), None)
    except (OSError, UnicodeDecodeError):
        return                        # no file (or unreadable): nothing to rotate
    if header is not None and header != FIELDS:
        # never onto an earlier `.old`: that would throw its playtest away
        target, n = p.with_name(p.name + ".old"), 1
        while target.exists():
            target, n = p.with_name(f"{p.name}.old{n}"), n + 1
        p.replace(target)
