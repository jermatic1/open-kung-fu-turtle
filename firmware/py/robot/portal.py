"""Captive portal on the hotspot: phones that join are sent to the setup page.

Requests from hotspot clients for other hosts, and the OS connectivity checks, redirect to
/setup. After a successful join the page posts /api/portal/done, and from then on that client's
checks get the "online" answers so the sign-in sheet closes. Once a home network is saved, every
client gets them.
"""
from microdot import Response

from robot import web, wifi
from robot._page import PAGE

SETUP_URL = "http://%s/setup" % wifi.AP_IP
_ONLINE = {
    "/generate_204": ("", 204),
    "/gen_204": ("", 204),
    "/hotspot-detect.html": "<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>",
    "/library/test/success.html": "<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>",
    "/connecttest.txt": "Microsoft Connect Test",
    "/ncsi.txt": "Microsoft NCSI",
    "/success.txt": "success\n",
}
_done = set()


def _ours(host):
    host = host.split(":")[0].lower()
    return host in (wifi.AP_IP, wifi.name(), wifi.name() + ".local")


@web.app.before_request
def _captive(req):
    client = req.client_addr[0]
    if not client.startswith("192.168.4."):
        return None
    if req.path in _ONLINE:
        finished = client in _done or wifi.load().get("sta_ssid")
        return _ONLINE[req.path] if finished else Response.redirect(SETUP_URL)
    if not _ours(req.headers.get("Host", "")):
        return Response.redirect(SETUP_URL)
    return None


@web.app.route("/setup")
def setup(req):
    return PAGE, 200, {"Content-Type": "text/html", "Cache-Control": "no-store"}


@web.app.post("/api/portal/done")
def done(req):
    _done.add(req.client_addr[0])
    return {}
