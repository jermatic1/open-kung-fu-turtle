"""Web server (Microdot) on port 80, in its own thread so the USB REPL stays free.

Modules add routes to `app`. Static files come from the tables in ASSETS ({path: bytes}; a
"<path>.gz" entry is sent gzip-encoded, or decompressed for clients without gzip in
Accept-Encoding) and are matched after every other route.

The web app (web/, frozen in as module web_assets by firmware/scripts/freeze_web.py) is added
to ASSETS on import, and "/" then redirects to it. Order per request: the captive portal's
before_request hook, then routes in registration order (API, /setup), then static files, and
last the app's index.html for any other GET outside /api/ (the single-page app routes itself).
"""
import _thread
import asyncio
import io

try:
    import deflate

    def _gunzip(data):
        return deflate.DeflateIO(io.BytesIO(data), deflate.GZIP).read()
except ImportError:
    from gzip import decompress as _gunzip

from microdot import Microdot, Request, Response

Request.max_content_length = Request.max_body_length = 256 * 1024

app = Microdot()
ASSETS = []
HOME = None  # where "/" redirects; None serves the Wi-Fi setup page

try:
    from web_assets import ASSETS as _frozen
    ASSETS.extend(_frozen)
    HOME = "/drive"
except ImportError:
    pass
_TYPES = {
    "html": "text/html", "js": "application/javascript", "css": "text/css",
    "json": "application/json", "png": "image/png", "jpg": "image/jpeg", "svg": "image/svg+xml",
    "ico": "image/x-icon", "wav": "audio/wav", "mp3": "audio/mpeg", "woff2": "font/woff2",
    "gif": "image/gif", "xml": "text/xml", "txt": "text/plain", "py": "text/plain",
}


@app.after_request
def _allow_any_origin(req, res):
    res.headers["Access-Control-Allow-Origin"] = "*"
    return res


def content_type(path):
    return _TYPES.get(path.rsplit(".", 1)[-1].lower(), "application/octet-stream")


def find_static(path):
    """(bytes, gzipped) for a static path ("/dir/" means "/dir/index.html"), or None."""
    if path.endswith("/"):
        path += "index.html"
    for table in ASSETS:
        if path + ".gz" in table:
            return table[path + ".gz"], True
        if path in table:
            return table[path], False
    return None


def static(req, path):
    """Serve a static file (path without the leading "/"), else the web app's index.html."""
    path = "/" + path
    found = find_static(path)
    if found is None and not path.startswith("/api/") and "." not in path.rsplit("/", 1)[-1]:
        path = "/index.html"
        found = find_static(path)
    if found is None:
        return "not found", 404
    if path.endswith("/"):
        path += "index.html"
    data, gz = found
    if path.startswith("/_app/immutable/"):
        cache = "max-age=86400, immutable"
    elif path.endswith(".html"):
        cache = "no-cache"
    else:
        cache = "max-age=86400"
    headers = {"Content-Type": content_type(path), "Cache-Control": cache}
    if gz and "gzip" in req.headers.get("Accept-Encoding", ""):
        headers["Content-Encoding"] = "gzip"
    elif gz:
        data = _gunzip(data)
    return Response(data, headers=headers)


async def _every(seconds, fn):
    while True:
        try:
            fn()
        except Exception as e:
            print("web: %s: %r" % (fn.__name__, e))
        await asyncio.sleep(seconds)


async def _main(port, periodic):
    for seconds, fn in periodic:
        asyncio.create_task(_every(seconds, fn))
    await app.start_server(port=port)


def start(port=80, periodic=()):
    """Serve in a new thread; periodic is [(seconds, fn)] run on the server's event loop."""
    app.route("/<path:path>")(static)
    _thread.stack_size(16 * 1024)
    _thread.start_new_thread(asyncio.run, (_main(port, periodic),))
