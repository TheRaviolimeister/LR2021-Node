#!/usr/bin/env python3
"""Meshtastic auf der Node: die Node ist auch ohne App ein vollwertiger Teilnehmer im Meshtastic-Netz.

  * leitet Pakete weiter wie die Meshtastic-Firmware („managed flooding“: wer schwach empfängt, sendet früher;
    hört man vorher eine Wiederholung, entfällt die eigene)
  * bestätigt Direktnachrichten an die Node (auch Ende-zu-Ende/PKI verschlüsselte)
  * beantwortet Anfragen nach Visitenkarte, Position und Telemetrie, fragt unbekannte Knoten nach ihrer Visitenkarte
  * sendet regelmäßig Visitenkarte, Position (GPS der Node oder feste Position aus der App) und Telemetrie
  * merkt sich die gehörten Knoten mit ihren öffentlichen Schlüsseln (nodes.json)
  * Band-Brücke (Einstellung „bridge“, Standard aus): Pakete zwischen beiden Modulen (868 ↔ 433 MHz) weiterreichen,
    nur wenn beide Module verschlüsselt arbeiten (kein Amateurfunk-Betrieb, 868 MHz bleibt immer verschlüsselt)

Die Einstellungen kommen von der App (Postfach-Einstellung „mesh“). Solange die App über die Node verbunden ist,
übernimmt die Node diese Aufgaben und die App sendet sie nicht selbst. Paketformat und Verschlüsselung wie
App/source/lib/mesh/meshtastic.dart und pki.dart. Nur Python-Standardbibliothek (AES und X25519 in reinem Python,
schnelleres „cryptography“ wird benutzt, falls vorhanden).
"""
import base64
import hashlib
import json
import logging
import os
import random
import struct
import threading
import time

from nodeclock import CLOCK, mono

log = logging.getLogger("lr2021d.mesh")

BROADCAST = 0xFFFFFFFF
DEFAULT_PSK = bytes([0xd4, 0xf1, 0xbb, 0x3a, 0x20, 0x29, 0x07, 0x59, 0xf0, 0xbc, 0xff, 0xab, 0xcf, 0x4e, 0x69, 0x01])
PORT_TEXT, PORT_POSITION, PORT_NODEINFO, PORT_ROUTING, PORT_TELEMETRY = 1, 3, 4, 5, 67
PKI_OVERHEAD = 12
ROLE_IDS = {"client": 0, "client_mute": 1, "router": 2}
HW_PRIVATE = 255


# ============================================================== AES
def _xt(a):
    a <<= 1
    return (a ^ 0x11B) if a & 0x100 else a


def _make_sbox():
    sbox = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)       # p * 3
        q ^= q << 1                                                 # q / 3
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        r = lambda v, s: ((v << s) | (v >> (8 - s))) & 0xFF
        sbox[p] = q ^ r(q, 1) ^ r(q, 2) ^ r(q, 3) ^ r(q, 4) ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


