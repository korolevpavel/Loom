import calendar
import hashlib
import json
import math
import os
import platform
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
BASE = "af35e2bc3c3130ddbb80ca08cdc84c26491418f6"
FIRST = "670ceebe83650373b73dee5ba56ebd54d7e539ce"
PREVIOUS = "0e2bd6490dd630907e1e9e685b9472fec5ea66fa"
CANDIDATE = "f6e2bc2f7ff1c30463210ba791562b347bb434b9"
TELEGRAM = "dea636faba8c6690e3d11bec44cfe4329f64b1c3"
DESKTOP = "Devkit/desktop"
HEADER = f"{DESKTOP}/Sources/CLoomHost/include/loom_host.h"
PORTAL = f"{DESKTOP}/Sources/LinuxPortal/HostStatusBus.swift"
TESTS = f"{DESKTOP}/Tests/LinuxPortalTests"
TRAY = "Devkit/gpui/src/desktop/tray.rs"
ADDED = "Devkit/gpui/src/desktop/tray/menu.rs"
PATHS = {HEADER, PORTAL, TRAY, ADDED, "Devkit/gpui/src/desktop/window/sway_tests.rs",
         f"{TESTS}/HostStatusBusTests.swift", f"{TESTS}/HostMainQueueTests.swift"}
MIGRATED = {
    "menu::tests::menu_update_prunes_removed_items_and_does_not_reuse_ids",
    "menu::tests::empty_menu_prunes_all_previous_items",
    "menu::tests::entries_can_share_strings_and_read_them_in_any_order",
    "menu::tests::commands_follow_parents_and_separators_follow_traversal_order",
    "menu::tests::keeps_original_bytes_for_equivalent_keys_until_removal",
    "menu::tests::invalid_publication_cannot_prune_names_or_consume_numbers",
    "tests::menu_callbacks_can_remove_the_next_command_in_a_group",
}
SWIFT_KEPT = {
    "testStaleClosedDoesNotClearNewerSingleton", "testStaleQueuedOperationsDoNotTouchNewerTray",
    "testTheWindowWakesAfterTheWorkWasQueued", "testAnswersOfThePortalAndOfNotificationsWakeTheWindow",
    "testTheTrayAndMediaKeysWakeTheWindow",
}
SWIFT_AB = {"A": {"testMenuUpdatePrunesRemovedItemsAndDoesNotReuseIDs", "testEmptyMenuPrunesAllPreviousItems"},
            "B": {"testPublishesNestedMenuAsOneBatch", "testMenuEventsKeepOriginalNames"}}
SYSTEM = "unix:path=/nonexistent/tray-system"
CLOCK = time.monotonic()
phase = "start"


def stage(name):
    global phase
    phase = name
    print(f"TRAY step={name} elapsed_s={int(time.monotonic() - CLOCK)}", flush=True)


def check(ok):
    if not ok:
        raise ValueError()


def disk(root, minimum=1500):
    mib = shutil.disk_usage(root).free >> 20
    print(f"TRAY free_mib={mib}", flush=True)
    check(mib > minimum)


def compilation_summary(data):
    folded = data.lower()
    kinds = {
        "manifest": (b"invalid manifest", b"package manifest", b"invalid custom path", b"missing package"),
        "resolution": (b"resolved file", b"automatic dependency resolution", b"package.resolved"),
        "concurrency": (b"another instance", b"already running", b"locked by"),
        "tools": (b"swift tools version", b"requires minimum", b"unknown option", b"unknown argument"),
        "target": (b"no target named", b"unknown target", b"product '", b"target dependency"),
        "module": (b"no such module", b"missing required module", b"could not build module", b"module map"),
        "access": (b"access level", b"inaccessible", b"not compiled for testing"),
        "isolation": (b"main actor", b"actor-isolated", b"sendable", b"overlapping accesses"),
        "types": (b"cannot convert", b"conflicting arguments", b"type of expression", b"no member", b"cannot infer"),
        "arguments": (b"argument label", b"missing argument", b"extra argument"),
        "link": (b"undefined reference", b"undefined symbol", b"cannot find -l", b"autolink-extract",
                 b"link command failed", b"ld.gold:", b"ld.lld:", b"unable to find library", b"relocation"),
        "duplicate": (b"multiple definition", b"duplicate", b"used twice", b"redefinition", b"redeclaration"),
        "import": (b"unknown type name", b"could not import", b"failed to build", b"required dependency",
                   b"clang importer", b"clang module", b"dependency scan", b"cannot load", b"deserializ"),
        "header": (b"expected identifier", b"expected ';'", b"undeclared identifier", b"requires module"),
    }
    errors = [line for line in folded.splitlines() if b"error:" in line or b"undefined reference" in line]
    detail = b"\n".join(errors) or folded
    flags = [name for name, tokens in kinds.items() if any(token in detail for token in tokens)]
    modules = ("LinuxPortal", "HostInput", "CLoomHost", "CLoomBridge", "CTelegramRust", "LoomCore",
               "LoomWireBytes", "LoomAudioPayload", "LoomBridge", "PlatformLinux", "PlatformServices", "PlatformWindows",
               "TelegramRust", "ContentDigest", "XCTest", "loom_bridge", "loom_gpui", "_FoundationICU")
    affected = [name for name in modules if name.lower().encode() in detail]
    print(f"TRAY compiler_errors={len(errors)} kinds={','.join(flags) or 'other'}"
          f" units={','.join(affected) or 'other'}", flush=True)


