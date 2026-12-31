# SPDX-License-Identifier: Apache-2.0
"""Windows Xbox companion for direct S3 controller input and Cam Link capture."""
import argparse
import concurrent.futures
import datetime
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / "ignore/companion"
# Physical cable-swap result, not the original provisioning order.
SAVED = {f"p{i}": bytes.fromhex(mac) for i, mac in enumerate(
    ["d4059244aa94", "ac276eb0cea4", "a0f262ebf760", "ac276eb0d5d0"], 1)}
PLAYERS = SAVED.copy()
ORDER = LOCAL / "order.txt"
WIRE = struct.Struct("<4sBB2xIII6s2x20s32s")
NEUTRAL = bytes([0, 20]) + bytes(18)
DIGITAL = "up down left right start back ls rs".split()
ANALOG = "a b x y black white lt rt".split()


def pairing():
    pointer = LOCAL / "pairing-path.txt"
    path = ROOT / ".env.s3-route"
    if "XBOX_PAIRING" in os.environ:
        path = Path(os.environ["XBOX_PAIRING"])
    elif not path.exists() and pointer.exists():
        path = Path(pointer.read_text(encoding="utf-8-sig").strip())
    if not path.exists():
        raise ValueError("Set XBOX_PAIRING to .env.s3-route or a private S3 defaults file")
    data = path.read_text(encoding="utf-8-sig").strip()
    if data.startswith("{"):
        config = json.loads(data)
        raw = config.get("key", "")
        for slot, mac in config.get("players", {"1": config.get("mac")}).items():
            if mac and mac.lower().replace(":", "") != SAVED.get("p" + slot, b"").hex():
                raise ValueError("Pairing profile conflicts with docs/CONTROLLER-HANDOFF.md")
    else:
        match = re.search(r'^CONFIG_KVM_XBOX_S3_KEY="([a-fA-F0-9]{64})"', data, re.M)
        raw = match[1] if match else ""
    if not isinstance(raw, str) or not re.fullmatch("[a-fA-F0-9]{64}", raw):
        raise ValueError("Invalid S3 pairing key")
    return bytes.fromhex(raw)


