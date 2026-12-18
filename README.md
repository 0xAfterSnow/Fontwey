# Fontwey

Which font wey fit? Paste a landing page link, try Google Fonts and colours on it, and share the preview.

## Preview modes

| Mode | How it works | Trade-off |
|---|---|---|
| Fast (default) | The site runs in your browser through a preview address | Logins and forms don't work; some sites break |
| Live | The site runs in a browser on the server and is streamed to you | Can lag; uses server memory |
| Snapshot | A script-free copy of the page | No JavaScript |

## Quick start

Needs Python 3.10 or newer.

    git clone https://github.com/0xAfterSnow/Fontwey.git
    cd Fontwey
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    playwright install chromium
    uvicorn app:app --reload

Open http://localhost:8000 in Chrome or Firefox.

## Command line

    python live.py https://example.com                          # real page with a font sidebar
    python snapshot.py https://example.com -o page.html --font "Lora"

## Settings

See [.env.example](.env.example). Load it with `uvicorn app:app --env-file .env`.

| Name | Default | Meaning |
|---|---|---|
| FONTWEY_PER_HOUR | 10 | Snapshots and Fast previews per IP per hour (counted separately) |
| FONTWEY_CONCURRENCY | 2 | Snapshots at once |
| FONTWEY_MAX_SAVED | 200 | Old snapshots are deleted past this |
| FONTWEY_DATA | ./data | Snapshots and reports |
| FONTWEY_PREVIEW_HOST | localhost | Domain that Fast previews are served from |
| FONTWEY_LIVE_SESSIONS | 2 | Live users at once |
| FONTWEY_LIVE_SECONDS | 600 | Longest Live session |
| FONTWEY_LIVE_IDLE | 120 | Idle seconds before Live closes |
| FONTWEY_SANDBOX | off | Chromium sandbox for Live mode |
| FONTWEY_DONATE_CONFIG | none | JSON for the Donate button (hidden if unset) |
| FONTWEY_ALLOW_LOCAL | off | Allow localhost. Development only |

## Hosting

- Use a **separate domain** for `FONTWEY_PREVIEW_HOST`, with wildcard DNS and HTTPS.
- Run in a container with no access to internal services.
- Run one worker: sessions and rate limits are kept in memory.
- Behind a reverse proxy, pass WebSockets and the `Host` header, and configure `--forwarded-allow-ips`.
- Keep `data/` on persistent storage and read `data/reports.jsonl`.
- `FONTWEY_SANDBOX` covers Live mode only; snapshots run Chromium without its sandbox.
- The address guard has not had an independent security review.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