def error_kind(data):
    for text, code in [(b"no space left", "disk"), (b"signal: 9", "memory"), (b"killed", "killed"),
                       (b"no such module", "module"), (b"undefined reference", "link"),
                       (b"not found", "missing"), (b"could not resolve", "resolution"),
                       (b"permission denied", "permission"), (b"operation not permitted", "isolation"),
                       (b"cannot find", "missing"), (b"failed to download", "download"),
                       (b"failed to fetch", "fetch"), (b"timed out", "timeout")]:
        if text in data.lower():
            return code
    return "command"


def run(*args, cwd=None, env=None, limit=120, optional=False, merged=False):
    outcome = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=limit)
    if outcome.returncode:
        data = outcome.stderr + outcome.stdout
        if args[0] in ("swift", "swiftc", "cargo"):
            compilation_summary(data)
        print(f"TRAY step={phase} exit={outcome.returncode} reason={error_kind(data)}", flush=True)
        location = re.search(rb"^TRAY_SESSION line=(\d{1,4}) category=(contract|timeout|dbus|child|unexpected)$", data, re.M)
        session_stage = re.search(rb"^TRAY_STAGE (panel|ready|startup|verify|measure|end|exit)$", data, re.M)
        if session_stage:
            print(f"TRAY session_stage={session_stage[1].decode()}", flush=True)
        if location:
            print(f"TRAY session_line={int(location[1])} category={location[2].decode()}", flush=True)
        if not optional:
            raise RuntimeError()
        return None
    return (outcome.stdout + (outcome.stderr if merged else b"")).decode()


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(repo, *args):
    return run("git", "-C", WORKSPACE / repo, *args).strip()


