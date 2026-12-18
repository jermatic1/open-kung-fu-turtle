#!/usr/bin/env python3
"""Install an app image into the inactive OTA slot of a running robot over Wi-Fi.

    python3 -I scripts/install_via_http.py IMAGE --host <host> [--set-boot] [--reset]

Same as install_via_micropython.py (streamed to the partition in base64 chunks, CRC32 verified)
but the code goes through POST /api/run and its output comes back from GET /api/log, so no USB
cable is needed. Other code running through /api/run must finish first.
"""
import argparse
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from install_via_micropython import DEVICE_RESET, install  # noqa: E402

END = "_END_"
STEP_TIMEOUT = 60


def http(host, method, path, body=None, timeout=30):
    req = urllib.request.Request("http://%s%s" % (host, path), data=body, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode(errors="replace")


def exec_remote(host, code):
    """Run code through /api/run and return its console output."""
    if code == DEVICE_RESET:
        try:
            http(host, "POST", "/api/run", code.encode(), timeout=5)
        except (urllib.error.URLError, OSError):
            pass  # the link drops as the device resets
        return ""
    http(host, "GET", "/api/log")  # drain
    try:
        http(host, "POST", "/api/run", (code + "\nprint(%r)" % END).encode())
    except urllib.error.HTTPError as e:
        sys.exit("robot refused /api/run: %s %s" % (e.code, e.read().decode(errors="replace")))
    out, t0 = "", time.monotonic()
    while END not in out:
        if time.monotonic() - t0 > STEP_TIMEOUT:
            sys.exit("robot did not finish:\n" + out[-500:])
        time.sleep(0.2)
        out += http(host, "GET", "/api/log")
        if "Traceback" in out:
            sys.exit("error on the robot:\n" + out[-1000:])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--host", required=True)
    ap.add_argument("--chunk", type=int, default=8192, help="raw bytes per request (multiple of 4096)")
    ap.add_argument("--set-boot", action="store_true")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    with open(a.image, "rb") as f:
        data = f.read()
    install(data, lambda code: exec_remote(a.host, code), a.chunk, a.set_boot, a.reset)


if __name__ == "__main__":
    main()
