#!/usr/bin/env python3
"""Bluetooth Low Energy für die App – damit auch iPhones per Bluetooth an die Node kommen.

iOS erlaubt kein klassisches Bluetooth (SPP) für Apps, nur BLE. Die Node meldet deshalb zusätzlich einen
BLE-Dienst an (BlueZ über D-Bus, Bibliothek dbus_fast liegt in vendor/). Über ihn läuft genau dieselbe Brücke
wie über das Node-Kabel und den Bluetooth-Sammelkanal (serialbridge.py): Rahmen [Kanal][Daten]0x00.

    Dienst  52415643-0000-4c52-8021-4e4f44450000
    RX      52415643-0001-4c52-8021-4e4f44450000   App -> Node (Schreiben, verschlüsselt = gekoppelt)
    TX      52415643-0002-4c52-8021-4e4f44450000   Node -> App (Benachrichtigungen)

Die Daten sind ein Bytestrom: die App schreibt in Stücken bis MTU-3, die Node benachrichtigt ebenso.
Eine App zur Zeit; die Sitzung beginnt mit dem ersten Schreiben und endet beim Trennen, bei StopNotify oder
nach 120 s ohne Daten (die App pingt alle 20 s).
"""
import asyncio
import logging
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))

from dbus_fast import BusType, DBusError, Message, MessageType, Variant  # noqa: E402
from dbus_fast.aio import MessageBus  # noqa: E402
from dbus_fast.service import PropertyAccess, ServiceInterface, dbus_method, dbus_property  # noqa: E402

log = logging.getLogger("lr2021d")

SVC_UUID = "52415643-0000-4c52-8021-4e4f44450000"
RX_UUID = "52415643-0001-4c52-8021-4e4f44450000"
TX_UUID = "52415643-0002-4c52-8021-4e4f44450000"
APP_PATH = "/de/ravcom/ble"
SVC_PATH = APP_PATH + "/service0"
RX_PATH = SVC_PATH + "/char0"
TX_PATH = SVC_PATH + "/char1"
ADV_PATH = APP_PATH + "/adv0"
BLUEZ = "org.bluez"
IDLE_S = 120

state = "aus"


class _Service(ServiceInterface):
    def __init__(self):
        super().__init__("org.bluez.GattService1")

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> "s":
        return SVC_UUID

    @dbus_property(access=PropertyAccess.READ)
    def Primary(self) -> "b":
        return True


class _Rx(ServiceInterface):
    def __init__(self, link, encrypt):
        super().__init__("org.bluez.GattCharacteristic1")
        self.link = link
        self.flags = ["write", "write-without-response"] + (["encrypt-write"] if encrypt else [])

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> "s":
        return RX_UUID

    @dbus_property(access=PropertyAccess.READ)
    def Service(self) -> "o":
        return SVC_PATH

    @dbus_property(access=PropertyAccess.READ)
    def Flags(self) -> "as":
        return self.flags

    @dbus_method()
    def WriteValue(self, value: "ay", options: "a{sv}"):
        self.link.on_write(bytes(value), options)


class _Tx(ServiceInterface):
    def __init__(self, link):
        super().__init__("org.bluez.GattCharacteristic1")
        self.link = link
        self.value = b""
        self.notifying = False

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> "s":
        return TX_UUID

    @dbus_property(access=PropertyAccess.READ)
    def Service(self) -> "o":
        return SVC_PATH

    @dbus_property(access=PropertyAccess.READ)
    def Flags(self) -> "as":
        return ["notify"]

    @dbus_property(access=PropertyAccess.READ)
    def Value(self) -> "ay":
        return self.value

    @dbus_property(access=PropertyAccess.READ)
    def Notifying(self) -> "b":
        return self.notifying

    @dbus_method()
    def StartNotify(self):
        self.notifying = True

    @dbus_method()
    def StopNotify(self):
        self.notifying = False
        self.link.end_session("StopNotify")

    def notify(self, chunk):
        self.value = chunk
        self.emit_properties_changed({"Value": chunk})


class _AdvBare(ServiceInterface):
    """Anzeige nur mit Dienst-Kennung (falls BlueZ den Namen nicht unterbringt)."""

    def __init__(self):
        super().__init__("org.bluez.LEAdvertisement1")

    @dbus_property(access=PropertyAccess.READ)
    def Type(self) -> "s":
        return "peripheral"

    @dbus_property(access=PropertyAccess.READ)
    def ServiceUUIDs(self) -> "as":
        return [SVC_UUID]

    @dbus_property(access=PropertyAccess.READ)
    def Discoverable(self) -> "b":
        return True

    @dbus_method()
    def Release(self):
        pass


