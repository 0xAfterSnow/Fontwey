# Contributing to Fontwey

## Set up

    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements-dev.txt
    playwright install chromium
    pytest

To preview a site running on your own machine, set `FONTWEY_ALLOW_LOCAL=1`.

## Where things are

| File | What it does |
|---|---|
| app.py | Web app and snapshot API |
| preview.py | Fast mode |
| live_session.py | Live mode |
| snapshot.py, live.py | Command line tools |
| netguard.py | Blocks requests to private addresses |
| extras.py | Donations and reports |
| static/index.html | The whole interface |

## Pull requests

1. Open an issue first for big changes.
2. Keep each pull request to one change.
3. Run `pytest`, and say which sites and browsers you tried.
4. Add screenshots for interface changes.
5. Changes to netguard.py or preview.py need a test or a clear explanation.

Don't commit `.env`, `donate.json`, saved snapshots or reports.
By contributing, you agree your work is released under the MIT licence.
