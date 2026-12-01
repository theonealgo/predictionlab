"""Bounded, date-aware prop publication queue; public metadata reads never start work."""
from datetime import datetime, timedelta, timezone
import itertools
import json
import logging
import os
from pathlib import Path
from queue import PriorityQueue, Empty
import threading
import sqlite3
import time
import subprocess
import sys
from zoneinfo import ZoneInfo

from odds_engine.model.prop_math import VERSION
from sports_props_hub import LEAGUES, preview
from prop_models import VERSION as MODEL_VERSION
from prop_player_pool import VERSION as PLAYER_POOL_VERSION

ET = ZoneInfo("America/New_York")
TTL = max(600, int(os.getenv("PL_PROPS_TTL", "3600")))
_ON_RENDER = bool(Path("/data").is_dir() or os.getenv("RENDER") or os.getenv("RENDER_SERVICE_ID"))
# Short cooldown so a failed NBA publish can retry soon (was 6h and left sports dead).
_DEFAULT_FAIL_COOLDOWN = "120" if _ON_RENDER else str(6 * 3600)
FAIL_COOLDOWN = max(60, int(os.getenv("PL_PROPS_FAIL_COOLDOWN", _DEFAULT_FAIL_COOLDOWN) or _DEFAULT_FAIL_COOLDOWN))
# On Render (/data), only warm today+tomorrow on the first daily pass so boot
# does not enqueue ~40 isolated props jobs at once.
_DEFAULT_BOOT_DAYS = "2" if _ON_RENDER else "8"
BOOT_DAYS = max(1, min(8, int(os.getenv("PL_PROPS_BOOT_DAYS", _DEFAULT_BOOT_DAYS) or _DEFAULT_BOOT_DAYS)))
UNSUPPORTED = {
    "TENNIS": "Verified player-stat prop markets and settlement coverage are not connected for tennis.",
    "GOLF": "Verified round-specific player prop markets and settlement coverage are not connected for golf.",
    "UFC": "Verified fighter prop markets and settlement coverage are not connected for UFC.",
}
_CACHE, _STATE, _ACTIVE = {}, {}, {}
_QUEUE, _COUNTER, _LOCK = PriorityQueue(), itertools.count(), threading.RLock()
_THREAD = None
_DAILY = set()
_DISK = {}
_PROCESS_LOCK = threading.Lock()
_SETTLEMENT = set()
# Render: wait so homepage/results own the only worker (props forks caused
# WORKER TIMEOUT). Override with PL_PROPS_START_DELAY if needed.
_DEFAULT_START_DELAY = "1800" if _ON_RENDER else "120"
START_DELAY = max(0, int(os.getenv("PL_PROPS_START_DELAY", _DEFAULT_START_DELAY) or _DEFAULT_START_DELAY))
_NOT_BEFORE = time.monotonic() + START_DELAY
logger = logging.getLogger(__name__)


def _transient_props_error(exc):
    text = str(exc).lower()
    return any(token in text for token in (
        "lock busy", "time budget", "memory budget",
        "exit -9", "exit 137", "exit 143", "exit 75",
        "did not produce a verified snapshot",
    ))


def start_daily(site):
    if os.getenv("PL_PROP_PUBLICATION", "1") != "1":
        return
    identity = str(Path(site.DATABASE).resolve())
    with _LOCK:
        if identity in _DAILY:
            return
        _DAILY.add(identity)
    def daily():
        last_day = None
        last_refresh = 0
        time.sleep(START_DELAY)
        while True:
            now = datetime.now(ET)
            day = now.date().isoformat()
            try:
                if day != last_day or time.monotonic()-last_refresh >= TTL:
                    # Boot: few days only on Render. Later passes can widen via env.
                    horizon = BOOT_DAYS if last_day is None else 8
                    for offset in range(0, horizon):
                        target = (now.date() + timedelta(days=offset)).isoformat()
                        ensure(site, target)
                    last_day = day
                    last_refresh = time.monotonic()
            except Exception:
                logger.exception("Daily prop publication could not be queued")
            time.sleep(60)
    threading.Thread(target=daily, daemon=True, name="props-daily-publication").start()


def _key(site, league, day):
    return (str(Path(site.DATABASE).resolve()), league, day)