class _Adv(ServiceInterface):
    """Anzeige mit Dienst-Kennung und Namen der Node."""

    def __init__(self, name):
        super().__init__("org.bluez.LEAdvertisement1")
        self.local_name = name

    @dbus_property(access=PropertyAccess.READ)
    def Type(self) -> "s":
        return "peripheral"

    @dbus_property(access=PropertyAccess.READ)
    def ServiceUUIDs(self) -> "as":
        return [SVC_UUID]

    @dbus_property(access=PropertyAccess.READ)
    def LocalName(self) -> "s":
        return self.local_name

    @dbus_property(access=PropertyAccess.READ)
    def Discoverable(self) -> "b":
        return True

    @dbus_method()
    def Release(self):
        pass


class _Session:
    """Eine App-Verbindung: Brücke (run_bridge) in einem Thread, verbunden über ein Socket-Paar."""

    def __init__(self, link, device):
        self.link = link
        self.device = device
        self.mtu = 23
        self.out = bytearray()
        self.pumping = False
        self.closed = False
        a, self.sock = socket.socketpair()
        self._a = a
        link.loop.add_reader(self.sock.fileno(), self._readable)
        threading.Thread(target=self._bridge, daemon=True).start()

    def _bridge(self):
        a = self._a
        try:
            self.link.run_bridge(a, lambda: a.recv(65536), a.sendall, idle_s=IDLE_S)
        except OSError:
            pass
        finally:
            try:
                a.close()
            except OSError:
                pass
            try:
                self.link.loop.call_soon_threadsafe(self.link.end_session, "Brücke beendet", self)
            except RuntimeError:
                pass

    def write(self, data):
        if not self.closed:
            self.sock.sendall(data)

    def _readable(self):
        try:
            d = self.sock.recv(65536)
        except OSError:
            d = b""
        if not d:
            self.link.end_session("Brücke beendet", self)
            return
        self.out += d
        if not self.pumping:
            self.pumping = True
            self.link.loop.create_task(self._pump())

    async def _pump(self):
        try:
            while self.out and not self.closed:
                n = max(20, min(self.mtu - 3, 512))
                chunk = bytes(self.out[:n])
                del self.out[:n]
                if self.link.tx.notifying:
                    self.link.tx.notify(chunk)
                await asyncio.sleep(0.002)
        finally:
            self.pumping = False

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.link.loop.remove_reader(self.sock.fileno())
        except (ValueError, OSError):
            pass
        for s in (self.sock, self._a):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        try:
            self.sock.close()
        except OSError:
            pass


