import hashlib
import json
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import traceback

WATCHER = "org.kde.StatusNotifierWatcher"
WATCH_PATH = "/StatusNotifierWatcher"
ITEM = "org.kde.StatusNotifierItem"
ITEM_PATH = "/StatusNotifierItem"
MENU = "com.canonical.dbusmenu"
MENU_PATH = ITEM_PATH + "/Menu"
PROPERTIES = "org.freedesktop.DBus.Properties"
SYSTEM = "unix:path=/nonexistent/tray-system"


def check(ok):
    if not ok:
        raise ValueError()


def private():
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS", "")
    check(address.startswith(("unix:path=", "unix:abstract=")) and ";" not in address)
    check(os.environ.get("DBUS_SYSTEM_BUS_ADDRESS") == SYSTEM)
    check(not any(os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_STARTER_ADDRESS")))
    check(os.geteuid() != 0 and {name for _, name in socket.if_nameindex()} == {"lo"})
    return address


def watch():
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    DBusGMainLoop(set_as_default=True)
    bus = dbus.bus.BusConnection(private())

    class Panel(dbus.service.Object):
        @dbus.service.method(PROPERTIES, in_signature="ss", out_signature="v")
        def Get(self, interface, name):
            check(interface == WATCHER and name == "IsStatusNotifierHostRegistered")
            return dbus.Boolean(True)

        @dbus.service.method(PROPERTIES, in_signature="s", out_signature="a{sv}")
        def GetAll(self, interface):
            check(interface == WATCHER)
            return {"IsStatusNotifierHostRegistered": dbus.Boolean(True)}

        @dbus.service.method(WATCHER, in_signature="s", out_signature="", sender_keyword="sender")
        def RegisterStatusNotifierItem(self, name, sender=None):
            print(json.dumps(["registered", name, sender]), flush=True)

    def layout(revision, parent, sender=None):
        print(json.dumps(["layout", int(revision), int(parent), sender]), flush=True)

    panel = Panel(bus, WATCH_PATH)
    listener = bus.add_signal_receiver(layout, "LayoutUpdated", MENU, path=MENU_PATH, sender_keyword="sender")
    name = dbus.service.BusName(WATCHER, bus, do_not_queue=True)
    print(json.dumps(["ready", bus.get_unique_name()]), flush=True)
    GLib.MainLoop().run()


class Pipe:
    def __init__(self, args):
        self.events = queue.Queue()
        self.process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

        def collect():
            for line in self.process.stdout:
                self.events.put(line)
            self.events.put(None)

        threading.Thread(target=collect, daemon=True).start()

    def receive(self):
        line = self.events.get(timeout=12)
        check(line and len(line) <= 262144)
        return json.loads(line)

    def send(self, op, expected, **kwargs):
        self.process.stdin.write(json.dumps(dict(op=op, **kwargs)).encode() + b"\n")
        self.process.stdin.flush()
        result = self.receive()
        check(result["kind"] == expected)
        return result

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=5)


def entry(number, key, title, *children, enabled=True):
    return number, key, title, enabled, children


def divider(number):
    return entry(number, None, "")


def wire(row):
    number, key, title, enabled, children = row
    return dict(id=key or "", title=title, enabled=enabled, checked=bool(number % 2),
                separator=key is None, children=list(map(wire, children)))


def flatten(rows):
    for row in rows:
        yield row
        yield from flatten(row[4])


def wanted_layout(rows, labels):
    answers = iter(labels)
    props = {0: {"children-display": "submenu"}}
    sequence = [0]

    def render(row):
        number, key, title, enabled, children = row
        sequence.append(number)
        if key is None:
            fields = {"type": "separator"}
        else:
            label = bytes(next(answers)).decode()
            if "\u0301" not in title and "\ufe0f" not in title:
                check(label == title.split("\0")[0].replace("_", "__"))
            fields = {"label": label, "enabled": enabled}
        if number % 2:
            fields.update({"toggle-type": "checkmark", "toggle-state": 1})
        if children:
            fields["children-display"] = "submenu"
        props.setdefault(number, fields)
        return [number, props[number], list(map(render, children))]

    tree = [0, props[0], list(map(render, rows))]
    check(next(answers, None) is None)
    return tree, [[key, props[key]] for key in sequence]


def fixtures():
    nested = entry(10, "inside", "One_two")
    inactive = entry(14, "blocked", "Off", enabled=False)
    first = [
        entry(2, "toggle", "My_Item"),
        entry(4, "disabled", "Disabled", enabled=False),
        divider(6),
        entry(8, "branch", "Parent", nested, divider(12), inactive),
        entry(16, "locked", "Locked", entry(18, "child", "Still enabled"), enabled=False),
        entry(20, "caf\u00e9", "a_\u0301b_\ufe0f_"),
        entry(22, "", ""),
        entry(24, "raw\0id", "Head_\0tail"),
        entry(26, "duplicate", "First"),
        entry(26, "duplicate", "Later", enabled=False),
        entry(28, "other", "Other", entry(30, "inside", "Second")),
        entry(32, "last", "Last"),
    ]
    second = [
        first[-1],
        entry(20, "cafe\u0301", "Changed"),
        entry(9, "branch", "Checked", nested, divider(6)),
        divider(12),
        entry(3, "toggle", "My_Item"),
        entry(34, "new", "New"),
    ]
    third = [entry(36, "cafe\u0301", "Back"), entry(38, "toggle", "Again"), entry(40, "last", "Last")]
    return first, second, [], third


def workload(shape, variant):
    suffix = "B" if variant else "A"
    if shape == "small":
        return [entry(2 * i, str(i), "Action_" + str(i) + suffix) for i in range(1, 4)]
    if shape == "nested":
        return [entry(2, "one", "One", entry(5, "check", "Marked_" + suffix), divider(6),
                      entry(8, "two", "Two", entry(10, "three", "Three"))), divider(12), entry(14, "end", "End")]
    check(shape == "wide")
    return [entry(2 * i, str(i) + (suffix if i % 4 == 0 else ""), "Action_" + str(i) + suffix) for i in range(1, 49)]


def fields(properties):
    valid = {"enabled": dbus.Boolean, "toggle-state": dbus.Int32}
    check(all(isinstance(value, valid.get(key, dbus.String)) for key, value in properties.items()))
    return {str(k): bool(v) if k == "enabled" else int(v) if k == "toggle-state" else str(v) for k, v in properties.items()}


def tree(node):
    key, properties, children = node
    check(isinstance(key, dbus.Int32) and isinstance(children, dbus.Array))
    return [int(key), fields(properties), list(map(tree, children))]


def trim(node, depth):
    return [node[0], node[1], [] if not depth else [trim(child, depth - 1) for child in node[2]]]


def compare_workload(rows, menu):
    check(len(rows) == len(menu))
    for (number, properties, children), (code, key, title, enabled, nested) in zip(rows, menu):
        check(number > 0 and number % 2 == code % 2)
        expected = {"type": "separator"} if key is None else {"label": title.replace("_", "__"), "enabled": enabled}
        if code % 2:
            expected.update({"toggle-type": "checkmark", "toggle-state": 1})
        if nested:
            expected["children-display"] = "submenu"
        check(properties == expected)
        compare_workload(children, nested)


class Client:
    def __init__(self, panel, probe, owner):
        self.panel = panel
        self.probe = probe
        self.bus = dbus.bus.BusConnection(private())
        check(owner == ["ready", self.bus.get_name_owner(WATCHER)])
        activatable = self.bus.call_blocking("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                             "org.freedesktop.DBus", "ListActivatableNames", "", ())
        check(set(activatable) <= {"org.freedesktop.DBus"})
        check(probe.receive()["kind"] == "ready")
        self.revision = 0
        self.names = set()
        self.evidence = []
        self.picks = 0
        self.reads = 0
        self.calls = 0
        self.rows = 0

    def call(self, method, signature, args, expected, path=MENU_PATH, interface=MENU):
        message = dbus.lowlevel.MethodCallMessage(self.name, path, interface, method)
        message.set_auto_start(False)
        message.append(*args, signature=signature)
        reply = self.bus.send_message_with_reply_and_block(message, 4)
        check(reply.get_signature() == expected)
        return reply.get_args_list()

    def load(self, menus):
        return self.probe.send("load", "loaded", menus=[list(map(wire, menu)) for menu in menus])["bytes"]

    def publish(self, register, index=0, changed=True, attach=False):
        self.revision += 1
        self.calls += 1
        if register:
            self.probe.send("attach" if attach else "register", "registered", index=index)
            tag, self.name, self.owner = self.panel.receive()
            check(tag == "registered" and self.name.startswith(ITEM + "-") and self.name not in self.names)
            check(self.bus.get_name_owner(self.name) == self.owner)
            self.names.add(self.name)
            menu, = self.call("Get", "ss", [ITEM, "Menu"], "v", ITEM_PATH, PROPERTIES)
            check(isinstance(menu, dbus.ObjectPath) and menu == MENU_PATH)
        else:
            self.probe.send("update", "updated", index=index)
            if changed:
                check(self.panel.receive() == ["layout", self.revision, 0, self.owner])

    def withdraw(self):
        self.probe.send("withdraw", "withdrawn")
        check(not self.bus.name_has_owner(self.name))
        try:
            self.call("GetLayout", "iias", [0, -1, []], "u(ia{sv}av)")
        except dbus.DBusException as error:
            check(error.get_dbus_name() in ("org.freedesktop.DBus.Error.NameHasNoOwner", "org.freedesktop.DBus.Error.ServiceUnknown"))
        else:
            raise ValueError()

    def layout(self, depth=-1):
        revision, layout = self.call("GetLayout", "iias", [0, depth, []], "u(ia{sv}av)")
        check(isinstance(revision, dbus.UInt32) and revision == self.revision)
        self.reads += 1
        return layout

    def inspect(self, menu, register=False, changed=True, attach=False):
        labels = self.load([menu])
        self.rows += sum(1 for _ in flatten(menu))
        self.publish(register, changed=changed, attach=attach)
        expected, groups = wanted_layout(menu, labels)
        layout = tree(self.layout())
        check(layout == expected)
        for depth in (0, 1):
            check(tree(self.layout(depth)) == trim(expected, depth))
        actual, = self.call("GetGroupProperties", "aias", [[], []], "a(ia{sv})")
        check([[int(key), fields(values)] for key, values in actual] == groups)
        self.evidence.append([self.revision, layout, groups])

    def events(self, singles, group, expected_errors, expected_names):
        def event(item):
            key, action = item if isinstance(item, tuple) else (item, "clicked")
            return key, action, dbus.Int32(0, variant_level=1), 0

        for item in singles:
            self.call("Event", "isvu", event(item), "")
        errors, = self.call("EventGroup", "a(isvu)", [list(map(event, group))], "ai")
        check(list(errors) == expected_errors)
        actual = self.probe.send("read", "events")["bytes"]
        check(actual == [list(name.encode()) for name in expected_names])
        self.picks += len(actual)
        self.evidence.append([list(map(int, errors)), actual])

    def verify(self):
        first, second, empty, third = fixtures()
        self.inspect(first, register=True)
        label, = self.call("GetProperty", "is", [2, "label"], "v")
        check(label == "My__Item")
        try:
            self.call("GetProperty", "is", [9000, "label"], "v")
        except dbus.DBusException as error:
            check(error.get_dbus_name() == "org.freedesktop.DBus.Error.InvalidArgs")
        else:
            raise ValueError()
        capped, = self.call("GetGroupProperties", "aias", [[0] * 258, []], "a(ia{sv})")
        check(len(capped) == 257)
        self.events([2, (2, "hovered"), 4, 6, 14, 16, 0, 999],
                    [10, 4, 6, 14, 18, 20, 22, 24, 26, 26, 30, (404, "hovered"), 999, 32], [999],
                    ["toggle", "inside", "child", "caf\u00e9", "", "raw\0id", "duplicate", "duplicate", "inside", "last"])
        self.events([], [2] * 256 + [999], [], ["toggle"] * 256)
        self.inspect(first, changed=False)
        self.inspect(second)
        self.events([2, 8, 24], [2, 3, 4, 8, 9, 10, 20, 24, 34, 32], [2, 4, 8, 24],
                    ["toggle", "branch", "inside", "caf\u00e9", "new", "last"])
        self.withdraw()
        self.inspect(second, register=True)
        self.events([], [20, 32], [], ["caf\u00e9", "last"])
        self.inspect(empty)
        self.events([], [0, 20, 32], [20, 32], [])
        self.inspect(third)
        self.events([], [20, 36, 3, 38, 40], [20, 3], ["cafe\u0301", "toggle", "last"])
        self.withdraw()
        guarded = [entry(42, "locked", "Locked", entry(44, "child", "Child"), enabled=False), third[-1]]
        self.inspect(guarded, register=True, attach=True)
        self.events([44], [42, 40], [], ["child", "last"])
        actions = self.probe.send("actions", "actions")["bytes"]
        check(actions == [list(b"last")])
        self.evidence.append(actions)
        self.withdraw()
        return dict(proof=hashlib.sha256(json.dumps(self.evidence, sort_keys=True).encode()).hexdigest(),
                    registered=len(self.names), updates=self.calls, layouts=self.reads, callbacks=self.picks, rows=self.rows)

    def measure(self):
        measurements = {}
        for shape in ("small", "nested", "wide"):
            menus = [workload(shape, variant) for variant in (0, 1)]
            self.load(menus)
            samples = self.probe.send("measure", "measured")["samples"]
            check(len(samples) == 50 and min(samples) > 0)
            self.revision += 55 * 64
            self.publish(True)
            expected = len(list(flatten(menus[0])))
            times = []
            observed = []
            for step in range(25):
                index = 1 - step % 2
                start = time.perf_counter_ns()
                self.publish(False, index)
                layout = self.layout()
                cost = time.perf_counter_ns() - start
                rows = tree(layout)[2]
                compare_workload(rows, menus[index])
                observed.append(rows)
                if step >= 5:
                    times.append(cost)
            self.withdraw()
            proof = hashlib.sha256(json.dumps(observed, sort_keys=True).encode()).hexdigest()
            measurements[shape] = dict(rows=expected, local=samples, roundtrip=times, proof=proof)
        return measurements


def run(executable, mode):
    panel = Pipe([sys.executable, "-I", "-B", __file__, "watch"])
    probe = None
    stage = "panel"
    try:
        tag = panel.receive()
        check(tag[0] == "ready")
        stage = "ready"
        probe = Pipe([executable])
        client = Client(panel, probe, tag)
        check(mode in ("startup", "verify", "measure"))
        stage = mode
        if mode == "startup":
            result = probe.send("read", "events")
        else:
            result = client.verify() if mode == "verify" else client.measure()
        stage = "end"
        probe.send("end", "done")
        stage = "exit"
        check(probe.process.wait(timeout=5) == 0)
        return result
    except Exception:
        print(f"TRAY_STAGE {stage}", file=sys.stderr)
        raise
    finally:
        if probe:
            probe.close()
        panel.close()


if __name__ == "__main__":
    private()
    import dbus.service
    if sys.argv[1] == "watch":
        watch()
    else:
        try:
            print(json.dumps(run(sys.argv[1], sys.argv[2])))
        except Exception as error:
            lines = [frame.lineno for frame in traceback.extract_tb(error.__traceback__) if frame.filename == __file__]
            if lines and lines[-1] < 30 and len(lines) > 1:
                lines.pop()
            category = next((name for kind, name in [(ValueError, "contract"), (dbus.DBusException, "dbus"),
                             ((queue.Empty, subprocess.TimeoutExpired), "timeout"), (BrokenPipeError, "child")]
                             if isinstance(error, kind)), "unexpected")
            print(f"TRAY_SESSION line={lines[-1] if lines else 0} category={category}", file=sys.stderr)
            sys.exit(1)
