# Fontwey

Paste a landing page link, try Google Fonts and colours on it, share the preview.

## Web app

    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    playwright install chromium
    uvicorn app:app --reload

Open http://localhost:8000

## Command line

    python live.py https://example.com        # real page, JavaScript works
    python snapshot.py https://example.com -o page.html --font "Lora"

## How it works

The server renders the page in headless Chromium, saves it without scripts, and
shows it in a sandboxed iframe. Fonts load straight from Google Fonts.

## Settings (environment variables)

| Name | Default | Meaning |
|---|---|---|
| GOOGLE_FONTS_API_KEY | none | List every Google font (otherwise a short list; any name can still be typed) |
| FONTWEY_PER_HOUR | 10 | Snapshots per IP per hour |
| FONTWEY_CONCURRENCY | 2 | Snapshots at once |
| FONTWEY_MAX_SAVED | 200 | Old previews are deleted past this |
| FONTWEY_ALLOW_LOCAL | off | Allow localhost. Development only. Never set on a server |

## Hosting

Run it in a container with no access to internal services, behind HTTPS.
The rate limit is in memory and uses the connecting IP: behind a reverse proxy,
configure uvicorn's `--forwarded-allow-ips`, and use one worker.
The address guard has not had an independent security review.

## Limits

Snapshots have no JavaScript, so animations and interactions don't work.
Some sites block headless browsers. Share links stop working when a preview is deleted.

## License

MIT
