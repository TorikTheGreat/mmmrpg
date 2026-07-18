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

FIELDS = ["ts_iso", "ts_mono", "event", "direction", "node", "channel",
          "pki", "routing", "latency_s", "detail", "text"]


class Telemetry:
    def __init__(self, path) -> None:
        self._lock = threading.Lock()
        self._f = open(path, "a", newline="", encoding="utf-8")
        self._w = csv.DictWriter(self._f, fieldnames=FIELDS, extrasaction="ignore")
        if self._f.tell() == 0:
            self._w.writeheader()
            self._f.flush()

    def log(self, event: str, *, direction: str = "", node: str = "", channel="",
            pki="", routing: str = "", latency_s="", detail: str = "", text: str = "") -> None:
        row = {
            "ts_iso": datetime.now().isoformat(timespec="milliseconds"),
            "ts_mono": f"{time.monotonic():.3f}",
            "event": event, "direction": direction, "node": node, "channel": channel,
            "pki": pki, "routing": routing, "latency_s": latency_s,
            "detail": detail, "text": text,
        }
        with self._lock:
            self._w.writerow(row)
            self._f.flush()

    def close(self) -> None:
        with self._lock:
            try:
                self._f.close()
            except Exception:
                pass