def memory():
    found = re.search(r"^MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text(), re.M)
    return int(found[1]) // 1024


def prepare(root):
    stage("pins")
    check(platform.machine() == "x86_64" and os.getuid() != 0 and sys.platform == "linux")
    check(git("base", "rev-parse", "HEAD^") == BASE)
    check(re.fullmatch(r"[a-f0-9]{40}", CANDIDATE))
    chain = [CANDIDATE, PREVIOUS, FIRST, BASE]
    check(git("candidate", "rev-parse", "HEAD", "HEAD^", "HEAD^^", "HEAD^^^").splitlines() == chain)
    for commit, parent in zip(chain, chain[1:]):
        check(git("candidate", "show", "-s", "--format=%P", commit) == parent)
    original = git("candidate", "diff", "--name-status", BASE, FIRST).splitlines()
    update = git("candidate", "diff", "--name-status", FIRST, PREVIOUS).splitlines()
    check(set(original) == {("A" if path == ADDED else "M") + "\t" + path for path in PATHS})
    typed = {HEADER, PORTAL, ADDED, f"{TESTS}/HostStatusBusTests.swift"}
    check(set(update) == {"M\t" + path for path in typed})
    optimized = git("candidate", "diff", "--name-status", PREVIOUS, CANDIDATE).splitlines()
    check(set(optimized) == {"M\t" + path for path in {PORTAL, f"{TESTS}/HostStatusBusTests.swift"}})
    check(git("telegram", "rev-parse", "HEAD") == TELEGRAM)
    changes = git("candidate", "diff", "--name-status", BASE, CANDIDATE).splitlines()
    check(set(changes) == {("A" if path == ADDED else "M") + "\t" + path for path in PATHS})
    for name in ("base", "candidate", "telegram"):
        check(not git(name, "status", "--porcelain"))
    check(git("base", "diff", "--name-only", BASE, "HEAD").splitlines() ==
          sorted([".github/tc-100715/" + name for name in ("verify_tray.py", "TrayProbe.swift", "tray_session.py")]
                 + [".github/workflows/tc-100715-verify-linux-tray.yml"]))
    disk(root, 8500)
    tg = root / "tg"
    packages = tg / "packages"
    templates = "packages/ChatExportUI/Sources/ChatExport/Templates"
    for folder in ("rust", "packages/PlatformServices", "packages/BoundedInflate", "packages/TelegramRust", templates):
        shutil.copytree(WORKSPACE / "telegram" / folder, tg / folder, symlinks=True)
    check(all((tg / templates / name).is_file() for name in ("chatHeader.html", "base.css", "lightbox.js")))
    loom = packages / "Loom"
    shutil.copytree(WORKSPACE / "base", loom, symlinks=True, ignore=shutil.ignore_patterns(".git", ".github"))
    for path in PATHS:
        file = WORKSPACE / "candidate" / path
        check(not file.is_symlink() and file.is_file())
        check(git("candidate", "hash-object", "--no-filters", path) == git("candidate", "rev-parse", "HEAD:" + path))
    for folder in ("home", "tmp", "cargo", "rustup", "runtime"):
        (root / folder).mkdir(mode=0o700)
    env = dict(PATH=os.environ["PATH"], HOME=str(root / "home"), TMPDIR=str(root / "tmp"),
               RUSTUP_HOME=str(root / "rustup"), CARGO_HOME=str(root / "cargo"), LANG="C.UTF-8",
               CARGO_TARGET_DIR=str(root / "target"), XDG_RUNTIME_DIR=str(root / "runtime"),
               GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="https", CARGO_NET_GIT_FETCH_WITH_CLI="true", CARGO_NET_RETRY="3")
    stage("dependencies")
    apt = ["sudo", "-n", "/usr/bin/apt-get", "-q", "-o", "Acquire::Retries=3"]
    run(*apt, "update", limit=300)
    run(*apt, "install", "-y", "--no-install-recommends", "libasound2-dev", "libfontconfig-dev",
        "libwayland-dev", "libx11-xcb-dev", "libxcb1-dev", "libxcb-randr0-dev", "libxcb-xfixes0-dev",
        "libxkbcommon-dev", "libxkbcommon-x11-dev", "libpulse-dev", "libpipewire-0.3-dev",
        "libglib2.0-dev", "libgbm-dev", "libdrm-dev", "libegl-dev", "libgl-dev", "zlib1g-dev",
        "libx11-dev", "libxcomposite-dev", "libxdamage-dev", "libxext-dev", "libxfixes-dev",
        "libxrandr-dev", "libxtst-dev", "libfreetype-dev", "libclang-18-dev", "nasm", "make",
        "pkg-config", "dbus-daemon", "python3-dbus", "python3-gi", "gir1.2-glib-2.0", "procps",
        "lld-18", "clang-18", "cmake", "ninja-build", "time", limit=420)
    run("pkg-config", "--exists", "alsa", "libpulse", "libpipewire-0.3", "xkbcommon", "xkbcommon-x11",
        "xcb", "wayland-client", "fontconfig", "glib-2.0", "gbm", "freetype2")
    run("nasm", "-v")
    stage("toolchains")
    gp = loom / "Devkit/gpui"
    check('channel = "1.100.0"' in (gp / "rust-toolchain.toml").read_text())
    run("rustup", "toolchain", "install", "1.100.0", "--profile", "minimal", "--no-self-update", env=env, limit=420)
    tools = Path(run("rustup", "which", "--toolchain", "1.100.0", "rustc", env=env).strip()).parent
    env["PATH"] = str(tools) + ":" + env["PATH"]
    swift = re.search(r"Swift version ([0-9.]+)", run("swift", "--version", env=env))[1]
    check(run("rustc", "--version", env=env).startswith("rustc 1.100.0 "))
    print(f"TRAY swift={swift} rust=1.100.0 cpu={os.cpu_count()} available_mib={memory()}", flush=True)
    stage("fetch")
    manifest = tg / "rust/window/Cargo.toml"
    run("cargo", "fetch", "--locked", "--target", "x86_64-unknown-linux-gnu", cwd=gp, env=env, limit=750)
    shutil.copyfile(gp / "Cargo.lock", manifest.with_name("Cargo.lock"))
    run("cargo", "metadata", "--format-version", "1", "--manifest-path", manifest,
        "--filter-platform", "host-tuple", cwd=gp, env=env, limit=600)
    check("a7b4c6af54ec90adb12b8bd61152b46f657b64d5" in manifest.with_name("Cargo.lock").read_text())
    disk(root, 6500)
    env.update(CARGO_NET_OFFLINE="true", GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="file",
               DBUS_SYSTEM_BUS_ADDRESS=SYSTEM, GSETTINGS_BACKEND="memory", NO_COLOR="1",
               LIBCLANG_PATH="/usr/lib/llvm-18/lib", CARGO_PROFILE_RELEASE_DEBUG="0",
               CARGO_INCREMENTAL="0", RAYON_NUM_THREADS="3")
    for label in ("A", "B"):
        swiftpm(root, label)
    stage("isolate")
    command = ["sudo", "-n", "/usr/bin/unshare", "--net", "--", "/usr/bin/setpriv",
               "--reuid", str(os.getuid()), "--regid", str(os.getgid()), "--clear-groups", "--no-new-privs",
               "--", "/usr/bin/env", "-i", *(f"{k}={v}" for k, v in env.items()),
               "/usr/bin/python3", "-I", "-B", __file__, str(root), os.readlink("/proc/self/ns/net")]
    check(subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL).returncode == 0)