class BleLink:
    def __init__(self, name, run_bridge, encrypt=True):
        self.name = name
        self.run_bridge = run_bridge
        self.encrypt = encrypt
        self.loop = None
        self.bus = None
        self.tx = None
        self.session = None
        self.adapter = None
        self._bluez_changed = None

    # ---------------------------------------------------------------- Sitzungen
    def on_write(self, data, options):
        dev = options.get("device")
        dev = dev.value if isinstance(dev, Variant) else (dev or "")
        mtu = options.get("mtu")
        mtu = mtu.value if isinstance(mtu, Variant) else mtu
        s = self.session
        if s is not None and s.device != dev:
            if s.device and dev:
                # zweites Handy: nur eine App zur Zeit
                raise DBusError("org.bluez.Error.NotPermitted", "Node ist schon mit einer anderen App verbunden")
            self.end_session("andere Verbindung")
            s = None
        if s is None or s.closed:
            s = _Session(self, dev)
            self.session = s
            log.info("Bluetooth LE: App %s verbunden", _addr(dev))
        if mtu:
            s.mtu = int(mtu)
        s.write(data)

    def end_session(self, why="", sess=None):
        s = self.session
        if s is None or (sess is not None and sess is not s):
            return
        self.session = None
        s.close()
        log.info("Bluetooth LE: App %s getrennt (%s)", _addr(s.device), why)

    def _on_signal(self, msg):
        if msg.message_type != MessageType.SIGNAL:
            return False
        if msg.member == "NameOwnerChanged" and msg.body and msg.body[0] == BLUEZ:
            if self._bluez_changed:
                self._bluez_changed.set()
        elif msg.member == "PropertiesChanged" and msg.body and msg.body[0] == "org.bluez.Device1":
            s = self.session
            ch = msg.body[1].get("Connected")
            if s is not None and msg.path == s.device and ch is not None and not ch.value:
                self.end_session("Verbindung getrennt")
        return False

    # ---------------------------------------------------------------- Anmelden bei BlueZ
    async def _find_adapter(self):
        reply = await self.bus.call(Message(destination=BLUEZ, path="/", interface="org.freedesktop.DBus.ObjectManager",
                                            member="GetManagedObjects"))
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError(reply.body[0] if reply.body else reply.error_name)
        for path, ifaces in sorted(reply.body[0].items()):
            if "org.bluez.GattManager1" in ifaces and "org.bluez.LEAdvertisingManager1" in ifaces:
                return path
        return None

    async def _call(self, path, iface, member, sig, body):
        reply = await self.bus.call(Message(destination=BLUEZ, path=path, interface=iface, member=member,
                                            signature=sig, body=body))
        if reply.message_type == MessageType.ERROR:
            raise RuntimeError("%s: %s" % (reply.error_name, reply.body[0] if reply.body else ""))

    async def _register(self):
        global state
        self.adapter = await self._find_adapter()
        if not self.adapter:
            state = "kein BLE-Adapter"
            return False
        await self._call(self.adapter, "org.bluez.GattManager1", "RegisterApplication", "oa{sv}", [APP_PATH, {}])
        try:
            await self._call(self.adapter, "org.bluez.LEAdvertisingManager1", "RegisterAdvertisement", "oa{sv}",
                             [ADV_PATH, {}])
        except RuntimeError as e:
            # Name passt nicht mehr in die Anzeige (128-bit-Kennung + Name > 31 Byte) – dann ohne Namen
            log.info("Bluetooth LE: Anzeige mit Namen abgelehnt (%s) – ohne Namen", e)
            self.bus.unexport(ADV_PATH)
            self.adv = _AdvBare()
            self.bus.export(ADV_PATH, self.adv)
            await self._call(self.adapter, "org.bluez.LEAdvertisingManager1", "RegisterAdvertisement", "oa{sv}",
                             [ADV_PATH, {}])
        state = "bereit („%s“)" % self.name
        log.info("Bluetooth LE bereit (%s, %s)", self.name, self.adapter)
        return True

    async def _main(self):
        global state
        self.loop = asyncio.get_running_loop()
        self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        self.bus.add_message_handler(self._on_signal)
        for rule in ("type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',arg0='%s'" % BLUEZ,
                     "type='signal',sender='%s',interface='org.freedesktop.DBus.Properties',member='PropertiesChanged',"
                     "arg0='org.bluez.Device1'" % BLUEZ):
            await self.bus.call(Message(destination="org.freedesktop.DBus", path="/org/freedesktop/DBus",
                                        interface="org.freedesktop.DBus", member="AddMatch", signature="s", body=[rule]))
        self.tx = _Tx(self)
        self.adv = _Adv(self.name)
        self.bus.export(SVC_PATH, _Service())
        self.bus.export(RX_PATH, _Rx(self, self.encrypt))
        self.bus.export(TX_PATH, self.tx)
        self.bus.export(ADV_PATH, self.adv)
        while True:
            self._bluez_changed = asyncio.Event()
            try:
                ok = await self._register()
            except Exception as e:
                ok = False
                state = "Fehler: %s" % e
                log.warning("Bluetooth LE: %s – neuer Versuch in 30 s", e)
            if ok:
                await self._bluez_changed.wait()      # bluetoothd neu gestartet → neu anmelden
                self.end_session("Bluetooth neu gestartet")
                log.info("Bluetooth LE: bluetoothd neu gestartet – melde neu an")
                await asyncio.sleep(3)
            else:
                try:
                    await asyncio.wait_for(self._bluez_changed.wait(), 30)
                    await asyncio.sleep(3)
                except asyncio.TimeoutError:
                    pass

    def run(self):
        global state
        while True:
            try:
                asyncio.run(self._main())
            except Exception as e:
                state = "Fehler: %s" % e
                log.warning("Bluetooth LE: %s – neuer Versuch in 30 s", e)
            self.session = None
            time.sleep(30)


def _addr(dev):
    """/org/bluez/hci0/dev_AA_BB_… → AA:BB:…"""
    tail = (dev or "").rsplit("/", 1)[-1]
    return tail[4:].replace("_", ":") if tail.startswith("dev_") else (tail or "?")


def start(name, run_bridge, encrypt=True):
    """In lr2021d aufrufen: BLE-Dienst in eigenem Thread. Gibt das BleLink-Objekt zurück (oder None)."""
    global state
    try:
        link = BleLink(name, run_bridge, encrypt)
    except Exception as e:
        state = "Fehler: %s" % e
        log.warning("Bluetooth LE startet nicht: %s", e)
        return None
    threading.Thread(target=link.run, daemon=True, name="ble").start()
    return link
