"""Fontwey web app.  Run:  uvicorn app:app --reload"""
import json
import os
import re
import secrets
import threading
import time
import urllib.request
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from snapshot import snapshot
from live_session import router as live_router
from preview import PreviewMiddleware
from preview import router as preview_router
from extras import router as extras_router
import logging

log = logging.getLogger("uvicorn.error")

ROOT = Path(__file__).parent
DATA = Path(os.getenv("FONTWEY_DATA", ROOT / "data"))
DATA.mkdir(parents=True, exist_ok=True)
ALLOW_LOCAL = os.getenv("FONTWEY_ALLOW_LOCAL") == "1"  # development only
PER_HOUR = int(os.getenv("FONTWEY_PER_HOUR", "10"))
MAX_SAVED = int(os.getenv("FONTWEY_MAX_SAVED", "200"))
MAX_BYTES = 15 * 1024 * 1024
FONTS = json.loads((ROOT / "fonts.json").read_text(encoding="utf-8"))

app = FastAPI(title="Fontwey")
app.include_router(live_router)
app.include_router(preview_router)
app.add_middleware(PreviewMiddleware)
app.include_router(extras_router)  # below the preview router
slots = threading.Semaphore(int(os.getenv("FONTWEY_CONCURRENCY", "2")))
hits: dict[str, deque] = defaultdict(deque)


class SnapshotRequest(BaseModel):
    url: str = Field(min_length=4, max_length=2000)


def rate_limit(ip: str) -> None:
    now, q = time.time(), hits[ip]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= PER_HOUR:
        raise HTTPException(429, "Too many snapshots. Try again later.")
    q.append(now)


@app.post("/api/snapshots")
def create(body: SnapshotRequest, request: Request):
    url = body.url.strip()
    if "://" not in url:
        url = "https://" + url
    rate_limit(request.client.host)
    if not slots.acquire(blocking=False):
        raise HTTPException(503, "Busy. Try again in a moment.")
    try:
        html = snapshot(url, allow_local=ALLOW_LOCAL)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        log.exception("Snapshot failed for %s", url)
        raise HTTPException(502, "Could not load that page.")
    finally:
        slots.release()
    if len(html.encode()) > MAX_BYTES:
        raise HTTPException(413, "That page is too large.")
    sid = secrets.token_urlsafe(9)
    (DATA / f"{sid}.html").write_text(html, encoding="utf-8")
    for old in sorted(DATA.glob("*.html"), key=lambda f: f.stat().st_mtime)[:-MAX_SAVED]:
        old.unlink(missing_ok=True)
    return {"id": sid}


@app.get("/api/snapshots/{sid}", response_class=HTMLResponse)
def read(sid: str):
    path = DATA / f"{sid}.html"
    if not re.fullmatch(r"[A-Za-z0-9_-]{12}", sid) or not path.exists():
        raise HTTPException(404, "Preview not found.")
    # Never let a stranger's page run code on our origin, even if opened directly.
    return HTMLResponse(path.read_text(encoding="utf-8"), headers={
        "Content-Security-Policy":
            "sandbox allow-same-origin; script-src 'none'; object-src 'none'; frame-src 'none'",
        "X-Content-Type-Options": "nosniff",
    })


@app.get("/api/fonts")
def fonts():
    return FONTS


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")