def start_settlement(site):
    if os.getenv("PL_PROP_SETTLEMENT", "1") != "1" or os.getenv("PL_PROP_WORKER") == "1":
        return
    database = str(Path(site.DATABASE).resolve())
    with _LOCK:
        if database in _SETTLEMENT:
            return
        _SETTLEMENT.add(database)
    def deferred():
        time.sleep(max(0, _NOT_BEFORE-time.monotonic()))
        from prop_settlement import start_worker
        start_worker(database)
    threading.Thread(target=deferred, daemon=True, name="props-settlement-start").start()


def _path(site, league, day):
    directory = Path(getattr(site, "_PROPS_DISK_DIR", Path(site.DATABASE).resolve().parent / ".cache/props"))
    return directory / day / f"{league}.json"


def compact(entry):
    """Keep forecast inputs/artifacts in their ledgers, not every web request."""
    payload = entry.get("payload") or {}
    return {**entry, "payload": {
        **{key: value for key, value in payload.items()
           if key not in ("players", "props", "model_validation", "excluded_players")},
        "players": [{key: value for key, value in player.items()
                     if key not in ("stat_history", "stat_observations", "market_rankings")}
                    for player in payload.get("players") or []],
        "props": [{key: value for key, value in row.items() if key != "input_values"}
                  for row in payload.get("props") or []],
    }}


def _read_snapshot(path):
    try:
        stamp = (path.stat().st_mtime_ns, path.stat().st_size)
        with _LOCK:
            cached = _DISK.get(str(path))
            if cached and cached[0] == stamp:
                return cached[1]
            raw = json.loads(path.read_text())
            if not isinstance(raw, dict) or not isinstance(raw.get("payload"), dict):
                raise ValueError("Invalid props snapshot")
            entry = compact(raw)
            _DISK[str(path)] = (stamp, entry)
            while len(_DISK) > 39:
                _DISK.pop(next(iter(_DISK)), None)
            return entry
    except (OSError, ValueError, TypeError):
        return (_DISK.get(str(path)) or (None, None))[1]


def run_isolated(site, league, day):
    """Only called by the queue thread; the child never imports the website."""
    directory = _path(site, league, day).parent.parent
    # NBA/NHL need a full slate window; keep a hard cap but do not starve the job.
    _default_job_timeout = "300" if _ON_RENDER else "600"
    timeout = max(30, int(os.getenv("PL_PROPS_JOB_TIMEOUT", _default_job_timeout) or _default_job_timeout))
    # 2 GB instance: leave room for gunicorn; still allow a large NBA child.
    memory_mb = max(128, int(os.getenv("PL_PROPS_JOB_MEMORY_MB", "1400" if _ON_RENDER else "512")))
    history_workers = os.getenv("PL_PROPS_HISTORY_WORKERS", "2" if _ON_RENDER else "8")
    with _PROCESS_LOCK:
        directory.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "PL_PROP_WORKER": "1", "OMP_NUM_THREADS": "1",
               "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
               "PL_PROP_MODEL_THREADS": "1", "PL_PROPS_HISTORY_WORKERS": str(history_workers)}
        command = [sys.executable, str(Path(__file__).with_name("props_worker.py")),
                   "--database", str(Path(site.DATABASE).resolve()), "--cache-dir", str(directory),
                   "--league", league, "--date", day, "--timeout", str(timeout)]
        with (directory / "worker.log").open("ab") as log:
            process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=log)
            started = time.monotonic()
            try:
                while process.poll() is None:
                    if time.monotonic()-started > timeout:
                        raise RuntimeError("Props generation exceeded its time budget")
                    status = Path(f"/proc/{process.pid}/status")
                    try:
                        rss = next((line.split()[1] for line in status.read_text().splitlines()
                                    if line.startswith("VmRSS:")), "0") if status.is_file() else "0"
                    except OSError:
                        rss = "0"
                    if int(rss) > memory_mb*1024:
                        raise RuntimeError("Props generation exceeded its memory budget")
                    time.sleep(.25)
                # Exit 75 = another props worker holds publication.lock — not a data failure.
                if process.returncode == 75:
                    raise RuntimeError("Props publication lock busy")
                if process.returncode:
                    raise RuntimeError(f"Props generation did not publish (exit {process.returncode})")
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
        entry = _read_snapshot(_path(site, league, day))
        if not entry:
            raise RuntimeError("Props generation did not produce a verified snapshot")
        return entry


