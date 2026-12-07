#!/usr/bin/env bash
set -e

# ── Copy / repair database on persistent disk ────────────────────────────────
# A crash mid-write can leave /data/...db present but not SQLite ("file is not a
# database"). That crash-loops every deploy and blocks Render Shell. Detect the
# header; quarantine the bad file; re-seed from the image copy so gunicorn can
# bind. Quarantined copy kept for manual restore of users/predictions later.
_DB=/data/sports_predictions_original.db
_SEED="${RENDER_DB_SEED:-sports_predictions_original.db}"
_db_header_ok() {
    python3 - "$1" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
sys.exit(0 if p.is_file() and p.read_bytes()[:16] == b"SQLite format 3\x00" else 1)
PY
}

if [ ! -f "$_DB" ]; then
    echo "[render_start] Initializing database on persistent disk..."
    cp "$_SEED" "$_DB"
elif ! _db_header_ok "$_DB"; then
    _quarantine="/data/sports_predictions_original.db.corrupt.$(date +%s)"
    echo "[render_start] ERROR: $_DB is not a SQLite database — quarantining to $_quarantine"
    mv "$_DB" "$_quarantine"
    # Drop orphan WAL/SHM that can keep a bad connection state.
    rm -f /data/sports_predictions_original.db-wal /data/sports_predictions_original.db-shm
    cp "$_SEED" "$_DB"
    echo "[render_start] Re-seeded $_DB from $_SEED (login/subscription rows may need restore from quarantine)."
else
    echo "[render_start] Database already on persistent disk."
fi

# ── Free /data BEFORE writing anything else ───────────────────────────────────
# disk I/O error in init_auth = full or sick persistent disk (Shell also dies).
# Do NOT change DATABASE paths. Only reclaim space so SQLite can write again.
df -h /data 2>/dev/null || df -h / 2>/dev/null || true
python3 - <<'PY'
"""Reclaim /data so gunicorn can open the main DB (auth CREATE TABLE)."""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

data = Path("/data")
if not data.is_dir():
    raise SystemExit(0)

def _mb(path: Path) -> float:
    try:
        return path.stat().st_size / (1024 * 1024)
    except OSError:
        return 0.0

freed = 0.0

# Dogs board used to dump 7 days of every sport into dogs.db — drop future
# pending rows; if the file is still fat, delete it (page rebuilds today-only).
dogs = data / "dogs.db"
if dogs.is_file():
    before = _mb(dogs)
    try:
        # Match Dogs Predictions "today" (America/New_York), not the container UTC date.
        try:
            from zoneinfo import ZoneInfo
            today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
        except Exception:
            today = date.today().isoformat()
        conn = sqlite3.connect(str(dogs), timeout=30)
        try:
            conn.execute("PRAGMA busy_timeout=30000")
            cur = conn.execute(
                "DELETE FROM dog_picks WHERE result = 'pending' AND game_date > ?",
                (today,),
            )
            n = int(cur.rowcount or 0)
            conn.commit()
            if n:
                print(f"[render_start] dogs.db pruned {n} future pending rows", flush=True)
            try:
                conn.execute("VACUUM")
            except sqlite3.Error as exc:
                print(f"[render_start] dogs.db vacuum skipped: {exc}", flush=True)
        finally:
            conn.close()
    except Exception as exc:
        print(f"[render_start] dogs.db prune failed ({exc}) — removing file", flush=True)
        for p in (dogs, data / "dogs.db-wal", data / "dogs.db-shm"):
            if p.is_file():
                freed += _mb(p)
                p.unlink(missing_ok=True)
    after = _mb(dogs) if dogs.is_file() else 0.0
    if dogs.is_file() and after > 25.0:
        print(f"[render_start] dogs.db still {after:.1f} MB — deleting (today-only rebuild)", flush=True)
        for p in (dogs, data / "dogs.db-wal", data / "dogs.db-shm"):
            if p.is_file():
                freed += _mb(p)
                p.unlink(missing_ok=True)
    else:
        freed += max(0.0, before - after)
        if dogs.is_file():
            print(f"[render_start] dogs.db now {after:.1f} MB", flush=True)