def ffmpeg():
    exe = os.getenv("XBOX_FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        try:
            import imageio_ffmpeg
        except ImportError:
            raise ValueError("Install FFmpeg or run python -m pip install imageio-ffmpeg")
        exe = imageio_ffmpeg.get_ffmpeg_exe()
    return [exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
            "-f", "dshow", "-rtbufsize", "128M", "-i",
            "video=" + os.getenv("XBOX_CAMERA", "Cam Link 4K")]


def capture(seconds, output):
    suffix = ".mp4" if seconds else ".png"
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = Path(output) if output else LOCAL / (stamp + suffix)
    if path.suffix.lower() != suffix:
        raise ValueError("Expected " + suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    options = (["-t", str(seconds), "-c:v", "libx264", "-preset", "veryfast",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart"] if seconds else
               ["-vf", "trim=start=0.35", "-frames:v", "1", "-update", "1"])
    subprocess.run(ffmpeg() + options + [str(path.absolute())], check=True, timeout=seconds + 15)
    if not path.stat().st_size:
        raise ValueError("No video captured")
    print(path.absolute())


def hello(raw, key):
    if len(raw) != WIRE.size or not hmac.compare_digest(
            raw[48:], hmac.digest(key, raw[:48], "sha256")):
        return None
    magic, kind, flags, _, boot, _, mac, _, _ = WIRE.unpack(raw)
    if magic == b"X3P1" and kind == 1:
        for player, identity in PLAYERS.items():
            if mac == identity:
                return player, boot, bool(flags & 1)


def discover(sock, key, targets, timeout):
    sock.bind(("", 3335))
    found = {}
    deadline = time.monotonic() + timeout
    seen = 0
    while time.monotonic() < deadline:
        sock.settimeout(max(.001, deadline - time.monotonic()))
        try:
            raw, (ip, _) = sock.recvfrom(65535)
        except socket.timeout:
            break
        seen += raw.startswith(b"X3P1")
        info = hello(raw, key)
        if info and info[0] in targets:
            found[info[0]] = (ip, *info[1:])
            if len(found) == len(targets):
                break
    if not found:
        print(f"Received {seen} X3P1 packets, no paired announcements", file=sys.stderr)
    return found


def status(ip):
    conn = http.client.HTTPConnection(ip, 80, timeout=2)
    try:
        conn.request("GET", "/status")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Unexpected receiver status")
        data = response.read(1024).decode()
        return dict(part.strip().split(": ", 1) for part in data.replace("\n", "|").split("|")
                    if ": " in part)
    finally:
        conn.close()


def inspect_all(found):
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        tasks = {p: pool.submit(status, info[0]) for p, info in found.items()}
        results = {}
        for p, task in tasks.items():
            try:
                results[p] = task.result()
            except (OSError, http.client.HTTPException, ValueError) as e:
                print(p, "status unavailable", e, file=sys.stderr)
                results[p] = {}
        return results


def report(controls):
    data = bytearray(NEUTRAL)
    for item in controls.lower().split("+"):
        name, _, value = item.partition("=")
        if name in DIGITAL and "=" not in item:
            data[2] |= 1 << DIGITAL.index(name)
        elif name in ANALOG:
            level = float(value) if "=" in item else 1
            if not 0 <= level <= 1:
                raise ValueError("Pressure must be 0..1")
            data[4 + ANALOG.index(name)] = round(level * 255)
        elif name in ("leftstick", "rightstick"):
            x, y = map(float, value.split(","))
            if not all(-1 <= v <= 1 for v in (x, y)):
                raise ValueError("Stick coordinates must be -1..1")
            struct.pack_into("<hh", data, 12 if name == "leftstick" else 16,
                             *(round(v * (32768 if v < 0 else 32767)) for v in (x, y)))
        else:
            raise ValueError("Unknown control " + item)
    return bytes(data)


def transmit(sock, key, found, states, ms):
    session = secrets.randbits(32)
    sequence = 0

    def send(release):
        nonlocal sequence
        sequence += 1
        for p, state in states.items():
            ip, boot, _ = found[p]
            raw = WIRE.pack(b"X3P1", 2, 0, sequence, session, boot, PLAYERS[p],
                            NEUTRAL if release else state, bytes(32))
            packet = raw[:48] + hmac.digest(key, raw[:48], "sha256")
            try:
                sock.sendto(packet, (ip, 3334))
            except OSError as error:
                if not release:
                    raise
                # A lost route must not prevent neutral delivery to the other pads.
                print(p, "neutral send failed:", error, file=sys.stderr)

    deadline = time.monotonic() + ms / 1000
    try:
        while time.monotonic() < deadline:
            send(False)
            time.sleep(max(0, min(.020, deadline - time.monotonic())))
    finally:
        for _ in range(3):
            send(True)
            time.sleep(.020)

def ready(info, stats):
    return (info[2] and stats.get("USB host") == "configured" and stats.get("XID open") == "yes"
            and all(stats.get(k, "").isdigit() for k in ("P4 reports", "host consumed"))
            and stats.get("suspended") == "no" and stats.get("routing") == "waiting"
            and stats.get("held") == "-")


def delta(before, after, field):
    return int(after.get(field, "-1")) - int(before[field])


def changed_receiver(before, after, assigned):
    changed = [p for p in SAVED if before[p][1] != after[p][1]]
    if len(changed) != 1 or changed[0][1] in assigned:
        raise ValueError("Expected exactly one new receiver reboot. No mapping saved.")
    return changed[0][1]


def calibrate():
    key = pairing()

    def sample():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            found = discover(sock, key, SAVED, 8)
        if len(found) != 4 or not all(info[2] for info in found.values()):
            raise ValueError("Need four configured receivers. No mapping saved.")
        return found

    before = sample()
    order = ""
    for port in range(1, 4):
        input(f"Unplug and reconnect only physical port {port}. Wait 10 seconds, then Enter. ")
        after = sample()
        order += changed_receiver(before, after, order)
        print(f"Port {port} uses saved receiver {order[-1]}")
        before = after
    order += next(n for n in "1234" if n not in order)
    print("Physical ports 1-4 use saved receivers", order, "(fourth by elimination)")
    if input("Save companion-only order? [y/N] ").lower() == "y":
        LOCAL.mkdir(parents=True, exist_ok=True)
        ORDER.write_text(order + "\n", encoding="ascii")
    return True


def controllers(args, states):
    targets = list(states or PLAYERS)
    key = pairing()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        found = discover(sock, key, targets, args.timeout)
        before = inspect_all(found)
        available = True
        for p in targets:
            label = f"{p} {PLAYERS[p].hex(':')}"
            if p not in found:
                print(label, "no authenticated announcement")
                available = False
                continue
            stats = before[p]
            print(label, found[p][0], "USB", found[p][2], "XID", stats.get("XID open"),
                  "routing", stats.get("routing"), "held", stats.get("held"),
                  "consumed", stats.get("host consumed"))
            available &= ready(found[p], stats)
        if not available or not states:
            return available
        during = {}
        if args.command == "check":
            # Observe each held label while the independent 50 Hz sender is running.
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                task = pool.submit(transmit, sock, key, found, states, args.ms)
                time.sleep(.22)
                during = inspect_all(found)
                task.result()
        else:
            transmit(sock, key, found, states, args.ms)
        time.sleep(.55)
        after = inspect_all(found)
        for p in targets:
            if not after[p]:
                print(p, "unverified")
                available = False
                continue
            accepted = delta(before[p], after[p], "P4 reports")
            consumed = delta(before[p], after[p], "host consumed")
            released = ready(found[p], after[p])
            ok = accepted > 0 and consumed > 0 and released
            held = during.get(p, {}).get("held")
            if args.command == "check":
                ok &= held == CHECK[p][1] and during[p].get("routing") == "active"
                ok = (ok and delta(before[p], during[p], "host consumed") > 0
                      and delta(during[p], after[p], "host consumed") > 0)
            print(p, "OK" if ok else "UNVERIFIED", "accepted", accepted,
                  "USB completions", consumed, "released", released,
                  "observed " + str(held) if during else "")
            available &= ok
        return available


CHECK = {"p1": ("0,0.55", "RS-U"), "p2": ("0,-0.55", "RS-D"),
         "p3": ("-0.55,0", "RS-L"), "p4": ("0.55,0", "RS-R")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=3, help="Discovery seconds")
    parser.add_argument("--order", default=os.getenv("XBOX_ORDER"),
                        help="Saved receiver numbers in physical port order")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Listen for all four S3s without sending controls")
    commands.add_parser("calibrate", help="Identify sockets by reconnecting one adapter at a time")
    commands.add_parser("check", help="Move all four right sticks for 900 ms and verify S3 status")
    for name in ("press", "hold", "stick", "send"):
        sub = commands.add_parser(name)
        if name == "send":
            sub.add_argument("assignments", nargs="+", metavar="PLAYER:CONTROLS")
            sub.add_argument("--ms", type=int, default=150)
            continue
        sub.add_argument("player", choices=[*PLAYERS, "all"], type=str.lower)
        if name == "stick":
            sub.add_argument("side", choices=["left", "right"])
            sub.add_argument("x", type=float)
            sub.add_argument("y", type=float)
        else:
            sub.add_argument("buttons", help="e.g. a+lt=0.5+rightstick=0,1")
        sub.add_argument("ms", type=int, nargs="?" if name != "hold" else None, default=150)
    for name in ("screenshot", "record"):
        sub = commands.add_parser(name)
        if name == "record":
            sub.add_argument("seconds", type=int)
        sub.add_argument("output", nargs="?")
    args = parser.parse_args()
    if args.command in ("screenshot", "record"):
        if args.command == "record" and not 1 <= args.seconds <= 3600:
            parser.error("Expected 1..3600 seconds")
        capture(getattr(args, "seconds", 0), args.output)
        return True
    if args.command == "calibrate":
        return calibrate()
    if args.order is None:
        args.order = ORDER.read_text().strip() if ORDER.exists() else "1234"
    if sorted(args.order) != list("1234") or not .1 <= args.timeout <= 30:
        parser.error("Use a permutation of 1234 and timeout of 0.1..30 seconds")
    PLAYERS.update({p: SAVED["p" + n] for p, n in zip(SAVED, args.order)})
    states = {}
    if args.command == "check":
        args.ms = 900
        states = {p: report("rightstick=" + v[0]) for p, v in CHECK.items()}
    elif args.command == "send":
        for item in args.assignments:
            p, _, controls = item.lower().partition(":")
            if p not in PLAYERS or p in states:
                parser.error("Expected unique p1:controls through p4:controls")
            states[p] = report(controls)
    elif args.command != "status":
        controls = (f"{args.side}stick={args.x},{args.y}" if args.command == "stick"
                    else args.buttons)
        states = {p: report(controls) for p in (PLAYERS if args.player == "all" else [args.player])}
    if states and not 1 <= args.ms <= 60000:
        parser.error("Expected 1..60000 ms")
    return controllers(args, states)


if __name__ == "__main__":
    try:
        sys.exit(0 if main() else 1)
    except (OSError, ValueError, EOFError, subprocess.SubprocessError, KeyboardInterrupt) as error:
        sys.exit(f"Companion stopped: {error}")