def rust_checks(text, label):
    found = re.findall(r"^test desktop::tray::([a-z0-9_:]+) \.\.\. (ok|ignored|FAILED)", text, re.M)
    passed = {name for name, result in found if result == "ok"}
    ignored = [name for name, result in found if result == "ignored"]
    expected = 19 if label == "A" else 26
    check(ignored == ["tests::serve_a_watcher"] and len(found) == expected + 1 and len(passed) == expected)
    check(f"test result: ok. {expected} passed; 0 failed; 1 ignored;" in text)
    return passed


def tray_api(header, label):
    declarations = re.findall(r"^(?:bool|void) (loom_tray_\w+)\(", header, re.M)
    helpers = re.findall(r"^static inline void (loom_tray_\w+)\(", header, re.M)
    names = {"loom_tray_" + name for name in ("connect", "publish", "register", "withdraw")}
    if label == "A":
        names.update({"loom_tray_command", "loom_tray_separator"})
    else:
        check("typedef struct { size_t start, end; } LoomTrayString;" in header)
        check("LoomTrayString name, key, label;" in header)
    check(sorted(declarations) == sorted(names))
    check(helpers == ([] if label == "A" else ["loom_tray_publish_menu"]))
    check(set(re.findall(r"\b(loom_tray_\w+)\(", header)) == names | set(helpers))
    return names, len(helpers)


def rust(root, label, directory, jobs):
    tg = root / "tg"
    gp = tg / "packages/Loom/Devkit/gpui"
    common = ["--release", "--locked", "--offline", "--lib", "-j", str(jobs)]
    stage(label + "-rust-tests")
    result = run("cargo", "test", *common, "--features", "capture,runtime-render",
                 "desktop::tray::", "--", "--test-threads=1", cwd=gp, limit=3800)
    passed = rust_checks(result, label)
    print(f"TRAY variant={label} rust_pass={len(passed)} ignored_helper=1", flush=True)
    disk(root)
    stage(label + "-rust-window")
    manifest = tg / "rust/window/Cargo.toml"
    text = run("cargo", "rustc", *common, "--manifest-path", manifest, "--message-format=json-render-diagnostics",
               cwd=gp, limit=2400)
    artifacts = [json.loads(line) for line in text.splitlines() if line.startswith("{")]
    products = [item for item in artifacts if item.get("reason") == "compiler-artifact"]
    for path in (gp / "Cargo.toml", manifest):
        check(any(p["manifest_path"] == str(path) and not p["fresh"] for p in products))
    files = [Path(f) for p in products if p["manifest_path"] == str(manifest)
             for f in p["filenames"] if Path(f).name == "libloom_gpui.so"]
    check(len(files) == 1 and files[0].is_file())
    library = directory / "libloom_gpui.so"
    shutil.copyfile(files[0], library)
    check(digest(files[0]) == digest(library))
    header = (tg / "packages/Loom" / HEADER).read_text()
    expected, helpers = tray_api(header, label)
    names = run("nm", "-D", "--defined-only", library)
    symbols = set(re.findall(r"\b(loom_tray_\w+)$", names, re.M))
    check(symbols == expected)
    bridge = {"loom_bridge_free", "loom_bridge_read", "loom_bridge_read_numbers"}
    found = set(re.findall(r"\b(loom_bridge_\w+)$", names, re.M))
    print(f"TRAY variant={label} bridge_exports={len(found)} required={len(bridge & found)}", flush=True)
    check(bridge <= found)
    linked = run("ldd", library)
    check("not found" not in linked and "libloom_bridge" not in linked)
    print(f"TRAY variant={label} library_bytes={library.stat().st_size} exports={len(symbols)}"
          f" prototypes={len(expected)} inline={helpers}", flush=True)
    return passed