def entries(site, day):
    """Read available caches only. No workers, network requests or writes."""
    output = {}
    for league in LEAGUES:
        key = _key(site, league, day)
        entry = _read_snapshot(_path(site, league, day))
        if entry is None:
            with _LOCK:
                entry = _CACHE.get(key)
        if entry is None:
            entry = _read_snapshot(_path(site, league, day).parent.parent / f"{league}.json")
        if entry is None:
            engine = getattr(site, "_PROPS_ENGINE_MODULE", None)
            candidate = (getattr(engine, "_CACHE", {}) or {}).get(league)
            if not candidate:
                # Boot can call entries() while NHL77FINAL is still importing —
                # never AttributeError the daily publisher into a dead loop.
                loader = getattr(site, "_props_disk_load", None)
                try:
                    candidate = loader(league) if callable(loader) else None
                except Exception:
                    candidate = None
            if ((candidate or {}).get("payload") or {}).get("schema_version") == VERSION:
                if preview(league, candidate, limit=0, day=day)["total"] is not None:
                    entry = compact(candidate)
        if entry is None and league in UNSUPPORTED:
            entry = {"ts": time.time(), "payload": {"requested_date": day,
                     "availability": "unsupported", "availability_reason": UNSUPPORTED[league]}}
        if entry is None and _STATE.get(key, {}).get("status") in ("queued", "building"):
            entry = {"ts": time.time(), "payload": {"requested_date": day, "availability": "building",
                     "availability_reason": "Updating props for this date."}}
        if entry and _STATE.get(key, {}).get("status") == "unavailable":
            entry = {**entry, "payload": {**entry["payload"], "refresh_notice":
                     "The latest refresh is unavailable. Showing the last verified props for this date."}}
        output[league] = entry
    return output


def building(site, league, day):
    with _LOCK:
        return _STATE.get(_key(site, league, day), {}).get("status") in ("queued", "building")


def _publish_leagues():
    raw = os.getenv("PL_PROPS_LEAGUES", "").strip()
    if not raw:
        return None
    return {part.strip().upper() for part in raw.split(",") if part.strip()}


def _enqueue(site, league, day, priority=10):
    allowed = _publish_leagues()
    if league in UNSUPPORTED or (allowed is not None and league not in allowed):
        return
    key = _key(site, league, day)
    with _LOCK:
        state = _STATE.get(key) or {}
        if state.get("status") in ("queued", "building"):
            return
        if state.get("status") in ("unavailable", "failed") and time.time()-state.get("ts", 0) < FAIL_COOLDOWN:
            return
        _STATE[key] = {"status": "queued", "ts": time.time()}
        if priority == 10 and league in ("NCAAB", "NCAAW"):
            priority = 20
        _QUEUE.put((priority, next(_COUNTER), site, league, day))


def ensure_selected(site, league, day):
    """Load the one sport a visitor asked for. Other sports stay untouched."""
    if league not in LEAGUES or league in UNSUPPORTED:
        return
    today = datetime.now(ET).date()
    try:
        requested = datetime.strptime(day, "%Y-%m-%d").date()
    except ValueError:
        return
    if requested < today or requested > today + timedelta(days=7):
        return
    current = entries(site, day).get(league)
    shown = preview(league, current, limit=0, day=day) if current else None
    if shown and shown.get("status") == "ready" and shown.get("total"):
        return
    key = _key(site, league, day)
    with _LOCK:
        state = _STATE.get(key) or {}
        status = state.get("status")
        age = time.time() - float(state.get("ts") or 0)
        # Stuck / poisoned builds must not block visitor retries.
        if status == "building" and age > 400:
            _STATE.pop(key, None)
            _CACHE.pop(key, None)
        elif status in ("failed", "unavailable") and age > 30:
            _STATE.pop(key, None)
            if ( (_CACHE.get(key) or {}).get("payload") or {}).get("availability") == "unavailable":
                _CACHE.pop(key, None)
        elif status in ("queued", "building"):
            return
        _STATE[key] = {"status": "queued", "ts": time.time()}
    threading.Thread(
        target=_publish_selected, args=(site, league, day), daemon=True, name=f"props-{league}",
    ).start()


def _soft_skip_transient(key, previous, league, day, reason):
    """Operational failures are transient — never poison the sport as unavailable."""
    logger.warning("Prop publication soft-skip for %s %s (%s) — will retry", league, day, reason)
    with _LOCK:
        if previous and (previous.get("payload") or {}).get("availability") not in (None, "unavailable"):
            _CACHE[key] = previous
        else:
            _CACHE.pop(key, None)
        _STATE.pop(key, None)


