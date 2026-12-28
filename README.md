# Remote Radar

Live remote-job PWA (Vercel) powered by a reverse-engineered Working Nomads internal API.

## What it does
- **New listings**: polls the source feed, keeps seen job IDs in local device storage, and surfaces unseen jobs (baseline on first check to avoid false-alert floods).
- **Search**: keyword/category/location search with pagination, newest-first.
- **PWA**: installable, app-shell cached, offline fallback for the UI.

## How RAE helped
RAE (reverse-api-engineer) drove a headless Chrome session on `https://www.workingnomads.com/jobs`, captured its network traffic, and recovered the undocumented internal endpoint `POST /jobsapi/_search` (Elasticsearch-style query). It generated a typed Python client (`reference/api_client.py`) which this app reimplements as a Vercel serverless proxy (`/api/jobs`).

No public jobs API was used. No credentials required.

## Dev
- Static frontend: `index.html`, `sw.js`, `manifest.json`
- Serverless proxy: `api/jobs.js` (proxies to Working Nomads `/jobsapi/_search`)

Deploy: import the repo in Vercel (framework: Other, no build command, output: `.`).
