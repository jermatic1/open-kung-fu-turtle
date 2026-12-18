"""Wi-Fi: the home network when one is saved, otherwise an open hotspot.

The hotspot runs only while there is no home network to be on: none saved, the saved one not
joined within JOIN_TIMEOUT_MS of boot, or lost for DROP_GRACE_MS. supervise() switches it.

Settings live in /wifi.json: "ap_ssid" (default kung-fu-XXXX), "ap_key" (blank: open hotspot),
"sta_ssid" and "sta_key" (the home network, saved once joining it succeeds).
"""
import json
import time

import network

CFG = "/wifi.json"
AP_IP = "192.168.4.1"
JOIN_TIMEOUT_MS = 20000
DROP_GRACE_MS = 30000
HOLD_AFTER_JOIN_MS = 60000  # keep the hotspot up so the setup page can show the outcome

_ap = network.WLAN(network.WLAN.IF_AP)
_sta = network.WLAN(network.WLAN.IF_STA)
_FAILURES = {
    getattr(network, "STAT_WRONG_PASSWORD", 202): "wrong password",
    getattr(network, "STAT_NO_AP_FOUND", 201): "network not found",
    getattr(network, "STAT_HANDSHAKE_TIMEOUT", 204): "wrong password",
    getattr(network, "STAT_ASSOC_FAIL", 203): "the network refused the connection",
}
# The latest join attempt: {"ssid", "state": connecting|connected|failed, "ip"?, "error"?}.
_join = {}
_name = None
_down = None  # (ticks when home Wi-Fi was found down, grace ms), or None while connected
_hold = None  # ticks until which the hotspot stays up after a join attempt finishes


def name():
    global _name
    if _name is None:
        mac = _ap.config("mac")
        _name = "kung-fu-%02x%02x" % (mac[4], mac[5])
    return _name


def load():
    try:
        with open(CFG) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(**changes):
    """Update /wifi.json; a value of None removes the key."""
    cfg = load()
    cfg.update(changes)
    cfg = {k: v for k, v in cfg.items() if v is not None}
    with open(CFG, "w") as f:
        json.dump(cfg, f)
    return cfg


def _hotspot(on):
    if on == _ap.active():
        return
    _ap.active(on)
    if on:
        cfg = load()
        ssid = cfg.get("ap_ssid", name())
        if cfg.get("ap_key"):
            _ap.config(ssid=ssid, key=cfg["ap_key"], security=network.WLAN.SEC_WPA_WPA2)
        else:
            _ap.config(ssid=ssid, security=network.WLAN.SEC_OPEN)


def start():
    """Start joining the saved home network, or bring up the hotspot if there is none."""
    global _down
    cfg = load()
    _sta.active(True)
    name()
    network.hostname(_name)
    if cfg.get("sta_ssid"):
        _down = (time.ticks_ms(), JOIN_TIMEOUT_MS)
        _sta.connect(cfg["sta_ssid"], cfg.get("sta_key", ""))
    else:
        _hotspot(True)


def supervise():
    """Call every few seconds: switch the hotspot on or off to suit the home network."""
    global _down, _hold
    joining = (join_status() or {}).get("state") == "connecting"
    now = time.ticks_ms()
    if not load().get("sta_ssid"):
        _hotspot(True)
    elif _sta.isconnected():
        _down = None
        if _hold is not None and time.ticks_diff(_hold, now) <= 0:
            _hold = None
        if _hold is None and not joining:
            _hotspot(False)
    elif _down is None:
        _down = (now, DROP_GRACE_MS)
    elif time.ticks_diff(now, _down[0]) > _down[1]:
        _hotspot(True)


def scan():
    """Visible networks, strongest first: [{"ssid", "rssi", "secure"}]."""
    _sta.active(True)
    best = {}
    for ssid, _, _, rssi, security, _ in _sta.scan():
        ssid = ssid.decode("utf-8", "ignore")
        if ssid and (ssid not in best or rssi > best[ssid]["rssi"]):
            best[ssid] = {"ssid": ssid, "rssi": rssi, "secure": security != 0}
    return sorted(best.values(), key=lambda n: -n["rssi"])


def join(ssid, key=""):
    """Start joining a home network; follow progress with join_status()."""
    _sta.active(True)
    _sta.disconnect()
    _sta.connect(ssid, key)
    _join.clear()
    _join.update(ssid=ssid, key=key, state="connecting", t0=time.ticks_ms())


def join_status():
    """Advance and return the latest join attempt (without the password), or None."""
    global _hold
    if not _join:
        return None
    if _join["state"] == "connecting":
        status = _sta.status()
        if _sta.isconnected():
            save(sta_ssid=_join["ssid"], sta_key=_join["key"])
            _join.update(state="connected", ip=_sta.ifconfig()[0])
        elif status in _FAILURES or time.ticks_diff(time.ticks_ms(), _join["t0"]) > JOIN_TIMEOUT_MS:
            _join.update(state="failed", error=_FAILURES.get(status, "timed out"))
            _sta.disconnect()
            cfg = load()
            if cfg.get("sta_ssid"):
                _sta.connect(cfg["sta_ssid"], cfg.get("sta_key", ""))
        if _join["state"] != "connecting" and _ap.active():
            _hold = time.ticks_add(time.ticks_ms(), HOLD_AFTER_JOIN_MS)
    return {k: v for k, v in _join.items() if k in ("ssid", "state", "ip", "error")}


def connect(ssid, key=""):
    """Join a home network from the REPL; returns the IP, or raises with the reason."""
    join(ssid, key)
    while True:
        st = join_status()
        if st["state"] == "connected":
            return st["ip"]
        if st["state"] == "failed":
            raise OSError(st["error"])
        time.sleep_ms(200)


def forget():
    """Forget the home network and bring up the hotspot."""
    save(sta_ssid=None, sta_key=None)
    _join.clear()
    _sta.disconnect()
    _hotspot(True)


def set_hotspot(ssid=None, key=None):
    """Rename the hotspot and/or set its password (8+ characters; "" makes it open)."""
    if key and len(key) < 8:
        raise ValueError("hotspot password needs 8+ characters")
    changes = {}
    if ssid is not None:
        changes["ap_ssid"] = ssid or None
    if key is not None:
        changes["ap_key"] = key or None
    save(**changes)
    if _ap.active():
        _hotspot(False)
        _hotspot(True)


def status():
    cfg = load()
    sta = {"ssid": cfg.get("sta_ssid"), "connected": _sta.isconnected()}
    if sta["connected"]:
        sta["ip"] = _sta.ifconfig()[0]
        sta["rssi"] = _sta.status("rssi")
    return {
        "name": name(),
        "ap": {"on": _ap.active(), "ssid": cfg.get("ap_ssid", name()), "ip": AP_IP,
               "open": not cfg.get("ap_key")},
        "sta": sta,
        "join": join_status(),
    }
