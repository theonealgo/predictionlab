"""Gunicorn config — loaded automatically when Render runs `gunicorn NHL77FINAL:app`.

Dashboard start commands that omit `--worker-class` still pick up gthread here.
Prefer `bash render_start.sh` on Render so /data DB seeding and 8 threads apply.
"""
import os
import sys

# macOS + gunicorn: ObjC can initialize on a background thread before fork(); the
# child then SIGKILLs itself (prepush gate mis-labels that as OOM). Linux/Render
# is unaffected. Set before workers fork.
if sys.platform == "darwin":
    os.environ.setdefault("OBJC_DISABLE_INITIALIZE_FORK_SAFETY", "YES")

# Local only: the project folder (it holds .pushgit) serves just the 5122 site via
# ./run_local.sh. Test servers run from a copy (qa/test_copy.py) and never take 5122.
# Do not apply this on Render. A checkout that contains .pushgit would exit
# before binding $PORT and every request would 502.
_on_render = bool(os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID") or os.path.isdir("/data"))
if not _on_render and os.path.isdir(os.path.join(os.path.realpath(os.getcwd()), ".pushgit")):
    raise SystemExit("gunicorn refused: start test servers from a copy (qa/test_copy.py), not the project folder")
if os.environ.get("PORT") == "5122":
    raise SystemExit("gunicorn refused: port 5122 is the local site (./run_local.sh)")

# Render plan: 2 CPU / 5 GB (was 1 CPU / 2 GB). Host still shows every core.
# numpy / OpenBLAS / OpenMP start one thread (and buffer) per visible core, and
# glibc opens up to 8 malloc arenas per core — keep those capped so two workers
# or more gthreads do not chew the whole 5 GB. Set in the master so the forked
# worker inherits them; render_start.sh exports the same values.
for _k, _v in (("OMP_NUM_THREADS", "1"), ("OPENBLAS_NUM_THREADS", "1"), ("MKL_NUM_THREADS", "1")):
    os.environ.setdefault(_k, _v)
try:
    import ctypes as _ctypes

    _libc = _ctypes.CDLL("libc.so.6")
    _libc.mallopt(-8, 2)  # M_ARENA_MAX
    _libc.mallopt(-3, 131072)  # M_MMAP_THRESHOLD
    _libc.mallopt(-1, 131072)  # M_TRIM_THRESHOLD
except Exception:
    pass

# Stamp master start once. Worker recycles (max_requests) must NOT re-apply
# PL_BOOT_GRACE_S — that left card builds blocked while the homepage hammered.
try:
    import time as _time_boot
    from pathlib import Path as _Path_boot
    _boot_stamp = _Path_boot(os.environ.get("PL_BOOT_STAMP", "/data/.cache/gunicorn_boot_at"))
    _boot_stamp.parent.mkdir(parents=True, exist_ok=True)
    _boot_stamp.write_text(str(_time_boot.time()))
except Exception:
    pass

bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
# Heartbeat files on a slow disk make the master kill a live worker. Render
# then has no process answering and returns 502. /dev/shm stays in memory.
if os.path.isdir("/dev/shm"):
    worker_tmp_dir = "/dev/shm"
# 2 CPU / 5 GB: default 2 workers so one wedged rebuild does not freeze the site.
# Override with GUNICORN_WORKERS / WEB_CONCURRENCY. Stay at 1 if RSS climbs past ~2 GB/worker.
_on_render_host = bool(
    os.path.isdir("/data") or os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID")
)
_default_workers = "2" if _on_render_host else "1"
workers = max(1, int(
    os.environ.get("GUNICORN_WORKERS")
    or os.environ.get("WEB_CONCURRENCY")
    or _default_workers
))
worker_class = "gthread"
# 2 workers × 4 threads fits 2 CPU better than one worker with 8 gthreads.
# Override with GUNICORN_THREADS.
_default_threads = "4" if _on_render_host else "8"
threads = max(1, int(os.environ.get("GUNICORN_THREADS", _default_threads) or _default_threads))
# 120s was killing the only worker mid rebuild (WORKER TIMEOUT) and forcing a
# full cold boot under traffic. Allow one slow rebuild without recycling.
timeout = max(60, int(os.environ.get("GUNICORN_TIMEOUT", "180") or 180))
# Recycle is recovery if gthreads wedge. max_requests=400 recycled every ~5–10
# min under crawl (OAuth CSRF death). 5000 ≈ hours of normal traffic.
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "5000") or 5000)
max_requests_jitter = int(os.environ.get("GUNICORN_MAX_REQUESTS_JITTER", "200") or 200)


def when_ready(server):
    # #region agent log
    try:
        server.log.warning(
            "[dbg-B] gunicorn_ready workers=%s threads=%s max_requests=%s timeout=%s",
            workers, threads, max_requests, timeout,
        )
    except Exception:
        pass
    # #endregion


def worker_exit(server, worker):
    # #region agent log
    try:
        server.log.warning(
            "[dbg-B] worker_exit pid=%s max_requests=%s (recycle or kill)",
            getattr(worker, "pid", None), max_requests,
        )
    except Exception:
        pass
    # #endregion
# preload_app MUST stay False.
# With preload_app=True gunicorn imports the whole app in the MASTER *before*
# binding $PORT, so the port only opens after every top-level import finishes —
# Render (which has no healthCheckPath, so it uses TCP port detection) can time
# out waiting for the port and mark the deploy dead. It also means the daemon
# warm-up threads (ESPN odds pre-warmer, props/soccer backfills) start in the
# master, and fork() does NOT copy them into the worker that serves traffic —
# so the worker's caches stay cold and the first request fires ~31 synchronous
# ESPN calls and times out. With preload_app=False the master binds $PORT first,
# then the worker imports the app and runs those threads where they belong.
#
# Boot contract (NHL77FINAL): disk-seed prediction slates at import; defer
# preds/odds/props/soccer heavy work ≥60–120s so /healthz + homepage stay
# responsive on this single worker. Never force-rebuild seeded slates on boot.
# Served picks/results HTML lives on /data/.cache (served_cache.py) so a
# redeploy does not wipe every page and stampede this one worker.
preload_app = False
accesslog = "-"
errorlog = "-"
