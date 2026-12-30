import Dispatch
import Foundation
import Glibc
import PlatformLinux
import PlatformServices
@testable import LinuxPortal

struct Entry: Decodable {
    let id: String
    let title: String
    let enabled: Bool
    let checked: Bool
    let separator: Bool
    let children: [Entry]

    var item: PlatformStatusMenuItem {
        if separator { return .separator(id: id) }
        return PlatformStatusMenuItem(id: id, title: title, isEnabled: enabled, isChecked: checked, children: children.map { $0.item })
    }

    var labels: [[UInt8]] {
        if separator { return [] }
        let label = title.replacingOccurrences(of: "_", with: "__")
        return [Array(label.utf8.prefix { $0 != 0 })] + children.flatMap { $0.labels }
    }
}

struct Instruction: Decodable {
    let op: String
    let menus: [[Entry]]?
    let index: Int?
}

struct Report: Encodable {
    let kind: String
    let bytes: [[UInt8]]
    let samples: [UInt64]
}

func send(_ kind: String, _ bytes: [[UInt8]] = [], samples: [UInt64] = []) {
    guard var data = try? JSONEncoder().encode(Report(kind: kind, bytes: bytes, samples: samples)) else { exit(10) }
    data.append(10)
    FileHandle.standardOutput.write(data)
}

final class Trial {
    let bus: HostStatusBus
    var observation: PlatformObservation?
    var picked: [[UInt8]] = []
    var statusItem: LinuxStatusItem?
    var actions: [[UInt8]] = []
    var menus: [StatusNotifierItemDescriptor] = []

    init() {
        guard let connected = HostStatusBus.connect() else { exit(11) }
        bus = connected
        observation = bus.observe { [weak self] event in
            guard case let .menuItem(name) = event else { exit(12) }
            self?.picked.append(Array(name.utf8))
        }
    }

    func handle(_ action: Instruction) {
        switch action.op {
        case "load":
            guard let input = action.menus else { exit(13) }
            menus = input.map { menu in
                StatusNotifierItemDescriptor(id: "fixture", title: "Test", iconName: nil, tooltip: "", menu: menu.map { $0.item })
            }
            send("loaded", input.flatMap { $0.flatMap { $0.labels } })
        case "register":
            bus.register(menus[action.index!]) { accepted in
                guard accepted else { exit(14) }
                send("registered")
            }
        case "attach":
            let menu = menus[action.index!]
            let item = LinuxStatusItem(bus: bus, id: menu.id, title: menu.title, menu: menu.menu)
            item.onMenuAction = { [weak self] key in self?.actions.append(Array(key.utf8)) }
            statusItem = item
            HostStatusBus.calls.sync {}
            DispatchQueue.main.async {
                guard item.isAvailable else { exit(21) }
                send("registered")
            }
        case "update":
            bus.update(menus[action.index!])
            HostStatusBus.calls.sync {}
            send("updated")
        case "withdraw":
            if let item = statusItem {
                item.remove()
                statusItem = nil
            } else {
                bus.remove()
            }
            HostStatusBus.calls.sync {}
            send("withdrawn")
        case "read":
            send("events", picked)
            picked.removeAll(keepingCapacity: true)
        case "actions":
            send("actions", actions)
            actions.removeAll()
        case "measure":
            guard menus.count == 2 else { exit(15) }
            var times: [UInt64] = []
            HostStatusBus.calls.sync {}
            for series in 0..<55 {
                let start = DispatchTime.now().uptimeNanoseconds
                for index in 0..<64 { bus.update(menus[index % 2]) }
                HostStatusBus.calls.sync {}
                if series >= 5 { times.append((DispatchTime.now().uptimeNanoseconds - start) / 64) }
            }
            send("measured", samples: times)
        case "end":
            guard picked.isEmpty, actions.isEmpty else { exit(16) }
            send("done")
            exit(0)
        default:
            exit(17)
        }
    }
}

let environment = ProcessInfo.processInfo.environment
guard getuid() != 0, environment["DBUS_SESSION_BUS_ADDRESS"]?.hasPrefix("unix:") == true,
      environment["DBUS_SYSTEM_BUS_ADDRESS"] == "unix:path=/nonexistent/tray-system",
      environment["DISPLAY"] == nil, environment["WAYLAND_DISPLAY"] == nil else { exit(18) }
let trial = Trial()
send("ready")
DispatchQueue.global().async {
    while let line = readLine() {
        guard let action = try? JSONDecoder().decode(Instruction.self, from: Data(line.utf8)) else { exit(19) }
        DispatchQueue.main.async { trial.handle(action) }
        if action.op == "end" { return }
    }
    exit(20)
}
dispatchMain()
