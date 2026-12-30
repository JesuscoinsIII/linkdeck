"""The Bluetooth link, through BlueZ over D-Bus (Linux).

A bitchat device plays both Bluetooth roles at once, and so does this:

  * peripheral: it advertises the bitchat service and offers one characteristic. Phones
    that connect write packets to it and subscribe to it for ours.
  * central: it scans for the same service, connects, subscribes to the other side's
    characteristic and writes packets to it.

One packet per write or notification. Whichever side connected, the link is named after
the BlueZ device path, so the node sees one link per neighbour.

Uses PyGObject (python3-gi), which desktops ship, instead of a pip dependency. Everything
here runs on one thread with its own GLib main loop; other threads only call start(),
stop(), send() and status().
"""
import threading
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

from . import protocol as P  # noqa: E402

BLUEZ = "org.bluez"
PROPS = "org.freedesktop.DBus.Properties"
OBJECTS = "org.freedesktop.DBus.ObjectManager"
ADAPTER, DEVICE = "org.bluez.Adapter1", "org.bluez.Device1"
GATT_MANAGER, ADV_MANAGER = "org.bluez.GattManager1", "org.bluez.LEAdvertisingManager1"
SERVICE, CHARACTERISTIC, ADVERT = "org.bluez.GattService1", "org.bluez.GattCharacteristic1", "org.bluez.LEAdvertisement1"

APP = "/org/linkdeck/mesh"
SERVICE_PATH = APP + "/service0"
CHAR_PATH = SERVICE_PATH + "/char0"
ADVERT_PATH = APP + "/advert0"

MAX_OUTGOING = 6                 # connections we start ourselves
RETRY_AFTER = 60                 # seconds before trying an unreachable device again
TICK = 5

XML = """
<node>
  <interface name="org.freedesktop.DBus.ObjectManager">
    <method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method>
  </interface>
  <interface name="org.bluez.GattService1">
    <property name="UUID" type="s" access="read"/>
    <property name="Primary" type="b" access="read"/>
  </interface>
  <interface name="org.bluez.GattCharacteristic1">
    <method name="ReadValue"><arg type="a{sv}" direction="in"/><arg type="ay" direction="out"/></method>
    <method name="WriteValue"><arg type="ay" direction="in"/><arg type="a{sv}" direction="in"/></method>
    <method name="StartNotify"/>
    <method name="StopNotify"/>
    <property name="UUID" type="s" access="read"/>
    <property name="Service" type="o" access="read"/>
    <property name="Flags" type="as" access="read"/>
  </interface>
  <interface name="org.bluez.LEAdvertisement1">
    <method name="Release"/>
    <property name="Type" type="s" access="read"/>
    <property name="ServiceUUIDs" type="as" access="read"/>
  </interface>
</node>
"""

OURS = {
    SERVICE_PATH: (SERVICE, {"UUID": GLib.Variant("s", P.SERVICE_UUID), "Primary": GLib.Variant("b", True)}),
    CHAR_PATH: (CHARACTERISTIC, {"UUID": GLib.Variant("s", P.CHARACTERISTIC_UUID),
                                 "Service": GLib.Variant("o", SERVICE_PATH),
                                 "Flags": GLib.Variant("as", ["read", "write", "write-without-response", "notify"])}),
    ADVERT_PATH: (ADVERT, {"Type": GLib.Variant("s", "peripheral"),
                           "ServiceUUIDs": GLib.Variant("as", [P.SERVICE_UUID])}),
}


class Link:
    def __init__(self):
        self.char = None         # their characteristic, when we can write to it
        self.mtu = 0
        self.ours = False        # we started this connection