def _publish_selected(site, league, day):
    key = _key(site, league, day)
    previous = entries(site, day).get(league)
    if previous and (previous.get("payload") or {}).get("availability") == "unavailable":
        previous = None
    with _LOCK:
        _STATE[key] = {"status": "building", "ts": time.time()}
    failed = False
    try:
        entry = run_isolated(site, league, day)
    except Exception as exc:
        if _transient_props_error(exc):
            _soft_skip_transient(key, previous, league, day, str(exc))
            return
        failed = True
        logger.exception("Prop publication unavailable for %s %s", league, day)
        if previous and preview(league, previous, limit=0, day=day)["total"] is not None:
            entry = {**previous, "payload": {**previous["payload"],
                     "refresh_notice": "The latest refresh is unavailable. Showing the last verified props for this date."}}
        else:
            # Do not poison the hub with a hard unavailable — leave room to retry.
            _soft_skip_transient(key, previous, league, day, str(exc))
            return
    with _LOCK:
        _CACHE[key] = entry
        _STATE[key] = {
            "status": "failed" if failed else (
                "unavailable" if entry["payload"].get("refresh_notice") else entry["payload"].get("availability")),
            "ts": time.time(),
        }


def ensure(site, day, selected=None):
    """Queue a day's leagues once; a single worker bounds expensive refreshes."""
    global _THREAD
    if os.getenv("PL_PROP_PUBLICATION", "1") != "1":
        return
    if day < datetime.now(ET).date().isoformat():
        return
    if day > (datetime.now(ET).date()+timedelta(days=7)).isoformat():
        return
    with _LOCK:
        _ACTIVE[(str(Path(site.DATABASE).resolve()), day)] = (site, time.time())
    cached = entries(site, day)
    order = ([selected] if selected else []) + [league for league in LEAGUES if league != selected]
    for league in order:
        entry = cached.get(league)
        stamp = float((entry or {}).get("ts") or 0)
        if not entry or time.time()-stamp >= TTL or ((entry.get("payload") or {}).get("model_registry_version") != MODEL_VERSION) \
                or ((entry.get("payload") or {}).get("player_pool_version") != PLAYER_POOL_VERSION):
            _enqueue(site, league, day, 0 if league == selected else 10)
    with _LOCK:
        if _THREAD is None or not _THREAD.is_alive():
            _THREAD = threading.Thread(target=_loop, daemon=True, name="props-publication")
            _THREAD.start()
    from prop_forecast_store import ledger_path
    if ledger_path(site.DATABASE).exists():
        start_settlement(site)


