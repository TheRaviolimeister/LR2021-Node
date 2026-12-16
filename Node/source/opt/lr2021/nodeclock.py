"""Uhr der Node: Der Pi hat keine Batterie-Uhr. Ohne Internet stellt sie sich nach GPS, nach einem Uhrenbaustein am
I²C-Anschluss (i2cdev.py) oder nach der App.

Vorrang: Internet (systemd-timesyncd) vor GPS vor Uhrenbaustein vor App. Wartezeiten im Dienst laufen über mono(), damit ein Sprung
der Uhr sie nicht durcheinanderbringt.
"""
import logging
import os
import subprocess
import threading
import time

log = logging.getLogger("lr2021d.uhr")

mono = time.monotonic
NTP_FLAG = "/run/systemd/timesync/synchronized"      # legt systemd-timesyncd nach dem ersten Abgleich an
MIN_T, MAX_T = 1796083200, 2208988800                # 01.12.2026 … 01.01.2040, alles andere ist unglaubwürdig
RANK = {"app": 1, "rtc": 2, "gps": 3}
NAMES = {"app": "App", "rtc": "Uhrenbaustein", "gps": "GPS"}
HOLD_S = 24 * 3600                                    # so lange gilt eine bessere Quelle, auch wenn sie ausfällt
TOLERANCE_S = 2.0


class NodeClock:
    def __init__(self):
        self.src = None            # "app" | "rtc" | "gps" – womit zuletzt gestellt oder bestätigt wurde
        self.at = 0.0              # mono() dazu
        self.listeners = []        # Funktion(delta_s, wall_alt) nach dem ersten Stellen seit Dienststart
        self.lock = threading.Lock()

    def ntp(self):
        return os.path.exists(NTP_FLAG)

    @property
    def source(self):
        return "internet" if self.ntp() else self.src

    @property
    def trusted(self):
        return self.source is not None

    def _set(self, t):
        time.clock_settime(time.CLOCK_REALTIME, t)

    def offer(self, src, epoch):
        """Zeit einer Quelle anbieten. Gibt True zurück, wenn die Uhr danach auf dieser Quelle beruht."""
        if not MIN_T <= epoch <= MAX_T:
            return False
        with self.lock:
            if self.ntp():
                return False
            if self.src and RANK[src] < RANK[self.src] and mono() - self.at < HOLD_S:
                return False
            first = self.src is None
            old = time.time()
            delta = epoch - old
            if abs(delta) > TOLERANCE_S:
                try:
                    self._set(epoch)
                except OSError as e:
                    log.warning("Uhr lässt sich nicht stellen: %s", e)
                    return False
                log.info("Uhr nach %s gestellt (%+.0f s)", NAMES[src], delta)
            self.src, self.at = src, mono()
        if abs(delta) > TOLERANCE_S:
            if first:
                for f in list(self.listeners):
                    try:
                        f(delta, old)
                    except Exception:
                        log.exception("Uhr: gespeicherte Zeiten berichtigen")
            # gleich sichern, damit die Zeit nach einem Stromausfall ungefähr stimmt
            try:
                subprocess.Popen(["systemctl", "start", "--no-block", "fake-hwclock-save.service"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).wait(10)
            except (OSError, subprocess.TimeoutExpired):
                pass
        return True


CLOCK = NodeClock()
