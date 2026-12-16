#!/usr/bin/env python3
"""Meshtastic-Geräteschnittstelle der Node (TCP 4403), parallel zur RavCom-App.

Die offizielle Meshtastic-App (Android/iOS/Web über „Netzwerk“), das Python-CLI (`meshtastic --host 10.42.0.1`)
und andere Meshtastic-Programme können sich so mit der Node verbinden: sie sehen die Knoten, Kanäle und Nachrichten
und können senden. Die RavCom-App arbeitet unverändert weiter (sie spricht mit den Modems und dem Postfach);
was über diese Schnittstelle gesendet wird, landet auch im Chatverlauf der App.

Rahmen: 0x94 0xC3 + Länge (2 Byte, big-endian) + protobuf (ToRadio vom Programm, FromRadio zur Node).
Feldnummern nach meshtastic/protobufs (mesh.proto, config.proto, channel.proto).
"""
import base64
import logging
import socket
import struct
import threading
import time

import meshnode as M
from nodeclock import CLOCK

log = logging.getLogger("lr2021d.meshapi")

API_PORT = 4403
START1, START2 = 0x94, 0xC3
MAX_LEN = 512
FW_VERSION = "2.6.11.ravcom"
PRESET_ENUM = {"LongFast": 0, "LongSlow": 1, "MediumSlow": 3, "MediumFast": 4, "ShortSlow": 5, "ShortFast": 6,
               "LongModerate": 7, "ShortTurbo": 8}
PRESETS = ["LongFast", "MediumSlow", "MediumFast", "ShortSlow", "ShortFast", "LongModerate"]   # wie die App
CONFIG_ONLY, NODES_ONLY = 69420, 69421       # Sonder-IDs neuerer Meshtastic-Apps


def frame(payload):
    return bytes([START1, START2]) + struct.pack(">H", len(payload)) + payload


