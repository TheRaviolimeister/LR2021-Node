"""Anzeige auf einem kleinen OLED am I²C-Anschluss der Node (SSD1306/SSD1315 oder SH1106, 128×64).

Seiten (Einstellung „pages“ des Geräts): over Übersicht, clock Uhr, msg letzte Nachricht, radio Funk,
sens Messwerte, conn Verbindung. Braucht python3-pil und die DejaVu-Schriften (im Node-Image enthalten).
"""
import logging
import time

import nodelang
from nodeclock import CLOCK, mono

log = logging.getLogger("lr2021d.oled")

W, H = 128, 64
PAGES = ("over", "clock", "msg", "radio", "sens", "conn")
FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
# Takt, Zeilen, Versatz, Startzeile, Ladungspumpe, (Seitenmodus,) COM-Pins, Vorladung, VCOMH, Bild aus dem Speicher, normal
INIT_1306 = (0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40, 0x8D, 0x14, 0x20, 0x02, 0xDA, 0x12, 0xD9, 0xF1, 0xDB, 0x40,
             0xA4, 0xA6, 0x2E)
INIT_1106 = (0xD5, 0x80, 0xA8, 0x3F, 0xD3, 0x00, 0x40, 0xAD, 0x8B, 0xDA, 0x12, 0xD9, 0xF1, 0xDB, 0x40, 0xA4, 0xA6)
BRIGHT = (0x01, 0x40, 0xCF)

EN = {
    "Knoten": "nodes", "keine Nachricht": "no messages", "Uhr nicht gestellt": "clock not set", "Empfang": "received",
    "Rauschen": "noise", "nichts empfangen": "nothing received", "nicht verbunden": "not connected",
    "keine Messwerte": "no readings", "App verbunden": "app connected", "App nicht verbunden": "no app connected",
    "kein Signal": "no signal", "sucht": "searching", "Nachricht": "Message", "privat": "private",
    "Verbindung": "Connection", "Funk": "Radio", "Messwerte": "Sensors", "Anzeige ok": "Display OK",
    "Mo": "Mon", "Di": "Tue", "Mi": "Wed", "Do": "Thu", "Fr": "Fri", "Sa": "Sat", "So": "Sun",
}
UNITS = {"temp": ("%.1f °C", 1), "hum": ("%.0f %%", 1), "press": ("%.0f hPa", 1), "lux": ("%.0f lx", 1),
         "volt": ("%.2f V", 1), "curr": ("%.0f mA", 1), "pct": ("%.0f %%", 1)}


