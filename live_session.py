"""Live mode: run the real page in a server-side browser and stream it to the web app.

The browser can only reach public addresses (see netguard.py).
"""
import asyncio
import base64
import json
import os
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from playwright.async_api import async_playwright

from netguard import guarded_proxy, resolve

router = APIRouter()
ALLOW_LOCAL = os.getenv("FONTWEY_ALLOW_LOCAL") == "1"  # development only
MAX_SESSIONS = int(os.getenv("FONTWEY_LIVE_SESSIONS", "2"))
MAX_SECONDS = int(os.getenv("FONTWEY_LIVE_SECONDS", "600"))
IDLE_SECONDS = int(os.getenv("FONTWEY_LIVE_IDLE", "120"))
SANDBOX = os.getenv("FONTWEY_SANDBOX") == "1"
KEYS = {"Enter", "Backspace", "Delete", "Tab", "Escape", "ArrowLeft", "ArrowRight",
        "ArrowUp", "ArrowDown", "Home", "End", "PageUp", "PageDown"}
active: set = set()

PAGE_SCRIPT = r"""
(() => {
  if (window.top !== window) return;
  let picks = {}, style, ready = false;
  const roles = {h: 'heading', b: 'body', l: 'label'};
  const url = f => 'https://fonts.googleapis.com/css2?family=' + encodeURIComponent(f).replace(/%20/g, '+');
  // Sort elements by their original font, before any override applies.
  const tag = () => document.querySelectorAll('body, body *:not([data-fw])').forEach(el => {
    if (el.matches('script, style, i, [class*="icon"]')) return;
    const mono = /mono|courier/i.test(getComputedStyle(el).fontFamily);
    el.dataset.fw = mono ? 'label' : el.closest('h1,h2,h3,h4,h5,h6') ? 'heading' : 'body';
  });
  const render = () => {
    if (!ready) return;
    const rules = [];
    for (const [k, role] of Object.entries(roles)) {
      const f = picks[k];
      if (!f) continue;
      if (!document.querySelector(`link[data-fw-font="${f}"]`)) {
        for (const extra of ['', ':wght@700']) {
          const link = document.createElement('link');
          link.rel = 'stylesheet'; link.href = url(f) + extra + '&display=swap';
          if (!extra) link.dataset.fwFont = f;
          document.head.append(link);
        }
      }
      rules.push(`[data-fw="${role}"] { font-family: "${f}", sans-serif !important; }`);
    }
    if (picks.bg) rules.push(`html, body { background: ${picks.bg} !important; }`);
    if (picks.fg) rules.push(`body, body * { color: ${picks.fg} !important; }`);
    style.textContent = rules.join('\n');
  };
  window.__fontwey = next => { picks = next; render(); };
  const start = () => {
    style = document.createElement('style');
    document.head.append(style);
    tag();
    new MutationObserver(tag).observe(document.body, {childList: true, subtree: true});
    ready = true;
    render();
  };
  if (document.readyState === 'complete') start();
  else addEventListener('load', () => setTimeout(start, 300));
})();
"""


def clean_picks(raw) -> dict:
    """Only font names and hex colours ever reach the page."""
    picks = {}
    for k, v in (raw if isinstance(raw, dict) else {}).items():
        if k in ("h", "b", "l") and isinstance(v, str):
            picks[k] = re.sub(r"[^A-Za-z0-9 ]", "", v)[:60]
        elif k in ("bg", "fg") and isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            picks[k] = v
    return picks


def size(msg) -> dict:
    return {"width": max(320, min(1600, int(msg["w"]))),
            "height": max(320, min(1200, int(msg["h"])))}


