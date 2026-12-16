#!/usr/bin/env python3
"""Open a real page with a font sidebar. The site's JavaScript keeps working.

    python live.py https://example.com

MIT License.
"""
import sys

from playwright.sync_api import sync_playwright

SIDEBAR = r"""
(() => {
  if (window.top !== window) return;
  const FONTS = ['Inter', 'DM Sans', 'Poppins', 'Manrope', 'Space Grotesk', 'Playfair Display',
                 'Lora', 'Merriweather', 'Space Mono', 'JetBrains Mono'];
  const start = () => {
    const picks = {heading: '', body: '', label: ''};
    const make = (tag, props = {}) => Object.assign(document.createElement(tag), props);
    const style = make('style');
    document.head.append(style);

    // Sort elements by their ORIGINAL font, once, before any override applies.
    const tag = () => document.querySelectorAll('body, body *:not([data-fp])').forEach(el => {
      if (el.closest('#fontplay') || el.matches('script, style, i, [class*="icon"]')) return;
      const mono = /mono|courier/i.test(getComputedStyle(el).fontFamily);
      el.dataset.fp = mono ? 'label' : el.closest('h1,h2,h3,h4,h5,h6') ? 'heading' : 'body';
    });

    const apply = () => {
      style.textContent = Object.entries(picks).filter(([, f]) => f).map(([role, f]) =>
        `[data-fp="${role}"] { font-family: "${f}", sans-serif !important; }`).join('\n');
    };

    const host = make('div', {id: 'fontplay'});
    host.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647';
    const root = host.attachShadow({mode: 'open'});
    const panel = make('div');
    panel.style.cssText = 'background:#fff;color:#111;padding:12px;border-radius:10px;' +
      'box-shadow:0 8px 30px #0006;font:13px system-ui;display:grid;gap:8px;width:200px';
    for (const role of Object.keys(picks)) {
      const label = make('label', {textContent: role});
      const select = make('select', {name: role});
      select.style.cssText = 'display:block;width:100%';
      select.append(make('option', {value: '', textContent: 'Original'}),
                    ...FONTS.map(f => make('option', {value: f, textContent: f})));
      select.onchange = () => {
        const f = picks[role] = select.value;
        if (f) document.head.append(make('link', {rel: 'stylesheet',
          href: 'https://fonts.googleapis.com/css2?family=' + f.replace(/ /g, '+') + '&display=swap'}));
        apply();
      };
      label.append(select);
      panel.append(label);
    }
    root.append(panel);
    document.body.append(host);

    tag();
    new MutationObserver(tag).observe(document.body, {childList: true, subtree: true});
  };
  if (document.readyState === 'complete') start();
  else addEventListener('load', () => setTimeout(start, 500));
})();
"""

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python live.py https://your-site.com")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        # bypass_csp lets Google Fonts load on sites that would block it.
        page = browser.new_page(bypass_csp=True, no_viewport=True)
        page.add_init_script(SIDEBAR)
        page.goto(sys.argv[1], wait_until="domcontentloaded")
        page.wait_for_event("close", timeout=0)
        browser.close()
