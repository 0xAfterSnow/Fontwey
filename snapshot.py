#!/usr/bin/env python3
"""Save a rendered landing page as a script-free HTML snapshot.

    pip install playwright && playwright install chromium
    python snapshot.py https://example.com -o page.html
    python snapshot.py https://example.com -o page.html --font "Playfair Display"

MIT License. Local tool: the address check below is NOT enough protection for a
hosted service (redirects and DNS rebinding can get past it).
"""
import argparse
import base64
import ipaddress
import re
import socket
from urllib.parse import quote_plus, urljoin, urlparse

from playwright.sync_api import sync_playwright


def is_public(url: str) -> bool:
    host = urlparse(url).hostname
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    return all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)


SCROLL = """async () => {
  const wait = ms => new Promise(r => setTimeout(r, ms));
  for (let y = 0, i = 0; y < document.body.scrollHeight && i < 60; y += innerHeight, i++) {
    scrollTo({top: y, behavior: 'instant'});
    await wait(200);
  }
  scrollTo({top: 0, behavior: 'instant'});
  await wait(500);
}"""

# Scripts are stripped, so a pop-up's close button can't work: remove pop-ups.
DISMISS = """() => {
  document.querySelectorAll('body *').forEach(el => {
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    const covers = r.width >= innerWidth * 0.9 && r.height >= innerHeight * 0.9;
    const overlay = s.position === 'fixed' && covers && +s.zIndex >= 10 &&
                    s.visibility !== 'hidden' && +s.opacity > 0;
    if (overlay || el.matches('dialog[open], [aria-modal="true"]')) el.remove();
  });
  for (const el of [document.documentElement, document.body]) {
    if (getComputedStyle(el).overflowY === 'hidden')
      el.style.setProperty('overflow', 'auto', 'important');
  }
}"""

# Read rules from the CSSOM so CSS-in-JS (insertRule) styles are not lost.
READ_SHEETS = """() => [...document.styleSheets].map((s, i) => {
  if (s.ownerNode) s.ownerNode.setAttribute('data-snap', i);
  // Prefer the author's text: re-serialised rules can drop var() shorthands.
  let text = null;
  if (!s.href) {
    text = s.ownerNode && s.ownerNode.textContent.trim() ? s.ownerNode.textContent : null;
    if (text === null) {
      try { text = [...s.cssRules].map(r => r.cssText).join('\\n'); } catch (e) {}
    }
  }
  return {i, href: s.href, text, media: s.media.mediaText, disabled: s.disabled};
})"""

CLEAN = """([sheets, base]) => {
  for (const s of sheets) {
    const node = document.querySelector(`[data-snap="${s.i}"]`);
    if (!node) continue;
    if (s.disabled || s.text === null) { if (s.disabled) node.remove(); continue; }
    const style = document.createElement('style');
    if (s.media) style.media = s.media;
    style.textContent = s.text.replace(/<\\/style/gi, '<\\\\/style');
    node.replaceWith(style);
  }
  document.querySelectorAll('img').forEach(img => {
    if (img.currentSrc) { img.src = img.currentSrc; img.removeAttribute('srcset'); }
    img.removeAttribute('loading');
  });
  document.querySelectorAll('picture source').forEach(e => e.remove());
  document.querySelectorAll(
    'script, noscript, base, object, embed, meta[http-equiv], link[rel=preload], link[rel=modulepreload]'
  ).forEach(e => e.remove());
  document.querySelectorAll('*').forEach(el => {
    for (const a of [...el.attributes]) {
      const bad = a.name.startsWith('on') || a.name === 'srcdoc' ||
                  /^\\s*javascript:/i.test(a.value);
      if (bad) el.removeAttribute(a.name);
    }
  });
  const tag = document.createElement('base');
  tag.href = base;
  const charset = document.createElement('meta');
  charset.setAttribute('charset', 'utf-8');
  document.head.prepend(charset, tag);
  return '<!doctype html>\\n' + document.documentElement.outerHTML;
}"""


def absolutize(css: str, sheet_url: str, fonts: dict) -> str:
    """Make url() and @import absolute; embed captured fonts to avoid CORS failures."""
    def url_ref(match):
        raw = match.group(2).strip()
        if raw.startswith(("data:", "#")):
            return match.group(0)
        full = urljoin(sheet_url, raw)
        return f'url("{fonts.get(full, full)}")'

    css = re.sub(r"url\(\s*(['\"]?)(.*?)\1\s*\)", url_ref, css)
    return re.sub(
        r"@import\s+(['\"])(.*?)\1",
        lambda m: f'@import "{urljoin(sheet_url, m.group(2))}"',
        css,
    )


def font_override(name: str) -> str:
    # Excludes common icon elements so icons don't turn into text.
    safe = re.sub(r"[^A-Za-z0-9 ]", "", name)
    return (
        f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family={quote_plus(safe)}&display=swap">'
        f'<style>body, body *:not(i):not([class*="icon"]):not(code):not(pre) '
        f'{{ font-family: "{safe}", sans-serif !important; }}</style>'
    )


def snapshot(url: str, font: str | None = None, allow_local: bool = False,
             keep_popups: bool = False) -> str:
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("URL must start with http:// or https://")
    if not allow_local and not is_public(url):
        raise ValueError("Refusing a private or unresolvable address")

    responses = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1366, "height": 800})

        def guard(route):
            target = route.request.url
            if allow_local or is_public(target):
                route.continue_()
            else:
                route.abort()

        page.route("http*://**/*", guard)
        page.on(
            "response",
            lambda r: responses.append(r)
            if r.request.resource_type in ("font", "stylesheet") else None,
        )

        page.goto(url, wait_until="load", timeout=45_000)
        try:
            page.wait_for_load_state("networkidle", timeout=10_000)
        except Exception:
            pass  # some sites never go idle
        page.evaluate(SCROLL)
        if not keep_popups:
            page.evaluate(DISMISS)

        fonts, css_files = {}, {}
        for r in responses:
            try:
                if r.request.resource_type == "font":
                    mime = r.headers.get("content-type", "font/woff2").split(";")[0]
                    data = base64.b64encode(r.body()).decode()
                    fonts[r.url] = f"data:{mime};base64,{data}"
                else:
                    css_files[r.url] = r.text()
            except Exception:
                continue  # redirects and failed requests have no body

        sheets = page.evaluate(READ_SHEETS)
        for s in sheets:
            if s["href"]:  # linked sheet: use the downloaded file
                s["text"] = css_files.get(s["href"])
            if s["text"] is not None:
                s["text"] = absolutize(s["text"], s["href"] or page.url, fonts)

        html = page.evaluate(CLEAN, [sheets, page.url])
        browser.close()

    if font:
        html = html.replace("</body>", font_override(font) + "</body>")
    return html


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("url")
    ap.add_argument("-o", "--out", default="snapshot.html")
    ap.add_argument("--font", help="preview a Google Font")
    ap.add_argument("--allow-local", action="store_true", help="allow localhost (dev only)")
    ap.add_argument("--keep-popups", action="store_true", help="don't remove pop-ups")
    args = ap.parse_args()

    result = snapshot(args.url, args.font, args.allow_local, args.keep_popups)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(result)
    print(f"Saved {args.out} ({len(result) // 1024} KB)")
