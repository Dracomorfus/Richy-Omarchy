"""Optional negotiated idle-memory trim, only for guests with live balloon statistics."""
import json
import re
import socket
import sys
import time

MIB = 1024 * 1024


def target(actual, record, now):
    if not isinstance(record, dict) or not isinstance(record.get("stats"), dict):
        return None
    stamp = record.get("last-update")
    if type(stamp) not in (int, float) or not 0 <= now - stamp <= 15 or actual <= 4096:
        return None
    stats = record["stats"]
    free = stats.get("stat-available-memory", stats.get("stat-free-memory"))
    if type(free) is not int or not 2304 <= free // MIB <= actual:
        return None
    # Keep at least 4 GiB in the guest and leave 2 GiB beyond observed usage.
    size = max(4096, actual - free // MIB + 2048)
    return ((size + 255) // 256) * 256


def read_prompt(sock):
    data = b""
    while not data.endswith(b"(qemu) "):
        part = sock.recv(16384)
        if not part or len(data) > 65536:
            raise ValueError("Unexpected monitor reply")
        data += part
    return data.decode(errors="replace")


def command(sock, text):
    sock.sendall((text + "\n").encode("ascii"))
    return read_prompt(sock)


def main():
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(0.6)
        sock.connect("/run/shm/monitor.sock")
        read_prompt(sock)
        if len(sys.argv) == 2 and re.fullmatch(r"[0-9]{4,7}", sys.argv[1]):
            command(sock, "balloon " + sys.argv[1])
            return
        if len(sys.argv) != 1:
            raise ValueError("Invalid restore value")
        def actual():
            match = re.search(r"actual=(\d+)", command(sock, "info balloon"))
            return int(match[1]) if match else 0
        before = actual()
        if not 4096 < before <= 9999999:
            return
        data = command(sock, "qom-get /machine/peripheral/balloon0 guest-stats")
        start = re.search(r'\{\s*"(?:stats|last-update)"', data)
        if not start:
            return
        record, _ = json.JSONDecoder().raw_decode(data[start.start():])
        size = target(before, record, time.time())
        if size is None or size >= before:
            return
        print(before, flush=True)
        command(sock, f"balloon {size}")
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and actual() > size + 32:
            time.sleep(0.08)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError):
        print("Guest memory adjustment unavailable.", file=sys.stderr)
