"""Web-App der Node: die RavCom-App als Webseite unter http://NODE/app/ (Flutter-Web-Build in
/opt/lr2021/webapp). Browser können kein TCP – die Datenports 2021–2024 werden darum unter
/ws/<port> als WebSocket durchgereicht (RFC 6455, Binärrahmen, Daten unverändert)."""
import base64
import gzip
import hashlib
import logging
import os
import socket
import struct
import threading
from urllib.parse import urlparse

log = logging.getLogger("lr2021d.webapp")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "webapp")
WS_PORTS = (2021, 2022, 2023, 2024)
_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json", ".wasm": "application/wasm", ".css": "text/css", ".png": "image/png",
    ".ico": "image/x-icon", ".svg": "image/svg+xml", ".ttf": "font/ttf", ".otf": "font/otf",
    ".woff2": "font/woff2", ".bin": "application/octet-stream", ".frag": "application/octet-stream",
}


def installed():
    return os.path.isfile(os.path.join(ROOT, "index.html"))


def serve_static(h, path):
    """GET /app/… – Datei aus dem Web-Build. Antwortet immer (auch 404)."""
    rel = path[len("/app"):].lstrip("/") or "index.html"
    full = os.path.realpath(os.path.join(ROOT, rel))

    def there(p):  # Datei oder nur ihre .gz-Fassung (schlankes Paket ohne unkomprimierte Kopien)
        return os.path.isfile(p) or os.path.isfile(p + ".gz")

    if not full.startswith(os.path.realpath(ROOT) + os.sep) or not there(full):
        full = os.path.join(ROOT, "index.html") if "." not in os.path.basename(rel) else ""
    if not full or not there(full):
        h.send_response(404)
        h.send_header("Content-Length", "0")
        h.end_headers()
        return
    ext = os.path.splitext(full)[1].lower()
    gz = full + ".gz"
    use_gz = os.path.isfile(gz) and "gzip" in h.headers.get("Accept-Encoding", "")
    if not use_gz and not os.path.isfile(full):  # nur .gz vorhanden, Browser will kein gzip → entpacken
        with gzip.open(gz, "rb") as f:
            data = f.read()
        h.send_response(200)
        h.send_header("Content-Type", _TYPES.get(ext, "application/octet-stream"))
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)
        return
    size = os.path.getsize(gz if use_gz else full)
    h.send_response(200)
    h.send_header("Content-Type", _TYPES.get(ext, "application/octet-stream"))
    h.send_header("Content-Length", str(size))
    if use_gz:
        h.send_header("Content-Encoding", "gzip")
    base = os.path.basename(full)
    h.send_header("Cache-Control", "no-cache" if base in ("index.html", "flutter_service_worker.js", "version.json",
                                                          "flutter_bootstrap.js", "main.dart.js") else "max-age=86400")
    h.end_headers()
    with open(gz if use_gz else full, "rb") as f:
        while True:
            b = f.read(1 << 16)
            if not b:
                break
            h.wfile.write(b)


# ---------------------------------------------------------------- WebSocket
def _recv_exact(f, n):
    b = b""
    while len(b) < n:
        c = f.read(n - len(b))
        if not c:
            raise EOFError
        b += c
    return b


def _frame(op, data):
    n = len(data)
    if n < 126:
        hdr = struct.pack("!BB", 0x80 | op, n)
    elif n < 65536:
        hdr = struct.pack("!BBH", 0x80 | op, 126, n)
    else:
        hdr = struct.pack("!BBQ", 0x80 | op, 127, n)
    return hdr + data


def ws_bridge(h, port):
    """GET /ws/<port> mit Upgrade: WebSocket ↔ TCP localhost:<port>."""
    key = h.headers.get("Sec-WebSocket-Key", "")
    if port not in WS_PORTS or h.headers.get("Upgrade", "").lower() != "websocket" or not key:
        h.send_response(400)
        h.send_header("Content-Length", "0")
        h.end_headers()
        return
    # Nur die eigene Web-App: sonst könnte jede fremde Webseite im Browser eines Nutzers die Node steuern.
    origin = urlparse(h.headers.get("Origin", "")).netloc.lower()
    if not origin or origin != h.headers.get("Host", "").lower():
        log.warning("WebSocket abgelehnt: Herkunft %r", h.headers.get("Origin"))
        h.send_response(403)
        h.send_header("Content-Length", "0")
        h.end_headers()
        return
    try:
        tcp = socket.create_connection(("127.0.0.1", port), timeout=5)
        tcp.settimeout(None)
        tcp.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError as e:
        log.warning("WebSocket: Port %d nicht erreichbar: %s", port, e)
        h.send_response(502)
        h.send_header("Content-Length", "0")
        h.end_headers()
        return
    acc = base64.b64encode(hashlib.sha1(key.encode() + _GUID).digest()).decode()
    h.protocol_version = "HTTP/1.1"
    h.send_response(101, "Switching Protocols")
    h.send_header("Upgrade", "websocket")
    h.send_header("Connection", "Upgrade")
    h.send_header("Sec-WebSocket-Accept", acc)
    h.end_headers()
    h.wfile.flush()
    h.close_connection = True
    peer = h.client_address[0]
    log.info("Web-App %s verbunden mit Port %d", peer, port)
    wlock = threading.Lock()
    alive = [True]

    def send(op, data):
        with wlock:
            h.wfile.write(_frame(op, data))
            h.wfile.flush()

    def tcp_to_ws():
        try:
            while alive[0]:
                b = tcp.recv(16384)
                if not b:
                    break
                send(0x2, b)
        except Exception:
            pass
        alive[0] = False
        try:
            send(0x8, b"")
        except Exception:
            pass
        try:
            h.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    threading.Thread(target=tcp_to_ws, daemon=True).start()
    buf = b""
    try:
        while alive[0]:
            b0, b1 = _recv_exact(h.rfile, 2)
            op, masked, n = b0 & 0x0F, b1 & 0x80, b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", _recv_exact(h.rfile, 2))[0]
            elif n == 127:
                n = struct.unpack("!Q", _recv_exact(h.rfile, 8))[0]
            if n > 4 * 1024 * 1024:
                break
            mask = _recv_exact(h.rfile, 4) if masked else b"\0\0\0\0"
            data = bytearray(_recv_exact(h.rfile, n))
            for i in range(n):
                data[i] ^= mask[i & 3]
            if op == 0x8:
                break
            if op == 0x9:
                send(0xA, bytes(data))
                continue
            if op in (0x0, 0x1, 0x2):
                buf += bytes(data)
                if b0 & 0x80:
                    tcp.sendall(buf)
                    buf = b""
    except (EOFError, OSError, ValueError):
        pass
    finally:
        alive[0] = False
        try:
            tcp.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        tcp.close()
        log.info("Web-App %s getrennt (Port %d)", peer, port)