def swift_tests(tests, label, main):
    groups = []
    expected = []
    for group in ("HostStatusBusTests", "HostMainQueueTests"):
        names = re.findall(r"^    func (test\w+)\(\)", (tests / (group + ".swift")).read_text(), re.M)
        expected += names
        pairs = ", ".join(f'("{name}", {group}.{name})' for name in names)
        groups.append("testCase([" + pairs + "])")
    check(len(expected) == 7 and set(expected) == SWIFT_KEPT | SWIFT_AB[label])
    main.write_text("import XCTest\n@testable import LinuxPortalTests\nXCTMain([" + ",\n".join(groups) + "])\n")
    return expected


def apply_candidate(loom):
    for path in sorted(PATHS):
        target = loom / path
        target.parent.mkdir(parents=True, exist_ok=True)
        source = WORKSPACE / "candidate" / path
        shutil.copyfile(source, target)
        check(digest(source) == digest(target))


def verify_sources(loom, label):
    reference = WORKSPACE / ("base" if label == "A" else "candidate")
    for path in PATHS:
        if label == "A" and path == ADDED:
            check(not (loom / path).exists())
        else:
            check(digest(loom / path) == digest(reference / path))


def swift_environment(directory):
    toolchain = Path(shutil.which("swift")).resolve().parent
    packages = directory / "tg/packages"
    return dict(PATH=f"{toolchain}:/usr/bin:/bin", LANG="C.UTF-8",
                HOME=str(directory / "home"), TMPDIR=str(directory / "tmp"),
                XDG_CACHE_HOME=str(directory / "cache"), XDG_CONFIG_HOME=str(directory / "config"),
                XDG_RUNTIME_DIR=str(directory / "runtime"), GIT_ALLOW_PROTOCOL="file",
                GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                CARGO_NET_OFFLINE="true", DBUS_SYSTEM_BUS_ADDRESS=SYSTEM, GSETTINGS_BACKEND="memory",
                LOOM_PLATFORM_SERVICES=str(packages / "PlatformServices"), LOOM_HOST_LIBRARY=str(directory),
                CLANG_MODULE_CACHE_PATH=str(directory / "clang"), SWIFTPM_MODULECACHE_OVERRIDE=str(directory / "clang"))


def tool_object(build, file):
    target = file.relative_to(build).parts[0]
    return target.endswith("-tool.build") or target in ("loom_plans.build", "loom-plans.build")


def portal_objects(build, label):
    files = sorted(build.glob("*.build/**/*.o"))
    objects = [file for file in files if not tool_object(build, file)]
    targets = {file.relative_to(build).parts[0] for file in objects}
    print(f"TRAY variant={label} all_objects={len(files)} excluded_tools={len(files) - len(objects)}"
          f" product_objects={len(objects)} targets={len(targets)}", flush=True)
    check(len(objects) == 958)
    check(targets == {name + ".build" for name in (
        "LoomCore", "LoomGeometry", "LoomCoreAnimation", "LoomSIMD", "LoomPortableSIMD", "LoomBridge",
        "LoomWireBytes", "LoomAudioPayload", "HostInput", "LinuxPortal", "CLoomHost", "CLoomBridge",
        "PathRaster", "PlatformServices", "PlatformLinux", "PlatformWindows", "ContentDigest", "TelegramRust")})
    return objects