# Quarantined / leftover main-DB copies — keep the live DB only (+ newest corrupt).
corrupt = sorted(data.glob("sports_predictions_original.db.corrupt.*"), key=lambda p: p.stat().st_mtime)
for old in corrupt[:-1]:
    freed += _mb(old)
    old.unlink(missing_ok=True)
    print(f"[render_start] removed old quarantine {old.name}", flush=True)
for pat in (
    "sports_predictions_original.db.before_restore.*",
    "sports_predictions_original.db.seeded.*",
    "sports_predictions_original.db.repaired",
):
    for old in data.glob(pat):
        if not old.is_file():
            continue
        freed += _mb(old)
        old.unlink(missing_ok=True)
        print(f"[render_start] removed leftover {old.name}", flush=True)

# Props player-history JSON cache rebuilds itself — 2.4G here filled the 4.9G disk.
cache = data / ".cache"
hist = cache / "props_player_history"
if hist.is_dir():
    try:
        hist_mb = sum(_mb(p) for p in hist.rglob("*") if p.is_file())
    except OSError:
        hist_mb = 0.0
    if hist_mb > 200.0:
        import shutil
        shutil.rmtree(hist, ignore_errors=True)
        freed += hist_mb
        print(f"[render_start] cleared props_player_history ({hist_mb:.0f} MB)", flush=True)
for bak in cache.glob("served_bak_*") if cache.is_dir() else []:
    import shutil
    try:
        size = sum(_mb(p) for p in bak.rglob("*") if p.is_file()) if bak.is_dir() else _mb(bak)
    except OSError:
        size = 0.0
    shutil.rmtree(bak, ignore_errors=True) if bak.is_dir() else bak.unlink(missing_ok=True)
    freed += size
    print(f"[render_start] removed {bak.name} (~{size:.0f} MB)", flush=True)

# Checkpoint a fat main-DB WAL (can eat hundreds of MB and block writes).
main = data / "sports_predictions_original.db"
wal = data / "sports_predictions_original.db-wal"
if main.is_file() and wal.is_file() and _mb(wal) > 50.0:
    before = _mb(wal)
    try:
        conn = sqlite3.connect(str(main), timeout=60)
        try:
            conn.execute("PRAGMA busy_timeout=60000")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
        after = _mb(wal) if wal.is_file() else 0.0
        freed += max(0.0, before - after)
        print(f"[render_start] main DB WAL {before:.1f} → {after:.1f} MB", flush=True)
    except Exception as exc:
        print(f"[render_start] main WAL checkpoint skipped: {exc}", flush=True)

print(f"[render_start] disk reclaim done (~{freed:.1f} MB)", flush=True)
try:
    st = os.statvfs(str(data))
    free_gb = (st.f_bavail * st.f_frsize) / (1024 ** 3)
    print(f"[render_start] /data free ≈ {free_gb:.2f} GB", flush=True)
except OSError:
    pass
PY

# Served picks/results HTML must live here — the app directory is wiped on
# every deploy. Prediction slates already use /data/.cache/predictions.
mkdir -p /data/.cache
# Master boot clock for PL_BOOT_GRACE_S (gunicorn.conf.py also writes this).
date +%s > /data/.cache/gunicorn_boot_at
_saved=$(ls /data/.cache/served_*.html 2>/dev/null | wc -l | tr -d ' ')
echo "[render_start] served-page cache /data/.cache (${_saved} saved page(s))"

# Warm NCAAW / UFC React card feeds on boot. A cold /data volume + PL_WEB_WARM=0
# left those pages on "Loading games…" (202) until a multi-minute SSR finished;
# a past-only UFC feed also filtered to zero cards under span=0/2.
python3 - <<'PY'
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import gzip
import json

seed = Path("/opt/render/project/src/data/web_cards_seed")
dest = Path("/data/.cache/web_cards")
if not seed.is_dir():
    raise SystemExit(0)
dest.mkdir(parents=True, exist_ok=True)
today = datetime.now(ZoneInfo("America/New_York")).date().isoformat()