class BleTransport:
    """node: something with receive(frame, link), link_up(link), link_down(link), tick()."""

    def __init__(self, node, log=None):
        self.node = node
        self.log = log or (lambda text: None)
        self.error = ""
        self.running = False
        self._thread = None
        self._ctx = None
        self._loop = None
        self._bus = None
        self._adapter = None
        self._objects = {}       # BlueZ's objects: path -> {interface -> {property -> value}}
        self._links = {}         # device path -> Link
        self._subscribers = 0    # centrals subscribed to our characteristic
        self._tried = {}         # device path -> when we last tried to connect
        self._connecting = set()
        self._registered = []
        self._limit = P.MAX_FRAME

    # --- called from other threads ---------------------------------------------------------

    def start(self, timeout=10):
        if self.running:
            return True
        self.error = ""
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), name="linkdeck-mesh", daemon=True)
        self._thread.start()
        ready.wait(timeout)
        return self.running

    def stop(self):
        loop, thread = self._loop, self._thread
        if loop and thread and thread.is_alive():
            self._call(self._shutdown)
            thread.join(5)
        self.running = False

    def send(self, frame, to=None, exclude=None):
        self._call(self._send, bytes(frame), to, exclude)

    def frame_limit(self):
        return self._limit

    def status(self):
        links = list(self._links.values())
        return {"running": self.running, "error": self.error, "links": len(links),
                "adapter": (self._adapter or "").rsplit("/", 1)[-1]}

    def _call(self, fn, *args):
        ctx = self._ctx
        if ctx is not None:
            ctx.invoke_full(GLib.PRIORITY_DEFAULT, lambda *_: fn(*args) and False)

    # --- the Bluetooth thread --------------------------------------------------------------

    def _run(self, ready):
        self._ctx = GLib.MainContext()
        self._ctx.push_thread_default()
        self._loop = GLib.MainLoop.new(self._ctx, False)
        try:
            self._setup(ready)
        except Exception as e:                   # no BlueZ, no adapter, Bluetooth off, ...
            self._fail(e, ready)
        else:
            self._loop.run()
        try:
            self._teardown()
        finally:
            self.running = False
            self._links.clear()
            self._ctx.pop_thread_default()
            self._ctx = self._loop = None

    def _shutdown(self):
        self._loop.quit()

    def _fail(self, error, ready):
        self.error = _reason(error)
        self.log("mesh: " + self.error)
        ready.set()

    def _setup(self, ready):
        address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SYSTEM, None)
        self._bus = Gio.DBusConnection.new_for_address_sync(
            address, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
            None, None)
        managed = self._bus.call_sync(BLUEZ, "/", OBJECTS, "GetManagedObjects", None,
                                      GLib.VariantType("(a{oa{sa{sv}}})"), 0, 5000, None).unpack()[0]
        self._objects = {path: dict(ifaces) for path, ifaces in managed.items()}
        adapters = [path for path, ifaces in sorted(self._objects.items())
                    if ADAPTER in ifaces and GATT_MANAGER in ifaces and ADV_MANAGER in ifaces]
        if not adapters:
            raise RuntimeError("No Bluetooth adapter that can advertise was found.")
        self._adapter = next((a for a in adapters if self._objects[a][ADAPTER].get("Powered")), None)
        if not self._adapter:
            raise RuntimeError("Bluetooth is turned off.")

        info = Gio.DBusNodeInfo.new_for_xml(XML)
        iface = {i.name: i for i in info.interfaces}
        self._registered = [
            self._bus.register_object(APP, iface[OBJECTS], self._method, None, None),
            self._bus.register_object(SERVICE_PATH, iface[SERVICE], self._method, self._property, None),
            self._bus.register_object(CHAR_PATH, iface[CHARACTERISTIC], self._method, self._property, None),
            self._bus.register_object(ADVERT_PATH, iface[ADVERT], self._method, self._property, None),
        ]
        self._subs = [
            self._bus.signal_subscribe(BLUEZ, OBJECTS, "InterfacesAdded", "/", None, 0, self._added),
            self._bus.signal_subscribe(BLUEZ, OBJECTS, "InterfacesRemoved", "/", None, 0, self._removed),
            self._bus.signal_subscribe(BLUEZ, PROPS, "PropertiesChanged", None, None, 0, self._changed),
        ]
        # BlueZ calls back into the objects above while it registers them, so from here on
        # the main loop has to be running: one step after the other, each when the last is done.
        scan = {"UUIDs": GLib.Variant("as", [P.SERVICE_UUID]), "Transport": GLib.Variant("s", "le")}
        steps = [
            (GATT_MANAGER, "RegisterApplication", GLib.Variant("(oa{sv})", (APP, {}))),
            (ADV_MANAGER, "RegisterAdvertisement", GLib.Variant("(oa{sv})", (ADVERT_PATH, {}))),
            (ADAPTER, "SetDiscoveryFilter", GLib.Variant("(a{sv})", (scan,))),
            (ADAPTER, "StartDiscovery", None),
        ]

        def step(error=None):
            if error:
                self._fail(error, ready)
                self._loop.quit()
            elif steps:
                iface, method, args = steps.pop(0)
                self._async(self._adapter, iface, method, args, step, timeout=10000)
            else:
                self._on_air(ready)
        step()

    def _on_air(self, ready):
        timer = GLib.timeout_source_new_seconds(TICK)
        timer.set_callback(self._tick)
        timer.attach(self._ctx)
        self._timer = timer
        self.running = True
        ready.set()
        for path in list(self._objects):         # devices that are connected already
            self._look_at(path)

    def _teardown(self):
        bus = self._bus
        if not bus:
            return
        if getattr(self, "_timer", None):
            self._timer.destroy()
        for path, link in list(self._links.items()):
            if link.ours:
                self._quiet(path, DEVICE, "Disconnect")
        if self._adapter:
            self._quiet(self._adapter, ADAPTER, "StopDiscovery")
            self._quiet(self._adapter, ADV_MANAGER, "UnregisterAdvertisement", GLib.Variant("(o)", (ADVERT_PATH,)))
            self._quiet(self._adapter, GATT_MANAGER, "UnregisterApplication", GLib.Variant("(o)", (APP,)))
        for sub in getattr(self, "_subs", []):
            bus.signal_unsubscribe(sub)
        for reg in self._registered:
            bus.unregister_object(reg)
        self._registered = []
        try:
            bus.close_sync(None)
        except GLib.Error:
            pass
        self._bus = None

    def _quiet(self, path, iface, method, args=None):
        try:
            self._bus.call_sync(BLUEZ, path, iface, method, args, None, 0, 3000, None)
        except GLib.Error:
            pass

    def _async(self, path, iface, method, args, done=None, timeout=30000):
        def finish(bus, result):
            try:
                bus.call_finish(result)
                error = None
            except GLib.Error as e:
                error = e
            if done:
                done(error)
        self._bus.call(BLUEZ, path, iface, method, args, None, 0, timeout, None, finish)

    # --- our side: the service phones connect to -------------------------------------------

    def _property(self, bus, sender, path, iface, name):
        return OURS[path][1].get(name)

    def _method(self, bus, sender, path, iface, method, params, invocation):
        if method == "GetManagedObjects":
            objects = {p: {i: props} for p, (i, props) in OURS.items() if p != ADVERT_PATH}
            invocation.return_value(GLib.Variant("(a{oa{sa{sv}}})", (objects,)))
        elif method == "WriteValue":
            value, options = params.unpack()
            invocation.return_value(None)
            device = options.get("device")
            if device:
                link = self._link(device)
                if options.get("mtu"):
                    link.mtu = options["mtu"]
                    self._measure()
                self.node.receive(bytes(value), device)
        elif method == "ReadValue":
            invocation.return_value(GLib.Variant("(ay)", (b"",)))
        elif method == "StartNotify":
            self._subscribers += 1
            invocation.return_value(None)
            self.node.link_up(None)
        elif method == "StopNotify":
            self._subscribers = max(0, self._subscribers - 1)
            invocation.return_value(None)
        else:                                    # Release
            invocation.return_value(None)

    def _notify(self, frame):
        changed = {"Value": GLib.Variant("ay", frame)}
        self._bus.emit_signal(None, CHAR_PATH, PROPS, "PropertiesChanged",
                              GLib.Variant("(sa{sv}as)", (CHARACTERISTIC, changed, [])))

    # --- their side: devices we see and connect to -----------------------------------------

    def _added(self, bus, sender, path, iface, signal, params):
        obj, ifaces = params.unpack()
        self._objects.setdefault(obj, {}).update(ifaces)
        self._look_at(obj)

    def _removed(self, bus, sender, path, iface, signal, params):
        obj, ifaces = params.unpack()
        for name in ifaces:
            self._objects.get(obj, {}).pop(name, None)
        if DEVICE in ifaces:
            self._drop(obj)
        elif CHARACTERISTIC in ifaces:
            for link in self._links.values():
                if link.char == obj:
                    link.char = None

    def _changed(self, bus, sender, path, iface, signal, params):
        name, changed, _gone = params.unpack()
        props = self._objects.setdefault(path, {}).setdefault(name, {})
        props.update(changed)
        if name == CHARACTERISTIC:
            device = next((d for d, link in self._links.items() if link.char == path), None)
            if device and "Value" in changed:
                self.node.receive(bytes(changed["Value"]), device)
            if device and "MTU" in changed:
                self._links[device].mtu = changed["MTU"]
                self._measure()
        elif name == ADAPTER and path == self._adapter and "Powered" in changed:
            self.error = "" if changed["Powered"] else "Bluetooth is turned off."
            if changed["Powered"]:               # scanning stops when the radio is switched off
                self._async(self._adapter, ADAPTER, "StartDiscovery", None)
        elif name == DEVICE:
            if changed.get("Connected") is False:
                self._drop(path)
            elif "RSSI" in changed or "ServicesResolved" in changed or "Connected" in changed or "UUIDs" in changed:
                self._look_at(path)

    def _device_of(self, path):
        while path.count("/") > 4:               # /org/bluez/hci0/dev_XX is four slashes deep
            path = path.rsplit("/", 1)[0]
        return path if DEVICE in self._objects.get(path, {}) else None

    def _look_at(self, path):
        """Something about this object is new: connect to it, or start using its characteristic."""
        ifaces = self._objects.get(path, {})
        if CHARACTERISTIC in ifaces:
            if str(ifaces[CHARACTERISTIC].get("UUID", "")).lower() == P.CHARACTERISTIC_UUID:
                device = self._device_of(path)
                if device and self._objects[device][DEVICE].get("Connected"):
                    self._use(device, path)
            return
        dev = ifaces.get(DEVICE)
        if not dev or not path.startswith(self._adapter + "/"):
            return
        if dev.get("Connected"):
            if dev.get("ServicesResolved"):
                for other, others in list(self._objects.items()):
                    if other.startswith(path + "/") and CHARACTERISTIC in others:
                        self._look_at(other)
            return
        uuids = [str(u).lower() for u in dev.get("UUIDs", [])]
        if P.SERVICE_UUID not in uuids or "RSSI" not in dev:
            return                               # not a bitchat device, or not in range now
        now = time.monotonic()
        outgoing = sum(1 for link in self._links.values() if link.ours) + len(self._connecting)
        if path in self._connecting or outgoing >= MAX_OUTGOING or now - self._tried.get(path, -RETRY_AFTER) < RETRY_AFTER:
            return
        self._tried[path] = now
        self._connecting.add(path)

        def connected(error):
            self._connecting.discard(path)
            if error:
                self.log("mesh: could not connect to %s: %s" % (path.rsplit("/", 1)[-1], _reason(error)))
            else:
                self._link(path).ours = True
                self._look_at(path)
        self._async(path, DEVICE, "Connect", None, connected)

    def _link(self, device):
        link = self._links.get(device)
        if not link:
            link = self._links[device] = Link()
            self._measure()
        return link

    def _use(self, device, char):
        link = self._link(device)
        if link.char == char:
            return
        link.char = char
        mtu = self._objects[char][CHARACTERISTIC].get("MTU")
        if mtu:
            link.mtu = mtu
        self._measure()

        def subscribed(error):
            if error:
                self.log("mesh: could not subscribe on %s: %s" % (device.rsplit("/", 1)[-1], _reason(error)))
                if self._links.get(device) is link:
                    link.char = None
            else:
                self.node.link_up(device)
        self._async(char, CHARACTERISTIC, "StartNotify", None, subscribed)

    def _drop(self, device):
        if self._links.pop(device, None):
            self._measure()
            self.node.link_down(device)

    def _measure(self):
        """The longest frame every current link can carry in one go."""
        sizes = [link.mtu - 3 for link in self._links.values() if link.mtu]
        self._limit = min([P.MAX_FRAME] + sizes)

    def _send(self, frame, to, exclude):
        if not self._bus:
            return
        notify = False
        for device, link in list(self._links.items()):
            if device == exclude or (to is not None and device != to):
                continue
            if link.char:
                args = GLib.Variant("(aya{sv})", (frame, {"type": GLib.Variant("s", "command")}))
                self._async(link.char, CHARACTERISTIC, "WriteValue", args, timeout=5000)
            else:
                notify = True
        if notify or (to is None and self._subscribers and not any(l.char for l in self._links.values())):
            self._notify(frame)

    def _tick(self, *_):
        try:
            self.node.tick()
            for path in list(self._objects):
                if DEVICE in self._objects[path] and path not in self._links:
                    self._look_at(path)
        except Exception as e:                   # keep the timer alive whatever happens
            self.log("mesh: %s" % e)
        return True


def _reason(error):
    text = str(error)
    if "org.bluez.Error.NotReady" in text:
        return "Bluetooth is turned off."
    if "ServiceUnknown" in text or "NameHasNoOwner" in text:
        return "The Bluetooth service (BlueZ) is not running."
    if "AccessDenied" in text or "NotPermitted" in text or "NotAuthorized" in text:
        return "This user may not use Bluetooth (%s)." % text
    return text.split(": ", 1)[-1] if "GDBus.Error" in text else text