class Display:
    def __init__(self, hub, dev):
        self.hub, self.dev, self.o = hub, dev, {}
        self.frame = None                  # zuletzt geschriebenes Bild (8 Seiten à 128 Byte), None = alles neu
        self.drawn = None
        self.lit = False
        self.page, self.sub = 0, 0
        self.page_at = -1e9
        self.active = mono()               # letzter Anlass, das Display anzulassen
        self.manual_off = False
        self.wake_until = 0.0
        self.test_until = 0.0
        self.msg_until = 0.0
        self.init_at = -1e9
        self.contrast = None
        self.bus = None
        self.fonts = {}
        self.subs = 1

    def configure(self, dev):
        self.dev, self.o = dev, dev.get("opts") or {}
        self.sh = dev["type"] == "sh1106"
        pages = [p for p in (self.o.get("pages") or PAGES) if p in PAGES]
        self.pages = pages or ["over"]
        self.page = min(self.page, len(self.pages) - 1)
        self.frame, self.contrast = None, None
        self.active = mono()
        self.manual_off = False

    # ------------------------------------------------------------ Bedienung
    def step(self, n):
        was = self.lit
        self.wake()
        if was:
            self.msg_until = 0
            self.page, self.sub, self.page_at = (self.page + n) % len(self.pages), 0, mono()

    def wake(self):
        self.manual_off = False
        self.active = mono()
        self.wake_until = mono() + 60

    def toggle(self):
        if self.lit:
            self.manual_off = True
        else:
            self.wake()

    def on_message(self):
        self.active = mono()
        if self.o.get("msg_now", True):
            self.msg_until, self.sub, self.page_at = mono() + 25, 0, mono()

    def test(self):
        self.test_until = mono() + 8
        self.frame = None

    # ------------------------------------------------------------ Hardware
    def cmd(self, *c):
        self.bus.xfer(self.dev["addr"], bytes((0,) + c))

    def off(self):
        if self.bus:
            try:
                self.cmd(0xAE)
            except OSError:
                pass
        self.lit = False

    def _init(self):
        self.cmd(*(INIT_1106 if self.sh else INIT_1306))
        self.cmd(*((0xA0, 0xC0) if self.o.get("rotate") else (0xA1, 0xC8)))
        self.contrast = None
        self.init_at = mono()

    def _bright(self):
        b = int(self.o.get("bright", 1))
        if self.o.get("auto_dim"):
            lux = self.hub.lux()
            if lux is not None:
                b = 0 if lux < 5 else min(b, 1) if lux < 100 else b
        c = BRIGHT[max(0, min(2, b))]
        if c != self.contrast:
            self.cmd(0x81, c)
            self.contrast = c

    def show(self, im):
        from PIL import Image
        b = im.transpose(Image.Transpose.TRANSPOSE).tobytes("raw", "1;R")      # je Spalte 8 Byte, oberster Punkt = Bit 0
        new = [b[pg::8] for pg in range(8)]
        col = 2 if self.sh else 0
        for pg in range(8):
            if self.frame is None or self.frame[pg] != new[pg]:
                self.cmd(0xB0 | pg, col & 0xF, 0x10 | col >> 4)
                self.bus.xfer(self.dev["addr"], b"\x40" + new[pg])
        self.frame = new

    # ------------------------------------------------------------ Ablauf
    def want_on(self, now):
        if now < self.test_until:
            return True
        if self.manual_off:
            return False
        if now < self.wake_until:
            return True
        a, b = self.o.get("night_from"), self.o.get("night_to")
        if a is not None and b is not None and a != b and CLOCK.trusted:
            h = self.local().tm_hour
            if (a <= h < b) if a < b else (h >= a or h < b):
                return False
        mins = int(self.o.get("sleep_min") or 0)
        return not mins or now - self.active < mins * 60

    def local(self):
        tz = self.hub.box.settings.get("tz_min") or 0
        return time.gmtime(time.time() + tz * 60)

    def tick(self, bus, fresh):
        self.bus = bus
        now = mono()
        if fresh or now - self.init_at > 60:
            # regelmäßig alles neu: nach einem kurzen Aussetzer bliebe das Display sonst dunkel oder zeigte Unsinn
            self.frame = None
            if fresh:
                self.lit = False
            self._init()
            if self.lit:
                self.cmd(0xAF)
        else:
            self.cmd(0xE3)                           # NOP: antwortet es noch?
        if not self.want_on(now):
            if self.lit:
                self.cmd(0xAE)
                self.lit = False
            return
        self._bright()
        dwell = max(2, int(self.o.get("page_s") or 6))
        if now < self.test_until:
            name = "test"
        elif now < self.msg_until:
            name = "msg"
            if now - self.page_at >= dwell and self.subs > 1:
                self.page_at, self.sub = now, (self.sub + 1) % self.subs
        else:
            if now - self.page_at >= dwell:
                self.page_at = now
                if self.sub + 1 < self.subs and self.pages[self.page] in ("msg", "sens"):
                    self.sub += 1
                else:
                    self.page, self.sub = (self.page + 1) % len(self.pages), 0
            name = self.pages[self.page]
        key = (nodelang.lang(), name, self.page, self.sub, int(now), len(self.hub.msgs))
        if key != self.drawn or self.frame is None:          # höchstens einmal je Sekunde neu zeichnen
            self.drawn = key
            self.show(self.render(name))
        if not self.lit:
            self.cmd(0xAF)
            self.lit = True

    # ------------------------------------------------------------ Zeichnen
    def tr(self, s):
        return s if nodelang.lang() == "de" else EN.get(s, s)

    def font(self, size, bold=False):
        k = (size, bold)
        if k not in self.fonts:
            from PIL import ImageFont
            try:
                self.fonts[k] = ImageFont.truetype(FONT_DIR + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"), size)
            except OSError:
                self.fonts[k] = ImageFont.load_default(size)
        return self.fonts[k]

    def render(self, name):
        from PIL import Image, ImageDraw
        im = Image.new("1", (W, H), 0)
        d = ImageDraw.Draw(im)
        d.fontmode = "1"
        self.subs = 1
        getattr(self, "_p_" + name)(d)
        return im

    def fit(self, d, s, font, w=W):
        s = "".join(c for c in str(s) if ord(c) < 0x2500 and c >= " ")      # Emojis kann die Schrift nicht
        if d.textlength(s, font=font) <= w:
            return s
        while s and d.textlength(s + "…", font=font) > w:
            s = s[:-1]
        return s.rstrip() + "…"

    def wrap(self, d, s, font, w=W):
        lines = []
        for part in str(s).replace("\r", "").split("\n"):
            cur = ""
            for word in "".join(c for c in part if ord(c) < 0x2500 and c >= " ").split(" "):
                while d.textlength(word, font=font) > w:          # sehr langes Wort (Link) hart trennen
                    n = len(word)
                    while n > 1 and d.textlength((cur + " " if cur else "") + word[:n], font=font) > w:
                        n -= 1
                    if n <= 1 and cur:
                        lines.append(cur)
                        cur = ""
                        continue
                    lines.append((cur + " " if cur else "") + word[:n])
                    cur, word = "", word[n:]
                t = (cur + " " if cur else "") + word
                if d.textlength(t, font=font) <= w:
                    cur = t
                else:
                    lines.append(cur)
                    cur = word
            lines.append(cur)
        return lines or [""]

    def head(self, d, title, right=""):
        f = self.font(10, True)
        rw = d.textlength(right, font=self.font(10)) if right else 0
        d.text((0, -1), self.fit(d, title, f, W - rw - 4), font=f, fill=1)
        if right:
            d.text((W - rw, -1), right, font=self.font(10), fill=1)
        d.line((0, 12, W - 1, 12), fill=1)

    def hm(self, t=None):
        if t is None and not CLOCK.trusted:
            return "--:--"
        tz = self.hub.box.settings.get("tz_min") or 0
        return time.strftime("%H:%M", time.gmtime((time.time() if t is None else t) + tz * 60))

    def name(self):
        s = self.hub.box.settings
        return (s.get("mesh") or {}).get("long") or s.get("name") or "RavCom"

    def _p_test(self, d):
        d.rectangle((0, 0, W - 1, H - 1), outline=1)
        d.text((W // 2, 20), "RavCom", font=self.font(20, True), fill=1, anchor="mm")
        d.text((W // 2, 42), self.tr("Anzeige ok"), font=self.font(12), fill=1, anchor="mm")
        d.text((W // 2, 55), "I²C 0x%02X" % self.dev["addr"], font=self.font(9), fill=1, anchor="mm")

    def _p_over(self, d):
        self.head(d, self.name(), self.hm())
        st = self.hub.box.mesh.status()
        f = self.font(10)
        d.text((0, 15), "%d" % st["nodes"], font=self.font(22, True), fill=1)
        x = d.textlength("%d" % st["nodes"], font=self.font(22, True)) + 4
        d.text((x, 26), self.tr("Knoten"), font=f, fill=1)
        b = self.hub.battery()
        if b:
            s = "%.0f %%" % b[0] if b[0] is not None else "%.2f V" % b[1]
            d.text((W, 26), s, font=f, fill=1, anchor="ra")
        last = [v for v in self.hub.rx.values() if v]
        if last:
            rssi, snr, t = max(last, key=lambda v: v[2])
            s = "%s %.0f dBm · %s" % (self.tr("Empfang"), rssi, self.ago(t))
        else:
            s = self.tr("nichts empfangen")
        d.text((0, 41), self.fit(d, s, f), font=f, fill=1)
        m = self.hub.msgs[-1] if self.hub.msgs else None
        s = "%s: %s" % (m["who"], m["text"]) if m and self._may(m) else self.tr("keine Nachricht")
        d.text((0, 52), self.fit(d, s.replace("\n", " "), f), font=f, fill=1)

    def ago(self, t):
        s = max(0, int(mono() - t))
        return "%d s" % s if s < 60 else "%d min" % (s // 60) if s < 3600 else "%d h" % (s // 3600)

    def _p_clock(self, d):
        if not CLOCK.trusted:
            d.text((W // 2, 24), "--:--", font=self.font(30, True), fill=1, anchor="mm")
            d.text((W // 2, 54), self.tr("Uhr nicht gestellt"), font=self.font(10), fill=1, anchor="mm")
            return
        t = self.local()
        d.text((W // 2, 24), time.strftime("%H:%M", t), font=self.font(38, True), fill=1, anchor="mm")
        wd = self.tr(("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")[t.tm_wday])
        d.text((W // 2, 56), "%s %s" % (wd, time.strftime("%d.%m.%Y", t)), font=self.font(11), fill=1, anchor="mm")

    def _may(self, m):
        return not m["dm"] or self.o.get("show_dm", True)

    def _p_msg(self, d):
        ms = [m for m in self.hub.msgs if self._may(m)]
        if not ms:
            self.head(d, self.tr("Nachricht"), self.hm())
            d.text((W // 2, 38), self.tr("keine Nachricht"), font=self.font(10), fill=1, anchor="mm")
            return
        m = ms[-1]
        who = m["who"] + (" (%s)" % self.tr("privat") if m["dm"] else "")
        self.head(d, who, self.hm(m["t"]) if CLOCK.trusted else "")
        f = self.font(10)
        lines = self.wrap(d, m["text"], f)
        per = 4
        self.subs = (len(lines) + per - 1) // per
        self.sub = min(self.sub, self.subs - 1)
        for i, ln in enumerate(lines[self.sub * per:(self.sub + 1) * per]):
            d.text((0, 14 + i * 12), ln, font=f, fill=1)
        if self.sub + 1 < self.subs:
            d.text((W, 51), "…", font=f, fill=1, anchor="ra")

    def _p_radio(self, d):
        self.head(d, self.tr("Funk"), self.hm())
        f, y = self.font(9), 14
        radio = self.hub.box.settings.get("radio") or {}
        for role in ("A", "B"):
            link = self.hub.box.hub.links.get(role)
            c = radio.get(role) or {}
            mhz = "%.3f MHz" % (c["freq_hz"] / 1e6) if c.get("freq_hz") else "–"
            if link is None or getattr(link, "port", None) is None:
                d.text((0, y), "%s  %s" % (role, self.tr("nicht verbunden")), font=f, fill=1)
                y += 25
                continue
            d.text((0, y), "%s  %s" % (role, mhz), font=self.font(9, True), fill=1)
            v = self.hub.rx.get(role)
            n = self.hub.noise.get(role)
            s = "%.0f dBm" % v[0] if v else "–"
            if n is not None:
                s += "  %s %.0f" % (self.tr("Rauschen"), n)
            d.text((0, y + 12), self.fit(d, s, f), font=f, fill=1)
            y += 25

    def _p_sens(self, d):
        self.head(d, self.tr("Messwerte"), self.hm())
        rows = []
        for s, v in self.hub.sensors():
            if s.dev["opts"].get("show", True) is False:
                continue
            for k, x in v.items():
                if s.kind == "clock" and not s.dev["opts"].get("mesh"):
                    continue                              # Temperatur des Uhrenbausteins interessiert kaum
                if k == "value":
                    t = ("%.*f %s" % (int(s.dev["opts"].get("digits", 1)), x, s.dev["opts"].get("unit") or "")).strip()
                else:
                    t = UNITS[k][0] % x
                rows.append((s.dev["name"] or s.dev["type"].upper(), t))
        f = self.font(10)
        if not rows:
            d.text((W // 2, 38), self.tr("keine Messwerte"), font=f, fill=1, anchor="mm")
            return
        per = 4
        self.subs = (len(rows) + per - 1) // per
        self.sub = min(self.sub, self.subs - 1)
        for i, (n, t) in enumerate(rows[self.sub * per:(self.sub + 1) * per]):
            tw = d.textlength(t, font=f)
            d.text((0, 14 + i * 12), self.fit(d, n, f, W - tw - 4), font=f, fill=1)
            d.text((W - tw, 14 + i * 12), t, font=f, fill=1)

    def _p_conn(self, d):
        self.head(d, self.tr("Verbindung"), self.hm())
        box = self.hub.box
        f = self.font(10)
        gps = getattr(box.hub, "gps", None)
        fix = getattr(gps, "fix", None) or {}
        if gps is None or getattr(gps, "port", None) is None:
            g = "GPS: " + self.tr("nicht verbunden")
        elif fix.get("valid"):
            g = "GPS: ok" + (", %d Sat." % fix["sats"] if isinstance(fix.get("sats"), int) else "")
        else:
            g = "GPS: " + self.tr("sucht")
        rows = ["WLAN %s" % getattr(box.node, "ssid", "–"), "10.42.0.1", g,
                self.tr("App verbunden") if box.clients else self.tr("App nicht verbunden")]
        for i, s in enumerate(rows):
            d.text((0, 14 + i * 12), self.fit(d, s, f), font=f, fill=1)
