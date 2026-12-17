"""Fast mode: serve a site through Fontwey so it runs in the visitor's own browser.

Each preview gets its own origin (<id>.localhost:8000 in development), so paths
stay as the site expects and its scripts can't touch the Fontwey app.
On a server, FONTWEY_PREVIEW_HOST must be a SEPARATE domain with wildcard DNS/TLS.
"""
import json
import os
import re
import secrets
import time
from collections import OrderedDict, defaultdict, deque
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from live_session import PAGE_SCRIPT
from netguard import guarded_proxy

ALLOW_LOCAL = os.getenv("FONTWEY_ALLOW_LOCAL") == "1"  # development only
PREVIEW_HOST = os.getenv("FONTWEY_PREVIEW_HOST", "localhost").lower()
PER_HOUR = int(os.getenv("FONTWEY_PER_HOUR", "10"))
MAX_BYTES = 15 * 1024 * 1024
TTL = 3600
FORWARD = ("accept", "accept-language", "user-agent", "range",
           "rsc", "next-router-state-tree", "next-router-prefetch", "next-url")
KEEP = ("content-type", "cache-control", "content-range", "accept-ranges")

router = APIRouter()
sessions: OrderedDict = OrderedDict()  # id -> (site origin, app origin, expires)
hits: dict = defaultdict(deque)
_client = _guard = None


def client() -> httpx.AsyncClient:
    """All requests go through the address guard (public addresses only)."""
    global _client, _guard
    if _client is None:
        _guard = guarded_proxy(ALLOW_LOCAL)
        _client = httpx.AsyncClient(proxy=_guard.__enter__(), trust_env=False, timeout=20)
    return _client


class PreviewRequest(BaseModel):
    url: str = Field(min_length=4, max_length=2000)


@router.post("/api/preview")
async def create(body: PreviewRequest, request: Request):
    now, q = time.time(), hits[request.client.host]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= PER_HOUR:
        raise HTTPException(429, "Too many previews. Try again later.")
    q.append(now)

    url = body.url.strip()
    if "://" not in url:
        url = "https://" + url
    if urlsplit(url).scheme not in ("http", "https"):
        raise HTTPException(400, "Only http and https links work.")
    try:  # follow redirects once, so we know the site's real origin
        async with client().stream("GET", url, follow_redirects=True) as r:
            final, code = r.url, r.status_code
    except (httpx.HTTPError, httpx.InvalidURL):
        raise HTTPException(502, "Could not reach that site.")
    if code >= 400:
        raise HTTPException(502, f"The site answered with error {code}. Try Snapshot.")

    sid = secrets.token_hex(8)
    app_origin = f"{request.url.scheme}://{request.headers['host']}"
    sessions[sid] = (f"{final.scheme}://{final.netloc.decode()}", app_origin, now + TTL)
    while len(sessions) > 200:
        sessions.popitem(last=False)
    port = f":{request.url.port}" if request.url.port else ""
    return {"src": f"{request.url.scheme}://{sid}.{PREVIEW_HOST}{port}{final.raw_path.decode()}",
            "site": str(final)}


def injected(app_origin: str) -> str:
    script = PAGE_SCRIPT.replace("if (window.top !== window) return;",
                                 "if (window.parent !== window.top) return;")
    bridge = """
(() => {
  if (window.parent !== window.top || window === window.top) return;
  const app = %s;
  addEventListener('message', e => {
    if (e.origin === app && e.source === parent && window.__fontwey) window.__fontwey(e.data.picks);
  });
  addEventListener('DOMContentLoaded', () => parent.postMessage({fontwey: 'ready'}, app));
})();
""" % json.dumps(app_origin)
    return f"<script>{script}{bridge}</script>"


def rewrite_html(html: str, site: str, app_origin: str) -> str:
    html = re.sub(r"<meta[^>]+http-equiv\s*=\s*[\"']?content-security-policy[^>]*>", "",
                  html, flags=re.I)
    html = html.replace(site + "/", "/")  # keep the site's own links inside the preview
    tag = injected(app_origin)
    head = re.search(r"<head(\s[^>]*)?>", html, flags=re.I)
    return html[:head.end()] + tag + html[head.end():] if head else tag + html


async def serve(request: Request, sid: str) -> Response:
    entry = sessions.get(sid)
    if not entry or entry[2] < time.time():
        return Response("Preview expired. Load the page again.", 404)
    site, app_origin, _ = entry
    # Read-only: never relay form posts, cookies or logins. No service workers.
    if request.method not in ("GET", "HEAD") or "service-worker" in request.headers:
        return Response("Not supported in preview.", 405)

    # Previews only work inside Fontwey, so a preview address can't pose as a real site.
    if request.headers.get("sec-fetch-dest") == "document":
        return Response("This is a Fontwey preview. Open it from Fontwey: " + app_origin, 403,
                        media_type="text/plain")
    target = site + request.scope["raw_path"].decode("latin-1")
    if request.url.query:
        target += "?" + request.url.query
    headers = {k: v for k, v in request.headers.items() if k in FORWARD}
    body = bytearray()
    try:
        async with client().stream(request.method, target, headers=headers) as r:
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    return Response("File too large.", 502)
    except (httpx.HTTPError, httpx.InvalidURL):
        return Response("Could not fetch that file.", 502)

    out = {k: r.headers[k] for k in KEEP if k in r.headers}
    if "location" in r.headers:
        location = r.headers["location"]
        out["location"] = location[len(site):] or "/" if location.startswith(site + "/") else location
    content = bytes(body)
    if "text/html" in r.headers.get("content-type", "") and request.method == "GET":
        text = content.decode(r.encoding or "utf-8", errors="replace")
        content = rewrite_html(text, site, app_origin).encode()
        out["content-type"] = "text/html; charset=utf-8"
        out["cache-control"] = "no-store"
    out["x-robots-tag"] = "noindex"
    out["content-security-policy"] = f"frame-ancestors {app_origin}"
    return Response(content, r.status_code, out)


class PreviewMiddleware:
    """Requests for <id>.PREVIEW_HOST never reach the app's own routes."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            host = dict(scope["headers"]).get(b"host", b"").decode("latin-1").split(":")[0].lower()
            if host.endswith("." + PREVIEW_HOST):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                response = await serve(Request(scope, receive), host[: -len(PREVIEW_HOST) - 1])
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)