def swiftpm(root, label):
    directory = root / label
    directory.mkdir()
    for folder in ("home", "tmp", "cache", "config", "runtime"):
        (directory / folder).mkdir(mode=0o700)
    stage(label + "-swift-sources")
    shutil.copytree(root / "tg", directory / "tg", symlinks=True)
    packages = directory / "tg/packages"
    loom = packages / "Loom"
    desktop = loom / DESKTOP
    if label == "B":
        apply_candidate(loom)
    verify_sources(loom, label)
    for project in (desktop, loom, packages / "PlatformServices", packages / "TelegramRust", packages / "BoundedInflate"):
        manifest = (project / "Package.swift").read_text()
        check(not re.search(r"\.package\([^)]*\burl:|\.binaryTarget\(|https?://", manifest))
        check(not (project / "Package.resolved").exists())
    scratch = directory / "swift"
    env = swift_environment(directory)

    def invoke(*args, limit):
        limit = min(limit, int(calendar.timegm(time.strptime("2026-12-30 17:43:55", "%Y-%m-%d %H:%M:%S")) - time.time()))
        check(limit > 0)
        command = ["/usr/bin/timeout", "--kill-after=10s", str(limit), "swift", *args]
        started = time.monotonic()
        with subprocess.Popen(command, cwd=desktop, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            while True:
                try:
                    output, error = child.communicate(timeout=60)
                except subprocess.TimeoutExpired:
                    output = None
                    if time.monotonic() - started > limit + 15:
                        child.kill()
                        raise
                objects = sum(1 for _ in scratch.rglob("*.o"))
                modules = sum(1 for _ in scratch.rglob("*.swiftmodule"))
                print(f"TRAY step={phase} seconds={int(time.monotonic() - started)}"
                      f" objects={objects} modules={modules} available_mib={memory()}", flush=True)
                if output is not None:
                    break
        if child.returncode:
            compilation_summary(error + output)
            reason = "timeout" if child.returncode in (124, 137) else error_kind(error + output)
            print(f"TRAY step={phase} exit={child.returncode} reason={reason}", flush=True)
            raise RuntimeError()
        return output.decode()

    stage(label + "-package")
    common = ["--scratch-path", scratch, "--disable-automatic-resolution"]
    targets = json.loads(invoke("package", *common, "describe", "--type", "json", limit=120))
    check({"LinuxPortal", "LinuxPortalTests"} <= {target["name"] for target in targets["targets"]})
    common.extend(["--build-system", "native", "-c", "release"])
    flags = ["-j", "2", "-Xswiftc", "-enable-testing"]
    stage(label + "-portal")
    invoke("build", *common, "--target", "LinuxPortal", *flags, limit=1200)
    stage(label + "-objects")
    build = Path(invoke("build", *common, "--show-bin-path", limit=90).strip()).resolve()
    check(build.is_relative_to(scratch) and build.name == "release")
    objects = portal_objects(build, label)
    check(any(file.parent.name == "LinuxPortal.build" for file in objects))
    check(any(file.parent.name == "CLoomHost.build" for file in objects))
    check(any(file.parent.name == "CLoomBridge.build" for file in objects))
    check(sum(file.parent.name == "LoomBridge.build" for file in objects) == 1)
    check(not any("Tests.build" in str(file) for file in objects))
    stage(label + "-suite-target")
    invoke("build", *common, "--target", "LinuxPortalTests", *flags, limit=600)
    verify_sources(loom, label)
    check(not (directory / "libloom_gpui.so").exists())
    tests = loom / TESTS
    suite = sorted((build / "LinuxPortalTests.build").glob("*.o"))
    check(len(suite) == 37 and {f.stem.removesuffix(".swift") for f in suite} == {f.stem for f in tests.glob("*.swift")})
    stage(label + "-modules")
    modules = build / "Modules"
    check(all((modules / (name + ".swiftmodule")).exists() for name in ("LinuxPortal", "LinuxPortalTests")))
    options = ["swiftc", "-swift-version", "5", "-O", "-emit-object", "-enable-testing",
               "-package-name", "desktop", "-DSWIFT_PACKAGE", "-module-cache-path", directory / "clang",
               "-I", modules]
    bridge = loom / "rust/bridge/include"
    telegram = packages / "TelegramRust/Sources/CTelegramRust"
    for folder, include in ((build / "CLoomHost.build", desktop / "Sources/CLoomHost/include"),
                            (bridge, bridge), (telegram, telegram)):
        module_map = folder / "module.modulemap"
        check(module_map.is_file() and include.is_dir())
        options.extend(["-Xcc", f"-fmodule-map-file={module_map}", "-Xcc", f"-I{include}"])
    main = directory / "main.swift"
    expected = swift_tests(tests, label, main)
    products = {}
    for name, source in (("suite", main), ("probe", HERE / "TrayProbe.swift")):
        stage(label + "-" + name + "-compile")
        target = directory / (name + ".o")
        run(*options, "-module-name", "TrayClient_" + name, source, "-o", target,
            cwd=desktop, env=env, limit=180)
        products[name] = digest(target)
    state = {"output": str(build.relative_to(scratch)), "objects": {str(f.relative_to(build)): digest(f) for f in objects},
             "suite": {str(f.relative_to(build)): digest(f) for f in suite}, "products": products, "expected": expected}
    (directory / "swift.json").write_text(json.dumps(state))
    print(f"TRAY variant={label} portal=1 target=1 objects={len(objects)} test_objects={len(suite)}", flush=True)
    disk(root)


def swift(label, directory):
    loom = directory / "tg/packages/Loom"
    desktop = loom / DESKTOP
    env = swift_environment(directory)
    env["PATH"] += ":/usr/lib/llvm-18/bin"
    check(shutil.which("ld.lld", path=env["PATH"]))
    verify_sources(loom, label)
    state = json.loads((directory / "swift.json").read_text())
    scratch = directory / "swift"
    build = (scratch / state["output"]).resolve()
    check(build.is_relative_to(scratch) and build.name == "release")

    def verified(records):
        objects = []
        for path, expected in records.items():
            file = (build / path).resolve()
            check(file.is_relative_to(build) and file.suffix == ".o" and digest(file) == expected)
            objects.append(file)
        return objects

    objects = verified(state["objects"])
    check(len(objects) == 958 and not any(tool_object(build, file) for file in objects))
    suite = verified(state["suite"])
    check(any(f.parent.name == "LinuxPortal.build" for f in objects))
    check(not any("Tests.build" in str(f) for f in objects))
    check(len(suite) == 37 and all(f.parent.name == "LinuxPortalTests.build" for f in suite))
    expected = state["expected"]
    check(len(expected) == 7 and set(expected) == SWIFT_KEPT | SWIFT_AB[label])
    for name in ("suite", "probe"):
        check(digest(directory / (name + ".o")) == state["products"][name])

    def invoke(*args):
        return run(*args, cwd=desktop, env=env, limit=300)

    def link(name, extra, optional=False):
        stage(label + "-" + name + "-link-" + str(len(extra)))
        files = [directory / (name + ".o"), *objects, *extra]
        check(len(set(files)) == len(files) and all(re.fullmatch(r"[a-zA-Z0-9_./+-]+", str(f)) for f in files))
        listing = directory / (name + ".LinkFileList")
        listing.write_text("".join(str(f) + "\n" for f in files))
        options = ["swiftc", "@" + str(listing), "-o", directory / name,
                   "-use-ld=lld", "-Xlinker", "-z", "-Xlinker", "nostart-stop-gc", "-L", directory,
                   "-lloom_gpui", "-lxcb", "-lxkbcommon", "-lxkbcommon-x11", "-lasound", "-l_FoundationICU",
                   "-lfreetype", "-lfontconfig", "-Xlinker", "-rpath", "-Xlinker", directory]
        return run(*options, cwd=desktop, env=env, limit=300, optional=optional) is not None

    executable = directory / "suite"
    probe = directory / "probe"
    if not link("suite", suite, optional=True):
        print(f"TRAY variant={label} full_suite_link=0 retry=two_test_objects", flush=True)
        selected = [f for f in suite if f.stem.removesuffix(".swift") in ("HostStatusBusTests", "HostMainQueueTests")]
        check(len(selected) == 2)
        link("suite", selected)
    link("probe", [])
    stage(label + "-ldd")
    for program in (executable, probe):
        linked = invoke("ldd", program)
        check("not found" not in linked and "libloom_bridge" not in linked)
        destinations = re.findall(r"^\s*libloom_gpui\.so => (\S+) ", linked, re.M)
        check(destinations == [str(directory / "libloom_gpui.so")])
    stage(label + "-swift-tests")
    output = run("dbus-run-session", "--config-file=" + str(desktop / "Tests/search/session.conf"), "--", executable,
                 cwd=directory, env=env, limit=90, merged=True)
    passed = re.findall(r"^Test Case '[^']*\.(test\w+)(?:\(\))?' passed", output, re.M)
    check(sorted(passed) == sorted(expected) and "Executed 7 tests, with 0 failures" in output)
    print(f"TRAY variant={label} swift_pass={len(passed)}", flush=True)
    return len(passed)


def session(root, label, mode):
    config = root / "tg/packages/Loom/Devkit/desktop/Tests/search/session.conf"
    with tempfile.TemporaryDirectory(dir=root / "tmp") as work:
        env = dict(os.environ, HOME=work, XDG_RUNTIME_DIR=work, TMPDIR=work)
        result = run("dbus-run-session", "--config-file=" + str(config), "--", "/usr/bin/python3", "-I", "-B",
                     HERE / "tray_session.py", root / label / "probe", mode, cwd=work, env=env, limit=120)
    return json.loads(result)


def compare(proofs):
    a, b = proofs
    check(a == b and re.fullmatch(r"[a-f0-9]{64}", a["proof"]))
    counts = {key: a[key] for key in ("registered", "updates", "layouts", "callbacks", "rows")}
    check(counts == dict(registered=3, updates=7, layouts=21, callbacks=279, rows=56))
    print("TRAY equal=1 " + " ".join(f"{key}={value}" for key, value in counts.items()), flush=True)
    print(f"TRAY bridge_calls_by_source_A={a['updates'] + a['rows']} bridge_calls_by_source_B={b['updates']}", flush=True)


def summarize(by_variant):
    lines = []
    for shape, rows in (("small", 3), ("nested", 7), ("wide", 48)):
        proofs = {report[shape]["proof"] for group in by_variant.values() for report in group}
        check(len(proofs) == 1 and re.fullmatch(r"[a-f0-9]{64}", next(iter(proofs))))
        for label in ("A", "B"):
            runs = [run[shape] for run in by_variant[label]]
            check(len(runs) == 6 and all(item["rows"] == rows for item in runs))
            for metric, size in (("local", 50), ("roundtrip", 20)):
                samples = [run[metric] for run in runs]
                check(all(len(one) == size for one in samples))
                flat = sorted(n for one in samples for n in one)
                check(all(type(n) is int and 0 < n < 120_000_000_000 for n in flat))
                medians = [int(statistics.median(one)) for one in samples]
                lines.append(f"TRAY variant={label} shape={shape} metric={metric} samples={len(flat)}"
                      f" median_ns={int(statistics.median(flat))} p95_ns={flat[math.ceil(0.95 * len(flat)) - 1]}"
                      f" run_min_ns={min(medians)} run_max_ns={max(medians)}"
                      f" rows={rows} bridge_calls_by_source={rows + 1 if label == 'A' else 1}")
    print("\n".join(lines), flush=True)


def offline(root, initial):
    stage("offline")
    check(os.geteuid() != 0 and os.readlink("/proc/self/ns/net") != initial)
    check({name for _, name in socket.if_nameindex()} == {"lo"})
    check(os.environ.get("DBUS_SYSTEM_BUS_ADDRESS") == SYSTEM)
    check(not any(os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS")))
    check(os.environ.get("CARGO_NET_OFFLINE") == "true")
    check(Path.cwd() == root and root.stat().st_uid == os.getuid())
    run("/usr/bin/python3", "-I", "-B", "-c", "import dbus.service, gi.repository.GLib")
    jobs = min(3, len(os.sched_getaffinity(0)), max(1, memory() // 4096))
    print(f"TRAY cargo_jobs={jobs}", flush=True)
    loom = root / "tg/packages/Loom"
    locks = [loom / "Devkit/gpui/Cargo.lock", root / "tg/rust/window/Cargo.lock"]
    frozen = list(map(digest, locks))
    groups, suites, binaries = {}, [], {}
    for label in ("A", "B"):
        directory = root / label
        if label == "B":
            stage("switch")
            apply_candidate(loom)
        verify_sources(loom, label)
        groups[label] = rust(root, label, directory, jobs)
        suites.append(swift(label, directory))
        binaries[label] = [digest(directory / name) for name in ("libloom_gpui.so", "probe", "suite")]
        stage(label + "-startup")
        check(session(root, label, "startup") == dict(kind="events", bytes=[], samples=[]))
        disk(root)
        check(list(map(digest, locks)) == frozen)
    check(groups["B"] == groups["A"] | MIGRATED)
    check(all(a != b for a, b in zip(binaries["A"], binaries["B"])))
    proofs = []
    for label in ("A", "B"):
        stage(label + "-private-bus")
        directory = root / label
        check(binaries[label] == [digest(directory / name) for name in ("libloom_gpui.so", "probe", "suite")])
        proofs.append(session(root, label, "verify"))
    compare(proofs)
    stage("release")
    samples = {"A": [], "B": []}
    for label in "ABBA" + "BAAB" + "ABBA":
        samples[label].append(session(root, label, "measure"))
    summarize(samples)
    check(suites == [7, 7])
    stage("complete")


if __name__ == "__main__":
    try:
        if len(sys.argv) == 1:
            with tempfile.TemporaryDirectory(prefix="tc-100715-", dir=os.environ["RUNNER_TEMP"]) as folder:
                prepare(Path(folder).resolve())
        else:
            offline(Path(sys.argv[1]), sys.argv[2])
    except Exception as error:
        lines = [frame.lineno for frame in traceback.extract_tb(error.__traceback__) if frame.filename == __file__]
        print(f"TRAY failed={phase} line={lines[-1] if lines else 0} timeout={int(isinstance(error, subprocess.TimeoutExpired))}", flush=True)
        sys.exit(1)