_S = _make_sbox()
_SHIFT = [(i % 4) + 4 * ((i // 4 + i % 4) % 4) for i in range(16)]
_X2 = [_xt(i) & 0xFF for i in range(256)]


class _PyAes:
    def __init__(self, key):
        key = bytes(key)
        nk = len(key) // 4
        if nk not in (4, 6, 8):
            raise ValueError("AES-Schlüssel muss 16, 24 oder 32 Byte lang sein")
        nr = nk + 6
        w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
        rcon = 1
        for i in range(nk, 4 * (nr + 1)):
            t = list(w[i - 1])
            if i % nk == 0:
                t = [_S[b] for b in t[1:] + t[:1]]
                t[0] ^= rcon
                rcon = _xt(rcon) & 0xFF
            elif nk > 6 and i % nk == 4:
                t = [_S[b] for b in t]
            w.append([a ^ b for a, b in zip(w[i - nk], t)])
        self.rk = [sum(w[4 * r:4 * r + 4], []) for r in range(nr + 1)]
        self.nr = nr

    def encrypt(self, block):
        s = [b ^ k for b, k in zip(block, self.rk[0])]
        for rnd in range(1, self.nr + 1):
            s = [_S[s[j]] for j in _SHIFT]
            if rnd != self.nr:
                t = []
                for c in range(0, 16, 4):
                    a0, a1, a2, a3 = s[c], s[c + 1], s[c + 2], s[c + 3]
                    x = a0 ^ a1 ^ a2 ^ a3
                    t += [a0 ^ x ^ _X2[a0 ^ a1], a1 ^ x ^ _X2[a1 ^ a2], a2 ^ x ^ _X2[a2 ^ a3], a3 ^ x ^ _X2[a3 ^ a0]]
                s = t
            s = [b ^ k for b, k in zip(s, self.rk[rnd])]
        return bytes(s)


def aes_block(key):
    """Funktion, die einen 16-Byte-Block mit [key] verschlüsselt (AES-ECB)."""
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        enc = Cipher(algorithms.AES(bytes(key)), modes.ECB()).encryptor()
        return lambda b: enc.update(bytes(b))
    except Exception:
        return _PyAes(key).encrypt


def aes_ctr(key, nonce, data):
    """AES-CTR wie in Meshtastic (Zähler big-endian über alle 16 Byte)."""
    enc = aes_block(key)
    ctr = int.from_bytes(nonce, "big")
    out = bytearray()
    for i in range(0, len(data), 16):
        ks = enc(ctr.to_bytes(16, "big"))
        out += bytes(a ^ b for a, b in zip(data[i:i + 16], ks))
        ctr = (ctr + 1) & ((1 << 128) - 1)
    return bytes(out)


# ---------------------------------------------------------------- AES-CCM (RFC 3610), L = 2
def _cbc_mac(enc, nonce13, m, aad, plain):
    b0 = bytes([(0x40 if aad else 0) | (((m - 2) // 2) << 3) | 1]) + bytes(nonce13) + struct.pack(">H", len(plain))
    x = enc(b0)
    blocks = b""
    if aad:
        a = struct.pack(">H", len(aad)) + bytes(aad)
        blocks += a + bytes(-len(a) % 16)
    blocks += bytes(plain) + bytes(-len(plain) % 16)
    for i in range(0, len(blocks), 16):
        x = enc(bytes(p ^ q for p, q in zip(x, blocks[i:i + 16])))
    return x[:m]


def _ccm_ctr(enc, nonce13, i):
    return enc(bytes([1]) + bytes(nonce13) + struct.pack(">H", i))


def _ccm_crypt(enc, nonce13, data):
    out = bytearray()
    for i in range(0, len(data), 16):
        ks = _ccm_ctr(enc, nonce13, i // 16 + 1)
        out += bytes(a ^ b for a, b in zip(data[i:i + 16], ks))
    return bytes(out)


def ccm_encrypt(key, nonce13, plain, m=8, aad=b""):
    enc = aes_block(key)
    t = _cbc_mac(enc, nonce13, m, aad, plain)
    s0 = _ccm_ctr(enc, nonce13, 0)
    return _ccm_crypt(enc, nonce13, plain), bytes(a ^ b for a, b in zip(t, s0))


def ccm_decrypt(key, nonce13, cipher, tag, aad=b""):
    enc = aes_block(key)
    plain = _ccm_crypt(enc, nonce13, cipher)
    t = _cbc_mac(enc, nonce13, len(tag), aad, plain)
    s0 = _ccm_ctr(enc, nonce13, 0)
    diff = 0
    for a, b, c in zip(t, s0, tag):
        diff |= (a ^ b) ^ c
    return plain if diff == 0 else None


# ============================================================== X25519 (RFC 7748)
_P = 2 ** 255 - 19
_A24 = 121665


def clamp(k):
    k = bytearray(k)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return bytes(k)


def x25519(scalar, u):
    k = int.from_bytes(clamp(scalar), "little")
    ub = bytearray(u)
    ub[31] &= 127
    x1 = int.from_bytes(ub, "little") % _P
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = kt
        a, b = (x2 + z2) % _P, (x2 - z2) % _P
        aa, bb = a * a % _P, b * b % _P
        e = (aa - bb) % _P
        c, d = (x3 + z3) % _P, (x3 - z3) % _P
        da, cb = d * a % _P, c * b % _P
        x3 = (da + cb) ** 2 % _P
        z3 = x1 * (da - cb) ** 2 % _P
        x2 = aa * bb % _P
        z2 = e * (aa + _A24 * e) % _P
    if swap:
        x2, z2 = x3, z3
    return (x2 * pow(z2, _P - 2, _P) % _P).to_bytes(32, "little")


def public_key(priv):
    return x25519(priv, bytes([9]) + bytes(31))


def shared_key(priv, peer_pub):
    s = x25519(priv, peer_pub)
    if not any(s):
        raise ValueError("ungültiger öffentlicher Schlüssel")
    return hashlib.sha256(s).digest()


def _pki_nonce(pid, frm, extra):
    return struct.pack("<III", pid & 0xFFFFFFFF, extra & 0xFFFFFFFF, frm & 0xFFFFFFFF) + b"\x00"


def pki_encrypt(key, pid, frm, data, extra=None):
    extra = random.getrandbits(31) if extra is None else extra
    c, tag = ccm_encrypt(key, _pki_nonce(pid, frm, extra), data)
    return c + tag + struct.pack("<I", extra)


def pki_decrypt(key, pid, frm, enc):
    if len(enc) <= PKI_OVERHEAD:
        return None
    n = len(enc) - PKI_OVERHEAD
    extra = struct.unpack("<I", enc[n + 8:n + 12])[0]
    return ccm_decrypt(key, _pki_nonce(pid, frm, extra), enc[:n], enc[n:n + 8])


# ============================================================== protobuf (nur was gebraucht wird)
def _varint(n):
    n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


class Pb:
    def __init__(self):
        self.b = bytearray()

    def varint(self, f, v):
        self.b += _varint(f << 3) + _varint(v)
        return self

    def bytes(self, f, data):
        data = data.encode() if isinstance(data, str) else bytes(data)
        self.b += _varint(f << 3 | 2) + _varint(len(data)) + data
        return self

    def fixed32(self, f, v):
        self.b += _varint(f << 3 | 5) + struct.pack("<I", v & 0xFFFFFFFF)
        return self

    def float32(self, f, v):
        self.b += _varint(f << 3 | 5) + struct.pack("<f", v)
        return self

    def out(self):
        return bytes(self.b)


def pb_parse(data):
    """Liste von (Feld, Typ, Wert) – Wert ist int (Typ 0/5) oder bytes (Typ 2)."""
    out, i, n = [], 0, len(data)

    def rv():
        nonlocal i
        v = s = 0
        while True:
            if i >= n or s > 63:
                raise ValueError("varint")
            b = data[i]
            i += 1
            v |= (b & 0x7F) << s
            s += 7
            if not b & 0x80:
                return v

    while i < n:
        key = rv()
        f, wt = key >> 3, key & 7
        if wt == 0:
            out.append((f, 0, rv()))
        elif wt == 1:
            out.append((f, 1, struct.unpack("<Q", data[i:i + 8])[0]))
            i += 8
        elif wt == 2:
            ln = rv()
            if i + ln > n:
                raise ValueError("Länge")
            out.append((f, 2, bytes(data[i:i + ln])))
            i += ln
        elif wt == 5:
            out.append((f, 5, struct.unpack("<I", data[i:i + 4])[0]))
            i += 4
        else:
            raise ValueError("Typ %d" % wt)
    return out


def pb_get(fields, f, default=None):
    for x in fields:
        if x[0] == f:
            return x[2]
    return default


def _s32(v):
    return v - (1 << 32) if v >= 1 << 31 else v


# ============================================================== Kanäle und Pakete
def expand_psk(psk):
    if not psk:
        return b""
    if len(psk) == 1:
        if psk[0] == 0:
            return b""
        k = bytearray(DEFAULT_PSK)
        k[15] = (k[15] + psk[0] - 1) & 0xFF
        return bytes(k)
    if len(psk) < 16:
        return bytes(psk) + bytes(16 - len(psk))
    if 16 < len(psk) < 32:
        return bytes(psk) + bytes(32 - len(psk))
    return bytes(psk[:32])


class Channel:
    def __init__(self, name, psk_b64):
        self.name = name or "LongFast"
        try:
            self.psk = base64.b64decode(psk_b64.strip())
        except Exception:
            self.psk = b""
        self.key = expand_psk(self.psk)
        h = 0
        for b in self.name.encode() + self.key:
            h ^= b
        self.hash = h & 0xFF

    def plain(self):
        return Channel(self.name, "AA==")


def _nonce(pid, frm):
    return struct.pack("<IIII", pid & 0xFFFFFFFF, 0, frm & 0xFFFFFFFF, 0)


class Packet:
    def __init__(self, raw):
        self.dest, self.frm, self.id, self.flags, self.chash, self.next_hop, self.relay = struct.unpack("<IIIBBBB", raw[:16])
        self.raw = bytes(raw)
        self.enc = bytes(raw[16:])
        self.port = None
        self.payload = b""
        self.want_response = False
        self.request_id = 0
        self.channel = None          # Kanal, mit dem entschlüsselt wurde
        self.channel_index = 0
        self.pki = False

    hop_limit = property(lambda self: self.flags & 7)
    hop_start = property(lambda self: self.flags >> 5)
    want_ack = property(lambda self: bool(self.flags & 8))
    via_mqtt = property(lambda self: bool(self.flags & 16))
    broadcast = property(lambda self: self.dest == BROADCAST)

    @property
    def looks_pki(self):
        return self.chash == 0 and not self.broadcast and len(self.enc) > PKI_OVERHEAD

    def _data(self, plain):
        try:
            f = pb_parse(plain)
            port = pb_get(f, 1)
            if port is None:
                return False
            self.port = port
            self.payload = pb_get(f, 2, b"")
            self.want_response = bool(pb_get(f, 3, 0))
            self.request_id = pb_get(f, 6, 0)
            return True
        except Exception:
            self.port = None
            return False

    def decrypt(self, channels):
        for i, ch in enumerate(channels):
            if ch.hash != self.chash:
                continue
            plain = aes_ctr(ch.key, _nonce(self.id, self.frm), self.enc) if ch.key else self.enc
            if self._data(plain):
                self.channel, self.channel_index = ch, i
                return True
        return False

    def decrypt_pki(self, key):
        plain = pki_decrypt(key, self.id, self.frm, self.enc)
        if plain is None or not self._data(plain):
            return False
        self.pki = True
        return True


def parse(raw):
    return Packet(raw) if raw and len(raw) >= 16 else None


def build(frm, pid, channel, port, payload, dest=BROADCAST, hop_limit=3, want_ack=False, want_response=False,
          request_id=0, pki_key=None):
    d = Pb().varint(1, port).bytes(2, payload)
    if want_response:
        d.varint(3, 1)
    if request_id:
        d.fixed32(6, request_id)
    data = d.out()
    if pki_key is not None:
        enc = pki_encrypt(pki_key, pid, frm, data)
    elif channel.key:
        enc = aes_ctr(channel.key, _nonce(pid, frm), data)
    else:
        enc = data
    hl = hop_limit & 7
    flags = hl | (8 if want_ack else 0) | (hl << 5)
    return struct.pack("<IIIBBBB", dest, frm, pid, flags, 0 if pki_key is not None else channel.hash, 0, frm & 0xFF) + enc


def node_id(num):
    return "!%08x" % (num & 0xFFFFFFFF)


def _cut(s, n):
    b = s.encode()[:n]
    return b.decode("utf-8", "ignore")


def user_payload(num, long_name, short_name, licensed=False, role=0, pub=None):
    w = Pb().bytes(1, node_id(num)).bytes(2, _cut(long_name, 39)).bytes(3, _cut(short_name, 4)).varint(5, HW_PRIVATE)
    if licensed:
        w.varint(6, 1)
    if role:
        w.varint(7, role)
    if pub and len(pub) == 32:
        w.bytes(8, pub)
    return w.out()


def position_payload(lat, lon, alt=None, precision=32):
    def q(v):
        i = round(v * 1e7) & 0xFFFFFFFF
        if 0 < precision < 32:
            i &= (0xFFFFFFFF << (32 - precision)) & 0xFFFFFFFF
            i = (i + (1 << (31 - precision))) & 0xFFFFFFFF
        return i
    w = Pb().fixed32(1, q(lat)).fixed32(2, q(lon))
    if alt is not None and precision >= 32:
        w.varint(3, int(round(alt)) & 0xFFFFFFFF)
    if CLOCK.trusted:                            # lieber keine als eine falsche Zeit senden
        w.fixed32(4, int(time.time()))
    if precision < 32:
        w.varint(23, precision)
    return w.out()


def telemetry_payload(uptime_s=None, air_util=None, battery=None):
    """battery = (Ladung in % oder None, Spannung in V) oder None = Netzbetrieb."""
    dm = Pb()
    if battery is None:
        dm.varint(1, 101)                        # Netzbetrieb
    else:
        if battery[0] is not None:
            dm.varint(1, max(0, min(100, int(round(battery[0])))))
        dm.float32(2, battery[1])
    if air_util is not None:
        dm.float32(4, air_util)
    if uptime_s is not None:
        dm.varint(5, int(uptime_s))
    w = Pb()
    if CLOCK.trusted:
        w.fixed32(1, int(time.time()))
    return w.bytes(2, dm.out()).out()


def environment_payload(env):
    """Messwerte (temp °C, hum %, press hPa, lux) als EnvironmentMetrics."""
    em = Pb()
    for fld, k in ((1, "temp"), (2, "hum"), (3, "press"), (9, "lux")):
        if k in env:
            em.float32(fld, env[k])
    w = Pb()
    if CLOCK.trusted:
        w.fixed32(1, int(time.time()))
    return w.bytes(3, em.out()).out()


def routing_ack(error=0):
    return Pb().varint(3, error).out()


# ============================================================== Meshtastic-Teilnehmer
class MeshNode:
    """Hängt am Postfach (Mailbox): bekommt jedes empfangene Paket, sendet über dessen Warteschlangen."""

    def __init__(self, box, path=None):
        self.box = box
        self.path = path or os.path.join(box.dir, "nodes.json")
        self.lock = threading.RLock()
        self.nodes = {}
        try:
            with open(self.path) as f:
                self.nodes = json.load(f)
        except Exception:
            pass
        self.dirty = False
        self.seen = {}
        self.pending = {}
        self.asked = {}           # Knoten -> letzte eigene Visitenkarten-Anfrage
        self.answered = {}        # Knoten -> letzte Antwort auf deren Visitenkarten-Anfrage
        self.stats = {"relayed": 0, "relay_cancelled": 0, "bridged": 0, "acked": 0, "answered": 0, "sent": 0}
        self._keys = (None, None, None)       # (priv_b64, priv, pub)
        self._shared = {}
        t = mono()
        # erste Visitenkarte 1–2 min nach dem Start, Position/Telemetrie danach im eingestellten Abstand
        self.last = {"info": t - 1e9, "pos": t - 1e9, "tel": t - 1e9}
        self._first = t + 60 + random.random() * 60
        self.started = t
        self.listeners = []      # bekommen jedes entschlüsselte Paket (Meshtastic-Schnittstelle TCP 4403)
        self._saved = t

    # ---------------------------------------------------------------- Einstellungen
    @property
    def cfg(self):
        return self.box.settings.get("mesh") or {}

    def roles(self):
        """Module im Meshtastic-Betrieb: {Rolle: {"ham": bool}}."""
        c = self.cfg
        if not c.get("on") or not self.box.settings.get("num"):
            return {}
        return {r: v for r, v in (c.get("roles") or {}).items() if r in self.box.modems}

    @property
    def me(self):
        return self.box.settings.get("num") or 0

    def channels(self, ham=False):
        chs = [Channel(c.get("name", "LongFast"), c.get("psk", "AQ==")) for c in (self.cfg.get("channels") or [])]
        if not chs:
            chs = [Channel("LongFast", "AQ==")]
        return [c.plain() for c in chs] if ham else chs

    def rx_channels(self):
        chs = self.channels()
        return chs + [c.plain() for c in chs]

    def keys(self):
        b64 = self.cfg.get("priv") or ""
        if b64 != self._keys[0]:
            try:
                priv = clamp(base64.b64decode(b64))
                self._keys = (b64, priv, public_key(priv)) if len(priv) == 32 else (b64, None, None)
            except Exception:
                self._keys = (b64, None, None)
            self._shared = {}
        return self._keys[1], self._keys[2]

    def shared_for(self, num):
        priv, _ = self.keys()
        n = self.nodes.get("%08x" % num) or {}
        pub = n.get("pub")
        if not priv or not pub:
            return None
        c = self._shared.get(num)
        if c and c[0] == pub:
            return c[1]
        try:
            k = shared_key(priv, base64.b64decode(pub))
        except Exception:
            return None
        self._shared[num] = (pub, k)
        return k

    # ---------------------------------------------------------------- Senden
    def _tx(self, role, pkt, delay=0.0):
        self.stats["sent"] += 1
        self.box.queue_tx(role, pkt, delay)

    def _hop(self):
        return max(1, min(7, int(self.cfg.get("hop") or 3)))

    def _new_id(self):
        return random.getrandbits(32) or 1

    def send_nodeinfo(self, role, dest=BROADCAST, want_response=False, delay=0.0):
        ham = bool(self.roles().get(role, {}).get("ham"))
        c = self.cfg
        long_name = c.get("long") or self.box.settings.get("name") or "RavCom"
        call = (c.get("call") or "").strip().upper()
        if ham and call:
            long_name = "%s %s" % (call, long_name)
        _, pub = self.keys()
        payload = user_payload(self.me, long_name, c.get("short") or "%04x" % (self.me & 0xFFFF), licensed=ham,
                               role=ROLE_IDS.get(c.get("role"), 0), pub=None if ham else pub)
        pkt = build(self.me, self._new_id(), self.channels(ham)[0], PORT_NODEINFO, payload, dest=dest,
                    hop_limit=self._hop(), want_response=want_response)
        self._tx(role, pkt, delay)

    def position(self):
        """(lat, lon, alt) vom GPS der Node (höchstens 2 min alt), sonst die feste Position aus der App."""
        gps = getattr(getattr(self.box, "hub", None), "gps", None)
        fix = getattr(gps, "fix", None) or {}
        if fix.get("valid") and mono() - fix.get("_mono", -1e9) < 120 and "lat" in fix:
            return fix["lat"], fix["lon"], fix.get("alt")
        c = self.cfg
        if c.get("lat") is not None and c.get("lon") is not None:
            return float(c["lat"]), float(c["lon"]), c.get("alt")
        return None

    def send_position(self, role, dest=BROADCAST, delay=0.0):
        pos = self.position()
        if pos is None:
            return False
        ham = bool(self.roles().get(role, {}).get("ham"))
        payload = position_payload(pos[0], pos[1], pos[2], int(self.cfg.get("posPrec") or 32))
        self._tx(role, build(self.me, self._new_id(), self.channels(ham)[0], PORT_POSITION, payload, dest=dest,
                             hop_limit=self._hop()), delay)
        return True

    def send_telemetry(self, role, dest=BROADCAST, delay=0.0):
        ham = bool(self.roles().get(role, {}).get("ham"))
        try:
            with open("/proc/uptime") as f:
                up = float(f.read().split()[0])
        except Exception:
            up = mono() - self.started
        key = None if ham or dest == BROADCAST else self.shared_for(dest)
        i2c = getattr(self.box, "i2c", None)
        self._tx(role, build(self.me, self._new_id(), self.channels(ham)[0], PORT_TELEMETRY,
                             telemetry_payload(up, battery=i2c.battery() if i2c else None), dest=dest, hop_limit=self._hop(), pki_key=key), delay)

    def send_environment(self, env):
        """Messwerte der I²C-Sensoren an alle (primärer Kanal)."""
        for role, v in self.roles().items():
            self._tx(role, build(self.me, self._new_id(), self.channels(bool(v.get("ham")))[0], PORT_TELEMETRY,
                                 environment_payload(env), hop_limit=self._hop()))

    # ---------------------------------------------------------------- Empfang
    def on_rx(self, role, ev):
        roles = self.roles()
        if role not in roles or ev.get("crc_error"):
            return
        if bytes(ev["data"][:3]) == b"LR\x01":          # eigenes LR-Funk-Protokoll, nie als Meshtastic weiterleiten
            return
        p = parse(ev["data"])
        me = self.me
        if p is None or p.frm == me or not me:
            return
        now = mono()
        dup_key = "%d:%d" % (p.frm, p.id)
        with self.lock:
            if dup_key in self.seen:
                # auf diesem Modul schon von einem anderen gesendet: eigene Weiterleitung/Brücke dorthin entfällt
                t = self.pending.pop((dup_key, role), None)
                if t is not None:
                    t.cancel()
                    self.stats["relay_cancelled"] += 1
                return
            self.seen[dup_key] = now
        key = "%08x" % p.frm
        n = self.nodes.setdefault(key, {})
        n["heard"] = int(time.time())
        n["snr"] = ev.get("snr")
        n["rssi"] = ev.get("rssi")
        n["hops"] = p.hop_start - p.hop_limit if p.hop_start >= p.hop_limit else 0
        self.dirty = True
        ok = False
        if p.looks_pki and p.dest == me:
            sk = self.shared_for(p.frm)
            if sk is not None:
                ok = p.decrypt_pki(sk)
            else:
                self._ask_info(role, p.frm, 120)
        if not ok:
            ok = p.decrypt(self.rx_channels())
        self._maybe_relay(role, ev, p, ok, roles[role].get("ham"), dup_key)
        self._maybe_bridge(role, p, roles, dup_key)
        if not ok:
            return
        for fn in list(self.listeners):
            try:
                fn(role, p, ev)
            except Exception:
                log.exception("Meshtastic: Weitergabe")
        if not n.get("long") and p.port != PORT_NODEINFO:
            self._ask_info(role, p.frm, 6 * 3600)
        if p.port == PORT_NODEINFO:
            self._on_user(role, p, n)
        elif p.port == PORT_POSITION:
            try:
                f = pb_parse(p.payload)
                lat, lon = pb_get(f, 1), pb_get(f, 2)
                if lat is not None and lon is not None:
                    n["lat"], n["lon"] = _s32(lat) / 1e7, _s32(lon) / 1e7
            except Exception:
                pass
            if p.want_response and p.dest == me and self.cfg.get("pos"):
                if self.send_position(role, p.frm, 0.5 + random.random()):
                    self.stats["answered"] += 1
        elif p.port == PORT_TELEMETRY:
            if p.want_response and p.dest == me:
                self.send_telemetry(role, p.frm, 0.5 + random.random())
                self.stats["answered"] += 1
        if p.dest == me and p.want_ack and p.port != PORT_ROUTING:
            ch = p.channel or self.channels()[0]
            if roles[role].get("ham"):
                ch = self.channels(True)[p.channel_index % len(self.channels())]
            ack = build(me, self._new_id(), ch, PORT_ROUTING, routing_ack(), dest=p.frm, request_id=p.id,
                        hop_limit=p.hop_start if p.hop_start > 0 else self._hop(),
                        pki_key=self.shared_for(p.frm) if p.pki else None)
            self._tx(role, ack)
            self.stats["acked"] += 1

    def _on_user(self, role, p, n):
        try:
            f = pb_parse(p.payload)
        except Exception:
            return
        for fld, wt, v in f:
            if fld == 2 and wt == 2:
                n["long"] = v.decode("utf-8", "replace")
            elif fld == 3 and wt == 2:
                n["short"] = v.decode("utf-8", "replace")
            elif fld == 8 and wt == 2 and len(v) == 32:
                n["pub"] = base64.b64encode(v).decode()
        if p.want_response and (p.dest == self.me or p.broadcast):
            last = self.answered.get(p.frm, -1e9)
            if mono() - last >= 600:
                self.answered[p.frm] = mono()
                self.send_nodeinfo(role, p.frm, delay=0.5 + random.random() * 1.5)
                self.stats["answered"] += 1

    def _ask_info(self, role, num, every_s):
        last = self.asked.get(num, -1e9)
        if mono() - last < every_s:
            return
        self.asked[num] = mono()
        self.send_nodeinfo(role, num, want_response=True, delay=1.5 + random.random() * 2)

    def _maybe_relay(self, role, ev, p, ok, ham, dup_key):
        c = self.cfg
        rb = c.get("rebc", "all")
        if c.get("role") == "client_mute" or rb == "none" or (rb == "local" and not ok):
            return
        if rb == "known" and "%08x" % p.frm not in self.nodes:
            return
        if ham and not (ok and p.channel is not None and not p.channel.key):
            return                                  # Amateurfunk: nur unverschlüsselte Pakete weitergeben
        if p.hop_limit <= 0 or p.dest == self.me or p.via_mqtt:
            return
        lora = (self.box.settings.get("radio") or {}).get(role) or {}
        t_sym = (1 << lora["sf"]) / lora["bw_hz"] * 1000.0 if lora.get("sf") and lora.get("bw_hz") else 8.0
        slot = t_sym * 2.5 + 2
        snr = max(-20.0, min(10.0, float(ev.get("snr") or 0)))
        cw = round(3 + (snr + 20) / 30 * 5)
        if c.get("role") == "router":
            cw = max(1, min(8, cw - 2))
        delay = (random.randrange(1 << cw) * slot + 100) / 1000.0
        data = bytearray(p.raw)
        data[12] = (data[12] & 0xF8) | ((p.hop_limit - 1) & 7)
        data[15] = self.me & 0xFF

        self._later(role, dup_key, delay, bytes(data), "relayed")

    def _later(self, role, dup_key, delay, data, counter):
        def fire():
            with self.lock:
                if self.pending.pop((dup_key, role), None) is None:
                    return
            self.stats[counter] += 1
            self._tx(role, data)

        t = threading.Timer(delay, fire)
        t.daemon = True
        with self.lock:
            old = self.pending.pop((dup_key, role), None)
            if old is not None:
                old.cancel()
            self.pending[(dup_key, role)] = t
        t.start()

    def bridge_ok(self, roles=None):
        """Brücke möglich? (eingeschaltet, beide Module im Meshtastic-Betrieb, keines im Amateurfunk-Betrieb)"""
        roles = self.roles() if roles is None else roles
        return bool(self.cfg.get("bridge")) and len(roles) >= 2 and not any(v.get("ham") for v in roles.values())

    def _maybe_bridge(self, role, p, roles, dup_key):
        if not self.bridge_ok(roles) or p.hop_limit <= 0 or p.dest == self.me or p.via_mqtt:
            return
        data = bytearray(p.raw)
        data[12] = (data[12] & 0xF8) | ((p.hop_limit - 1) & 7)
        data[15] = self.me & 0xFF
        for other in roles:
            if other != role:
                # kurz warten: hört das andere Band das Paket schon (z. B. von einer zweiten Brücke), entfällt es
                self._later(other, dup_key, 0.3 + random.random() * 0.7, bytes(data), "bridged")

    # ---------------------------------------------------------------- regelmäßig
    def clock_stepped(self, delta, old):
        """Uhr gestellt: „zuletzt gehört“ seit dem Dienststart mitziehen."""
        since = old - (mono() - self.started) - 1
        for n in self.nodes.values():
            if since <= n.get("heard", 0) <= old + 1:
                n["heard"] = int(n["heard"] + delta)
                self.dirty = True

    def tick(self):
        now = mono()
        with self.lock:
            for k in [k for k, t in self.seen.items() if now - t > 1800]:
                del self.seen[k]
        roles = self.roles()
        if not roles or now < self._first:
            return
        c = self.cfg
        hours = float(c.get("niH") if c.get("niH") is not None else 3)
        if hours > 0 and now - self.last["info"] >= hours * 3600:
            self.last["info"] = now
            for r in roles:
                self.send_nodeinfo(r)
        if c.get("pos") and now - self.last["pos"] >= max(1, int(c.get("posInt") or 30)) * 60:
            self.last["pos"] = now
            for r in roles:
                self.send_position(r)
        tel = int(c.get("telInt") or 0)
        if tel > 0 and now - self.last["tel"] >= tel * 60:
            self.last["tel"] = now
            for r in roles:
                self.send_telemetry(r)
        if self.dirty and now - self._saved >= 300:
            self.save()

    def save(self):
        with self.lock:
            self.dirty = False
            self._saved = mono()
            if len(self.nodes) > 3000:
                old = sorted(self.nodes, key=lambda k: self.nodes[k].get("heard", 0))
                for k in old[:len(self.nodes) - 3000]:
                    del self.nodes[k]
            try:
                tmp = self.path + ".neu"
                with open(tmp, "w") as f:
                    json.dump(self.nodes, f)
                os.replace(tmp, self.path)
            except Exception as e:
                log.warning("nodes.json: %s", e)

    def status(self):
        return dict(self.stats, nodes=len(self.nodes), roles=sorted(self.roles()))
