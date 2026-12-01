# Kalshi parked (2026-11-29)

Kalshi card chips + live API enrich are **off** until the home server is up.
They were pegging the only Render worker (CPU ~100%) and making cards/home hang.

## What’s still in the repo

- Package: `kalshi_nba/` (board, client, views, CSS helpers)
- Call sites in `web_api.py` / `NHL77FINAL.py` still exist but no-op when parked
- Switch: `kalshi_nba/flags.py` → `KALSHI_LIVE`

## Turn back on (after home server)

1. Set env on the host / Render: `PL_KALSHI=1`
2. Restart the app (`bash render_start.sh` / Docker recreate)
3. Optional later: keep chips **premium-only** (already sketched in `web_api._kalshi_payload_for_viewer`)

Do **not** set `PL_KALSHI=1` on the current 2‑CPU Render box until memory/CPU headroom is confirmed.
