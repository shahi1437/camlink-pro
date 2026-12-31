"""Outer wall (v4.1.0), before any route runs: foreign sites cannot open our
sockets, one address cannot hoard them, and oversized bodies are dropped."""
from collections import Counter
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse

from .ratelimit import client_ip_from

MAX_SOCKETS_PER_IP = 300        # mobile carriers put many real people on one IP
MAX_BODY, MAX_UPLOAD = 1_500_000, 30_000_000


class Guard:
    def __init__(self, app):
        self.app, self.sockets = app, Counter()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            return await self._socket(scope, receive, send)
        if scope["type"] == "http" and scope["method"] in ("POST", "PUT", "PATCH"):
            return await self._body(scope, receive, send)
        await self.app(scope, receive, send)

    async def _socket(self, scope, receive, send):
        conn = HTTPConnection(scope)
        origin = conn.headers.get("origin", "")
        host = (conn.headers.get("x-forwarded-host") or conn.headers.get("host", "")).split(",")[-1].strip().lower()
        ip = client_ip_from(conn)
        if (origin and urlsplit(origin).netloc.lower() != host) or self.sockets[ip] >= MAX_SOCKETS_PER_IP:
            await receive()
            await send({"type": "websocket.close", "code": 4403})
            return
        self.sockets[ip] += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.sockets[ip] -= 1
            if self.sockets[ip] <= 0:
                del self.sockets[ip]

    async def _body(self, scope, receive, send):
        limit = MAX_UPLOAD if scope["path"].endswith("/files") else MAX_BODY
        length = HTTPConnection(scope).headers.get("content-length", "")
        if length.isdigit() and int(length) > limit:
            await JSONResponse({"detail": "File/লেখা অনেক বড়"}, status_code=413)(scope, receive, send)
            return
        seen = 0

        async def counted():
            nonlocal seen
            msg = await receive()
            seen += len(msg.get("body", b""))
            # no honest length header: cut the stream instead
            return {"type": "http.disconnect"} if seen > limit else msg

        await self.app(scope, counted, send)