def same_origin(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    return bool(origin) and urlsplit(origin).netloc == ws.headers.get("host")


@router.websocket("/api/live")
async def live(ws: WebSocket):
    if not same_origin(ws):
        await ws.close(1008)
        return
    await ws.accept()
    if len(active) >= MAX_SESSIONS:
        await ws.send_json({"type": "error", "text": "All live slots are busy. Try Snapshot."})
        await ws.close()
        return
    active.add(ws)
    try:
        await asyncio.wait_for(session(ws), MAX_SECONDS)
    except asyncio.TimeoutError:
        await notify(ws, "Live session ended. Load again to continue.")
    except ValueError as e:
        await notify(ws, str(e))
    except WebSocketDisconnect:
        pass
    except Exception:
        await notify(ws, "Could not run that page.")
    finally:
        active.discard(ws)
        try:
            await ws.close()
        except Exception:
            pass


async def notify(ws, text):
    try:
        await ws.send_json({"type": "error", "text": text})
    except Exception:
        pass


async def session(ws: WebSocket):
    first = json.loads(await asyncio.wait_for(ws.receive_text(), 10))
    url = str(first.get("url", "")).strip()[:2000]
    if "://" not in url:
        url = "https://" + url
    target = urlsplit(url)
    try:
        if target.scheme not in ("http", "https"):
            raise ValueError
        await asyncio.to_thread(
            resolve, target.hostname,
            target.port or (443 if target.scheme == "https" else 80), ALLOW_LOCAL)
    except (OSError, TypeError, ValueError):
        raise ValueError("Refusing a private or unresolvable address")

    with guarded_proxy(ALLOW_LOCAL) as proxy:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                proxy={"server": proxy, "bypass": "<-loopback>"},
                chromium_sandbox=SANDBOX,
                args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
            )
            try:
                await run(ws, browser, url, first)
            finally:
                await browser.close()


async def run(ws, browser, url, first):
    picks = clean_picks(first.get("picks"))
    context = await browser.new_context(viewport=size(first), bypass_csp=True,
                                        accept_downloads=False)
    await context.add_init_script(PAGE_SCRIPT)
    page = await context.new_page()
    context.on("page", lambda extra: asyncio.ensure_future(extra.close()))  # no new tabs

    async def restyle():
        try:
            await page.evaluate("p => window.__fontwey && window.__fontwey(p)", picks)
        except Exception:
            pass  # the page is navigating; 'load' will call this again

    frames: asyncio.Queue = asyncio.Queue()
    cdp = await context.new_cdp_session(page)
    cdp.on("Page.screencastFrame", frames.put_nowait)

    async def send_frames():
        while True:
            frame = await frames.get()
            await ws.send_bytes(base64.b64decode(frame["data"]))
            # Acknowledging after sending slows the browser down for slow connections.
            await cdp.send("Page.screencastFrameAck", {"sessionId": frame["sessionId"]})

    page.on("load", lambda _: asyncio.ensure_future(restyle()))
    sender = asyncio.ensure_future(send_frames())
    try:
        await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 50})
        await page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        await restyle()
        await ws.send_json({"type": "ready", "url": page.url})

        while True:
            try:
                text = await asyncio.wait_for(ws.receive_text(), IDLE_SECONDS)
            except asyncio.TimeoutError:
                await notify(ws, "Live session closed after being idle.")
                return
            if len(text) > 4000:
                continue
            m = json.loads(text)
            kind = m.get("type")
            try:
                if kind == "style":
                    picks.clear()
                    picks.update(clean_picks(m.get("picks")))
                    await restyle()
                elif kind == "resize":
                    await page.set_viewport_size(size(m))
                elif kind in ("move", "down", "up"):
                    await page.mouse.move(float(m["x"]), float(m["y"]))
                    if kind != "move":
                        await getattr(page.mouse, kind)()
                elif kind == "wheel":
                    await page.mouse.move(float(m["x"]), float(m["y"]))
                    await page.mouse.wheel(float(m["dx"]), float(m["dy"]))
                elif kind == "key":
                    key = str(m["key"])
                    if len(key) == 1:
                        await page.keyboard.type(key)
                    elif key in KEYS:
                        await page.keyboard.press(key)
            except (KeyError, TypeError, ValueError):
                continue
    finally:
        sender.cancel()