class MeshApi:
    def __init__(self, box, port=API_PORT):
        self.box = box
        self.mesh = box.mesh
        self.port = port
        self.clients = []
        self.lock = threading.Lock()
        self._fid = 0
        self.mesh.listeners.append(self.on_packet)

    # ---------------------------------------------------------------- Server
    def start(self):
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        srv = socket.socket(socket.AF_INET6 if socket.has_ipv6 else socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            srv.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except Exception:
            pass
        srv.bind(("", self.port))
        srv.listen(4)
        log.info("Meshtastic-Schnittstelle bereit (TCP %d)", self.port)
        while True:
            conn, addr = srv.accept()
            if not self.enabled:
                conn.close()
                continue
            threading.Thread(target=self._client, args=(conn, addr), daemon=True).start()

    @property
    def enabled(self):
        return (self.box.settings.get("mesh") or {}).get("api", True) and bool(self.mesh.roles())

    def _client(self, conn, addr):
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        c = {"sock": conn, "lock": threading.Lock(), "ready": False}
        with self.lock:
            self.clients.append(c)
        log.info("Meshtastic-Programm verbunden: %s", addr[0])
        buf = b""
        try:
            conn.settimeout(900)
            while True:
                chunk = conn.recv(1024)
                if not chunk:
                    break
                buf += chunk
                while len(buf) >= 4:
                    i = buf.find(bytes([START1, START2]))
                    if i < 0:
                        buf = buf[-1:]
                        break
                    buf = buf[i:]
                    if len(buf) < 4:
                        break
                    n = struct.unpack(">H", buf[2:4])[0]
                    if n > MAX_LEN:
                        buf = buf[2:]
                        continue
                    if len(buf) < 4 + n:
                        break
                    msg, buf = buf[4:4 + n], buf[4 + n:]
                    try:
                        self._to_radio(c, msg)
                    except Exception:
                        log.exception("Meshtastic-Schnittstelle: Nachricht")
        except (OSError, socket.timeout):
            pass
        finally:
            with self.lock:
                if c in self.clients:
                    self.clients.remove(c)
            try:
                conn.close()
            except Exception:
                pass
            log.info("Meshtastic-Programm getrennt: %s", addr[0])

    def _send(self, c, from_radio):
        self._fid = (self._fid + 1) & 0xFFFFFFFF
        data = frame(M.Pb().varint(1, self._fid).out() + from_radio)
        try:
            with c["lock"]:
                c["sock"].sendall(data)
        except OSError:
            pass

    # ---------------------------------------------------------------- Zustand der Node
    def _role(self):
        roles = self.mesh.roles()
        return "A" if "A" in roles else (sorted(roles)[0] if roles else "A")

    def _user(self, num, long_name, short_name, pub=None, role=0, licensed=False):
        w = M.Pb().bytes(1, M.node_id(num)).bytes(2, long_name).bytes(3, short_name).varint(5, M.HW_PRIVATE)
        if licensed:
            w.varint(6, 1)
        if role:
            w.varint(7, role)
        if pub:
            w.bytes(8, pub)
        return w.out()

    @staticmethod
    def _position(lat, lon, alt=None, t=None):
        w = M.Pb().fixed32(1, round(lat * 1e7)).fixed32(2, round(lon * 1e7))
        if alt is not None:
            w.varint(3, int(round(alt)))
        if t:
            w.fixed32(4, int(t))
        return w.out()

    def _my_nodeinfo(self):
        c = self.mesh.cfg
        me = self.mesh.me
        _, pub = self.mesh.keys()
        ham = bool(self.mesh.roles().get(self._role(), {}).get("ham"))
        long_name = c.get("long") or self.box.settings.get("name") or "RavCom"
        if ham and c.get("call"):
            long_name = "%s %s" % (c["call"].upper(), long_name)
        w = M.Pb().varint(1, me).bytes(2, self._user(me, long_name, c.get("short") or "%04x" % (me & 0xFFFF),
                                                     None if ham else pub, M.ROLE_IDS.get(c.get("role"), 0), ham))
        pos = self.mesh.position()
        if pos:
            w.bytes(3, self._position(pos[0], pos[1], pos[2], time.time()))
        w.fixed32(5, int(time.time()))
        return w.out()

    def _nodeinfo(self, key, n):
        num = int(key, 16)
        w = M.Pb().varint(1, num)
        if n.get("long") or n.get("short"):
            pub = None
            if n.get("pub"):
                try:
                    pub = base64.b64decode(n["pub"])
                except Exception:
                    pub = None
            w.bytes(2, self._user(num, n.get("long", ""), n.get("short", ""), pub))
        if n.get("lat") is not None and n.get("lon") is not None:
            w.bytes(3, self._position(n["lat"], n["lon"]))
        if n.get("snr") is not None:
            w.float32(4, float(n["snr"]))
        if n.get("heard"):
            w.fixed32(5, int(n["heard"]))
        if n.get("hops") is not None:
            w.varint(9, int(n["hops"]))
        return w.out()

    def _channels(self):
        out = []
        chs = self.mesh.channels(bool(self.mesh.roles().get(self._role(), {}).get("ham")))
        for i in range(8):
            w = M.Pb().varint(1, i)
            if i < len(chs):
                ch = chs[i]
                w.bytes(2, M.Pb().bytes(2, ch.psk).bytes(3, ch.name).out()).varint(3, 1 if i == 0 else 2)
            out.append(w.out())
        return out

    def _configs(self):
        c = self.mesh.cfg
        role = self._role()
        preset = PRESETS[int(c.get("preset") or 0)] if 0 <= int(c.get("preset") or 0) < len(PRESETS) else "LongFast"
        radio = (self.box.settings.get("radio") or {}).get(role) or {}
        lora = (M.Pb().varint(1, 1).varint(2, PRESET_ENUM.get(preset, 0)).varint(7, 3 if role == "A" else 2)
                .varint(8, self.mesh._hop()).varint(9, 1))
        if radio.get("power") is not None:
            lora.varint(10, int(radio["power"]))
        _, pub = self.mesh.keys()
        out = [
            M.Pb().bytes(1, M.Pb().varint(1, M.ROLE_IDS.get(c.get("role"), 0)).out()).out(),   # device
            M.Pb().bytes(2, M.Pb().varint(1, 900).out()).out(),                                   # position
            M.Pb().bytes(3, b"").out(),                                                           # power
            M.Pb().bytes(4, b"").out(),                                                           # network
            M.Pb().bytes(5, b"").out(),                                                           # display
            M.Pb().bytes(6, lora.out()).out(),                                                    # lora
            M.Pb().bytes(7, M.Pb().varint(1, 1).out()).out(),                                     # bluetooth
            M.Pb().bytes(8, M.Pb().bytes(1, pub or b"").out()).out(),                             # security (nur öffentl.)
        ]
        return out

    def _metadata(self):
        return (M.Pb().bytes(1, FW_VERSION).varint(2, 23).varint(4, 1).varint(5, 1)
                .varint(7, M.ROLE_IDS.get(self.mesh.cfg.get("role"), 0)).varint(9, M.HW_PRIVATE).varint(11, 1).out())

    def _config_dump(self, c, cid):
        with self.mesh.lock:
            nodes = dict(self.mesh.nodes)
        if cid != NODES_ONLY:
            my = M.Pb().varint(1, self.mesh.me).varint(11, 30200).varint(15, len(nodes) + 1).out()
            self._send(c, M.Pb().bytes(3, my).out())
            self._send(c, M.Pb().bytes(13, self._metadata()).out())
        if cid != CONFIG_ONLY:
            self._send(c, M.Pb().bytes(4, self._my_nodeinfo()).out())
            for key, n in sorted(nodes.items(), key=lambda kv: -kv[1].get("heard", 0))[:500]:
                if key != "%08x" % self.mesh.me:
                    self._send(c, M.Pb().bytes(4, self._nodeinfo(key, n)).out())
        if cid != NODES_ONLY:
            for ch in self._channels():
                self._send(c, M.Pb().bytes(10, ch).out())
            for cfg in self._configs():
                self._send(c, M.Pb().bytes(5, cfg).out())
        self._send(c, M.Pb().varint(7, cid).out())
        c["ready"] = True

    # ---------------------------------------------------------------- vom Programm
    def _to_radio(self, c, msg):
        f = M.pb_parse(msg)
        cid = M.pb_get(f, 3)
        if cid is not None:
            self._config_dump(c, cid)
            return
        pkt = M.pb_get(f, 1)
        if isinstance(pkt, bytes):
            self._send_packet(c, pkt)
        if M.pb_get(f, 4) is not None:            # disconnect
            try:
                c["sock"].shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _send_packet(self, c, raw):
        f = M.pb_parse(raw)
        dest = M.pb_get(f, 2, M.BROADCAST) or M.BROADCAST
        chan = M.pb_get(f, 3, 0) or 0
        data = M.pb_get(f, 4)
        pid = M.pb_get(f, 6, 0) or self.mesh._new_id()
        want_ack = bool(M.pb_get(f, 10, 0))
        hop = M.pb_get(f, 9, 0) or self.mesh._hop()
        if not isinstance(data, bytes):
            return                                     # verschlüsselte Rohpakete nimmt die Node nicht an
        d = M.pb_parse(data)
        port = M.pb_get(d, 1, 0)
        payload = M.pb_get(d, 2, b"")
        me = self.mesh.me
        if dest == me or port == 6:                    # Admin/an sich selbst: nichts senden
            if port == 6:
                try:
                    t = M.pb_get(M.pb_parse(payload), 43)           # set_time_only: Uhrzeit der Meshtastic-App
                    if t:
                        CLOCK.offer("app", t if isinstance(t, int) else struct.unpack("<I", t)[0])
                except (ValueError, IndexError, struct.error):
                    pass
            self._queue_status(c, pid, 0)
            return
        role = self._role()
        ham = bool(self.mesh.roles().get(role, {}).get("ham"))
        chs = self.mesh.channels(ham)
        ch = chs[chan] if chan < len(chs) else chs[0]
        key = None if ham or dest == M.BROADCAST else self.mesh.shared_for(dest)
        pkt = M.build(me, pid, ch, port, payload, dest=dest, hop_limit=hop, want_ack=want_ack,
                      want_response=bool(M.pb_get(d, 3, 0)), request_id=M.pb_get(d, 6, 0) or 0, pki_key=key)
        self.mesh._tx(role, pkt)
        self._queue_status(c, pid, 0)
        if dest == M.BROADCAST:
            # wie die Firmware: Broadcast gilt als zugestellt, sobald er gesendet ist (implizite Bestätigung)
            self._local_ack(pid)
        if port == M.PORT_TEXT:
            text = payload.decode("utf-8", "replace")
            chat = "mt:%d" % chan if dest == M.BROADCAST else "dm:!%08x" % dest
            try:
                self.box.add_own({"c": chat, "f": M.node_id(me), "fn": self.mesh.cfg.get("long") or "", "t": text,
                                  "at": int(time.time() * 1000), "m": True, "s": "sent", "i": "Meshtastic-App",
                                  "id": pid})
            except Exception:
                log.exception("Meshtastic-Schnittstelle: Verlauf")

    def _queue_status(self, c, pid, res):
        self._send(c, M.Pb().bytes(11, M.Pb().varint(1, res).varint(2, 16).varint(3, 16).fixed32(4, pid).out()).out())

    def _local_ack(self, pid):
        me = self.mesh.me
        data = M.Pb().varint(1, M.PORT_ROUTING).bytes(2, M.routing_ack()).fixed32(6, pid).out()
        mp = M.Pb().fixed32(1, me).fixed32(2, me).bytes(4, data).fixed32(6, self.mesh._new_id()).out()
        self._broadcast(M.Pb().bytes(2, mp).out())

    def _broadcast(self, from_radio):
        with self.lock:
            clients = [c for c in self.clients if c["ready"]]
        for c in clients:
            self._send(c, from_radio)

    # ---------------------------------------------------------------- an das Programm
    def on_packet(self, role, p, ev):
        """Entschlüsseltes Paket aus dem Funk an alle verbundenen Programme weitergeben."""
        if not self.clients or p.port is None:
            return
        d = M.Pb().varint(1, p.port).bytes(2, p.payload)
        if p.want_response:
            d.varint(3, 1)
        if p.request_id:
            d.fixed32(6, p.request_id)
        idx = p.channel_index % max(1, len(self.mesh.channels()))      # unverschlüsselte Kopien = gleicher Kanal
        mp = (M.Pb().fixed32(1, p.frm).fixed32(2, p.dest).varint(3, idx)
              .bytes(4, d.out()).fixed32(6, p.id).fixed32(7, int(time.time())).float32(8, float(ev.get("snr") or 0))
              .varint(9, p.hop_limit))
        if p.want_ack:
            mp.varint(10, 1)
        mp.varint(12, int(round(ev.get("rssi") or 0)))
        if p.hop_start:
            mp.varint(15, p.hop_start)
        if p.pki:
            mp.varint(17, 1)
        mp.varint(19, p.relay)
        self._broadcast(M.Pb().bytes(2, mp.out()).out())

    def status(self):
        with self.lock:
            return {"programme": len(self.clients), "port": self.port, "an": bool(self.enabled)}
