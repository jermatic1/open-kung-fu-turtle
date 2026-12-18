"""UDP services in one thread: the captive-portal DNS (hotspot only) and discovery.

Discovery: send "kung-fu" to UDP port DISCOVERY_PORT (broadcast is fine); each robot replies
to the sender with JSON {"name", "ip", "version"}.
"""
import _thread
import json
import select
import socket

import robot
from robot import _dns, wifi

DISCOVERY_PORT = 47220
_QUERY = b"kung-fu"


def _udp(addr, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((addr, port))
    return s


def _serve():
    dns = _udp("0.0.0.0", 53)
    disc = _udp("0.0.0.0", DISCOVERY_PORT)
    poll = select.poll()
    poll.register(dns, select.POLLIN)
    poll.register(disc, select.POLLIN)
    while True:
        for sock, _ in poll.poll():
            try:
                data, peer = sock.recvfrom(512)
                on_ap = peer[0].startswith("192.168.4.")
                if sock is dns:
                    answer = _dns.reply(data, wifi.AP_IP) if on_ap else None
                elif data.strip() == _QUERY:
                    ip = wifi.AP_IP if on_ap else wifi.status()["sta"].get("ip")
                    answer = json.dumps({"name": wifi.name(), "ip": ip, "version": robot.version()})
                else:
                    answer = None
                if answer:
                    sock.sendto(answer, peer)
            except Exception as e:
                print("udp:", repr(e))


def start():
    _thread.stack_size(8 * 1024)
    _thread.start_new_thread(_serve, ())