def has_upcoming(path: Path) -> bool:
    try:
        raw = json.loads(gzip.decompress(path.read_bytes()))
    except Exception:
        return False
    for card in raw.get("cards") or []:
        day = str((card or {}).get("date") or "")[:10]
        if day >= today and (card or {}).get("isFinal") is not True:
            return True
    return False

wrote = 0
for src in sorted(seed.glob("*.v2.json.gz")):
    out = dest / src.name
    if out.is_file() and has_upcoming(out):
        continue
    out.write_bytes(src.read_bytes())
    wrote += 1
    print(f"[render_start] seeded web_cards {src.name}", flush=True)
print(f"[render_start] web_cards seed done (wrote {wrote})", flush=True)
PY

# Drop wipe-poisoned NHL/NBA results HTML (0-game Last Night + stale Last 7)
# and the NHL last-good file that was re-saving that poison. Autorefresh reseeds.
# Run after the process is listening. A scan here used to finish before gunicorn
# bound $PORT, so Render had nothing to route to and returned 502.
python3 - >/tmp/render_purge.log 2>&1 <<'PY' &
from pathlib import Path
import re
root = Path("/data/.cache")
last_good = Path("/data/nhl_results_last_good.html")
pat_ln = re.compile(
    r"Last Night's \w+ Results\s*[—–-]\s*(\d{4}-\d{2}-\d{2})\s*\((\d+)\s+games?\)",
    re.I,
)
pat_l7 = re.compile(
    r"Last 7 Days \w+ Results\s*[—–-]\s*(\d{4}-\d{2}-\d{2})\s+to\s+(\d{4}-\d{2}-\d{2})",
    re.I,
)

def poisoned(text: str) -> bool:
    low = (text or "").lower()
    # Cold-disk "NHL results are refreshing…" stub (often with grafted Totals scraps).
    if "results are refreshing" in low or "open again in a minute" in low:
        return True
    if "refresh results page" in low and "last night's" not in low:
        return True
    ln, l7 = pat_ln.search(text or ""), pat_l7.search(text or "")
    if not ln or int(ln.group(2) or 0) != 0:
        return False
    if not l7:
        return True
    try:
        from datetime import datetime as dt
        return dt.strptime(l7.group(2), "%Y-%m-%d") < dt.strptime(ln.group(1), "%Y-%m-%d")
    except Exception:
        return True

removed = 0
for path in (
    list(root.glob("served_NHL*.html"))
    + list(root.glob("served_NBA*.html"))
    + [root / "nhl_results_page.html"]
):
    if not path.is_file():
        continue
    try:
        if poisoned(path.read_text(encoding="utf-8", errors="ignore")):
            path.unlink(missing_ok=True)
            removed += 1
            print(f"[render_start] removed poisoned {path.name}")
    except Exception as exc:
        print(f"[render_start] skip {path.name}: {exc}")
# KEEP nhl_results_page.html when it is usable. Deleting it every deploy forced
# cold NHL rebuilds on the only worker. If the fast-path is missing/poisoned but
# last_good is fine, seed the fast-path from last_good so visitors never wait.
nhl_fast = root / "nhl_results_page.html"
if nhl_fast.is_file():
    try:
        if poisoned(nhl_fast.read_text(encoding="utf-8", errors="ignore")):
            nhl_fast.unlink(missing_ok=True)
            removed += 1
            print("[render_start] removed poisoned nhl_results_page.html")
        else:
            print("[render_start] kept nhl_results_page.html")
    except Exception as exc:
        print(f"[render_start] skip nhl_results_page: {exc}")
if last_good.is_file():
    try:
        if poisoned(last_good.read_text(encoding="utf-8", errors="ignore")):
            last_good.unlink(missing_ok=True)
            removed += 1
            print("[render_start] removed poisoned nhl_results_last_good.html")
        else:
            print("[render_start] kept nhl_results_last_good.html as serve fallback")
            if not nhl_fast.is_file():
                import shutil
                shutil.copy2(last_good, nhl_fast)
                print("[render_start] seeded nhl_results_page.html from last_good")
    except Exception as exc:
        print(f"[render_start] skip last_good: {exc}")
print(f"[render_start] poisoned-page purge done ({removed} removed)")
PY
disown || true