def build_one(site, league, day):
    """Publish a verified current/future slate, or an explicit availability state."""
    engine, _config = site._load_props_modules()
    schedule = engine.fetch_schedule_and_teams(league, datetime.strptime(day, "%Y-%m-%d").date())
    from prop_forecast_store import _aware
    upcoming = [game for game in schedule if _aware(game.get("start_time")) and
                _aware(game["start_time"]) > datetime.now(timezone.utc)]
    if upcoming:
        payload = engine._build_league_payload(league, schedule_override=upcoming, allow_live_lines=True)
        # Prop rows often carry event_id but a blank event_start (next_game /
        # ESPN date missing). Fill from the same upcoming schedule so the
        # post-tip filter does not wipe a full slate.
        starts = {
            str(game.get("event_id") or ""): game.get("start_time")
            for game in upcoming
            if game.get("event_id") and game.get("start_time")
        }
        for row in payload.get("props") or []:
            if not row.get("event_start"):
                tip = starts.get(str(row.get("event_id") or ""))
                if tip:
                    row["event_start"] = tip
        published_at = datetime.now(timezone.utc)
        payload["props"] = [row for row in payload.get("props") or []
                            if _aware(row.get("event_start")) and _aware(row["event_start"]) > published_at]
        available = bool(payload.get("props"))
        payload.update(availability="ready" if available else "no_verified_props",
                       availability_reason=None if available else
                       "Fixtures are scheduled, but eligible player histories or verified prop lines are unavailable.")
    elif schedule:
        # All tips for `day` have started — advance to the next day that still
        # has unstarted games so the hub is not an empty slate_started board.
        base = datetime.strptime(day, "%Y-%m-%d").date()
        advanced = None
        for delta in range(1, 8):
            cand = (base + timedelta(days=delta)).isoformat()
            try:
                cand_schedule = engine.fetch_schedule_and_teams(
                    league, datetime.strptime(cand, "%Y-%m-%d").date())
            except Exception:
                continue
            if any(
                _aware(game.get("start_time")) and _aware(game["start_time"]) > datetime.now(timezone.utc)
                for game in cand_schedule
            ):
                advanced = cand
                break
        if advanced:
            return build_one(site, league, advanced)
        payload = {"schema_version": VERSION, "schedule": schedule, "players": [], "props": [],
                   "availability": "slate_started",
                   "availability_reason": "The games for this date have started. View their saved selections and outcomes in Results.",
                   # Hub UI jumps here so a started night is not a dead end.
                   "next_date": (base + timedelta(days=1)).isoformat()}
    else:
        payload = {"schema_version": VERSION, "schedule": [], "players": [], "props": [],
                   "availability": "no_fixtures", "availability_reason": "No fixtures are scheduled for this date."}
        from contextlib import closing
        try:
            with closing(sqlite3.connect(Path(site.DATABASE).resolve().as_uri()+"?mode=ro", uri=True, timeout=3)) as conn:
                next_day = conn.execute(
                    "SELECT MIN(substr(game_date,1,10)) FROM games WHERE sport=? AND substr(game_date,1,10)>? "
                    "AND substr(game_date,1,10)<=?",
                    (league, day, (datetime.strptime(day, "%Y-%m-%d")+timedelta(days=7)).date().isoformat())).fetchone()[0]
                payload["next_date"] = next_day
        except sqlite3.Error:
            pass
    payload["requested_date"] = day
    payload["model_registry_version"] = MODEL_VERSION
    payload["player_pool_version"] = PLAYER_POOL_VERSION
    entry = {"ts": time.time(), "payload": payload}
    from prop_forecast_store import capture
    from prop_models import persist_training
    from props_navigation import game_catalog, bind_games
    section = preview(league, entry, limit=None, day=day)
    bind_games(section, game_catalog(site.DATABASE, day), entry)
    persist_training(site.DATABASE, payload.get("model_validation") or {})
    # Publication captures the whole slate, not merely the three-row hub preview.
    captured = capture(site.DATABASE, [section])
    expected = sum(bool(model.get("side")) for row in section.get("items") or []
                   if _aware(row.get("event_start")) and _aware(row["event_start"]) > datetime.now(timezone.utc)
                   for model in row.get("model_forecasts") or [])
    payload["publication_captured"] = captured >= expected
    entry = compact(entry)
    target = _path(site, league, day)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(entry, allow_nan=False))
    temporary.replace(target)
    return entry


def _loop():
    while True:
        try:
            _priority, _sequence, site, league, day = _QUEUE.get(timeout=60)
        except Empty:
            with _LOCK:
                active = list(_ACTIVE.items())
            for (_database, day), (site, seen) in active:
                if time.time()-seen < 3*3600 and day >= datetime.now(ET).date().isoformat():
                    for league, entry in entries(site, day).items():
                        if not entry or time.time()-float(entry.get("ts") or 0) >= TTL:
                            _enqueue(site, league, day)
            continue
        key = _key(site, league, day)
        previous = entries(site, day).get(league)
        if previous and (previous.get("payload") or {}).get("availability") == "unavailable":
            previous = None
        with _LOCK:
            _STATE[key] = {"status": "building", "ts": time.time()}
        failed = False
        try:
            time.sleep(max(0, _NOT_BEFORE-time.monotonic()))
            entry = run_isolated(site, league, day)
        except Exception as exc:
            # Never write hub "unavailable" from the queue — that blanked NBA for customers.
            logger.exception("Prop publication failed for %s %s", league, day)
            _soft_skip_transient(key, previous, league, day, str(exc))
            with _LOCK:
                # Short failed stamp so FAIL_COOLDOWN (default 120s on Render) spaces retries.
                _STATE[key] = {"status": "failed", "ts": time.time()}
            _QUEUE.task_done()
            time.sleep(max(5, int(os.getenv("PL_PROPS_FAIL_PAUSE_S", "15") or "15")))
            continue
        with _LOCK:
            _CACHE[key] = entry
            status = (
                "unavailable" if entry["payload"].get("refresh_notice") else entry["payload"].get("availability"))
            _STATE[key] = {"status": status, "ts": time.time()}
        _QUEUE.task_done()
