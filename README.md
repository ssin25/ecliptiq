# ECLIPTIQ

A personal Vedic astrology app: a FastAPI and SQLite server, a web interface, and an Android app built with Capacitor.

- `pandit_app/backend` server and tests
- `pandit_app/mobile` web interface (`www`) and Android project
- `scripts` calculation engine
- `deploy` server setup

## Run it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r pandit_app/backend/requirements.txt
cd pandit_app/backend && uvicorn app:app --port 8899
```

Set `GEMINI_API_KEY` for the written readings and chat. Android: `cd pandit_app/mobile && npm ci && npm run phone` (see `pandit_app/README.md`).

## Deploy

GitHub runs the tests and builds `amd64` and `arm64` images for each push to `main`. A server prepared with `deploy/server-setup.sh` checks every two minutes, deploys the new image, and returns to the previous one if it is not healthy. `deploy/configure.sh SERVER_IP` sends it the keys. User data lives in the `ecliptiq_data` Docker volume.

This repository is generated from the author's working copy, so changes made here are overwritten by the next publish. Do not attach a self-hosted runner to it.

## Licence

Copyright (C) 2026 ssin25. Licensed under the [GNU Affero General Public License v3.0 or later](LICENSE), without any warranty. If you run a changed version as a service, you must offer its users your source.

Planet positions come from [Swiss Ephemeris](https://www.astro.com/swisseph/) through [pyswisseph](https://github.com/astrorigin/pyswisseph), both used under the AGPL. Bundled browser libraries keep their own licences (`pandit_app/mobile/www/vendor/LICENSES.txt`).

Readings are traditional interpretations, not predictions or medical, legal or financial advice.