# ── Memory: 2 CPU / 5 GB instance (see gunicorn.conf.py) ────────────────────
export MALLOC_ARENA_MAX=2
export MALLOC_MMAP_THRESHOLD_=131072
export MALLOC_TRIM_THRESHOLD_=131072
export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1
# Two background page rebuilds on 5 GB (each can still be hundreds of MB).
export PL_BUILD_SLOTS="${PL_BUILD_SLOTS:-1}"
# Short boot grace — long grace + blocked card SSR left React on "Loading games…".
export PL_BOOT_GRACE_S="${PL_BOOT_GRACE_S:-45}"
export PL_SCORE_SYNC_SLOTS="${PL_SCORE_SYNC_SLOTS:-1}"
export PL_TENNIS_SYNC_S="${PL_TENNIS_SYNC_S:-1800}"
# Two gunicorn workers × 4 threads (override via Render env if RSS climbs).
export GUNICORN_WORKERS="${GUNICORN_WORKERS:-${WEB_CONCURRENCY:-2}}"
export GUNICORN_THREADS="${GUNICORN_THREADS:-4}"
export GUNICORN_TIMEOUT="${GUNICORN_TIMEOUT:-180}"
# Worker recycle — see gunicorn.conf.py max_requests (override via env if needed).
# Safety-valve recycle (see gunicorn.conf.py). Do NOT set 400 in Render env.
export GUNICORN_MAX_REQUESTS="${GUNICORN_MAX_REQUESTS:-5000}"
export GUNICORN_MAX_REQUESTS_JITTER="${GUNICORN_MAX_REQUESTS_JITTER:-200}"
# Props forks can starve gunicorn workers. Keep publication opt-in via
# Render dashboard (PL_PROP_PUBLICATION=1). Job timeout must cover NBA/NHL
# slates — 90s was killing mid-build and marking sports unavailable for hours.
export PL_PROP_PUBLICATION="${PL_PROP_PUBLICATION:-0}"
export PL_PROPS_START_DELAY="${PL_PROPS_START_DELAY:-1800}"
export PL_PROPS_JOB_TIMEOUT="${PL_PROPS_JOB_TIMEOUT:-300}"

# Probe that the main DB on /data can write. A transient disk I/O blip during
# volume attach used to kill gunicorn at init_auth (502 / crash loop) even when
# df later showed free space and integrity_check=ok. Retry before bind.
python3 - <<'PY'
import sqlite3, sys, time
from pathlib import Path
db = Path("/data/sports_predictions_original.db")
if not db.is_file():
    print("[render_start] write-probe skipped (no main DB yet)", flush=True)
    raise SystemExit(0)
last = None
for attempt in range(1, 9):
    try:
        conn = sqlite3.connect(str(db), timeout=30)
        try:
            conn.execute("PRAGMA busy_timeout=30000")
            conn.execute("CREATE TABLE IF NOT EXISTS _pl_boot_probe (k INTEGER PRIMARY KEY)")
            conn.execute("INSERT OR REPLACE INTO _pl_boot_probe(k) VALUES (1)")
            conn.commit()
            conn.execute("DROP TABLE IF EXISTS _pl_boot_probe")
            conn.commit()
        finally:
            conn.close()
        print(f"[render_start] /data SQLite write-probe ok (attempt {attempt})", flush=True)
        raise SystemExit(0)
    except Exception as exc:
        last = exc
        print(f"[render_start] write-probe fail attempt {attempt}: {type(exc).__name__}: {exc}", flush=True)
        time.sleep(min(2 * attempt, 10))
print(f"[render_start] ERROR: /data SQLite still not writable: {last}", flush=True)
sys.exit(1)
PY

# ── Launch Flask app via gunicorn (optional Datadog APM via ddtrace-run) ───────
if [ -n "${DD_API_KEY:-}" ] || [ "${DD_TRACE_ENABLED:-}" = "true" ]; then
    echo "[render_start] Datadog tracing enabled (DD_SERVICE=${DD_SERVICE:-predictionlab})"
    exec ddtrace-run gunicorn -c gunicorn.conf.py NHL77FINAL:app
fi
exec gunicorn -c gunicorn.conf.py NHL77FINAL:app
