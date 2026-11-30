"""Flask routes for /ai-research — admin only."""
from __future__ import annotations

from flask import Blueprint, jsonify, make_response, redirect, render_template, request, url_for
from flask_login import current_user

from . import jobs, orchestrator, store

bp = Blueprint("ai_research", __name__)


def _is_admin() -> bool:
    try:
        return bool(
            getattr(current_user, "is_authenticated", False)
            and getattr(current_user, "is_admin", False)
        )
    except Exception:
        return False


def _deny(api: bool = False):
    if api:
        resp = jsonify({"ok": False, "error": "admin_only", "locked": True})
        resp.status_code = 403
        resp.headers["Cache-Control"] = "private, no-store"
        return resp
    if not getattr(current_user, "is_authenticated", False):
        return redirect(url_for("auth.login_page", next="/ai-research"))
    resp = make_response(render_template(
        "ai_research.html",
        locked=True,
        page_title="AI Research",
    ))
    resp.status_code = 403
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.before_request
def _admin_gate():
    # Allow the HTML page through so it can show login / locked state;
    # APIs always require admin.
    path = (request.path or "").rstrip("/") or "/"
    if path.startswith("/ai-research/api"):
        if not _is_admin():
            return _deny(api=True)
        return None
    return None


def _private(resp):
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


@bp.route("/ai-research")
def page():
    if not _is_admin():
        return _deny(api=False)
    history = store.list_history(limit=20)
    resp = make_response(render_template(
        "ai_research.html",
        locked=False,
        page_title="AI Research",
        history=history,
        intents=list(orchestrator.INTENTS),
    ))
    return _private(resp)


@bp.route("/ai-research/api/run", methods=["POST"])
def api_run():
    body = request.get_json(silent=True) or {}
    # Prefer async for longer scans
    async_mode = bool(body.get("async", True))
    payload = {
        "message": (body.get("message") or "").strip(),
        "intent": (body.get("intent") or "").strip() or None,
        "sport": (body.get("sport") or "").strip().upper() or None,
        "game_id": (body.get("game_id") or "").strip() or None,
        "away_team": (body.get("away_team") or "").strip() or None,
        "home_team": (body.get("home_team") or "").strip() or None,
    }
    if async_mode:
        job_id = jobs.start_job(payload)
        resp = jsonify({"ok": True, "job_id": job_id, "status": "queued"})
        return _private(resp)

    result = orchestrator.run_research(**payload)
    resp = jsonify(result)
    if not result.get("ok"):
        resp.status_code = 400
    return _private(resp)


@bp.route("/ai-research/api/status/<job_id>")
def api_status(job_id: str):
    st = jobs.job_status(job_id)
    if not st:
        resp = jsonify({"ok": False, "error": "unknown_job"})
        resp.status_code = 404
        return _private(resp)
    resp = jsonify({"ok": True, **st})
    return _private(resp)


@bp.route("/ai-research/api/history")
def api_history():
    limit = request.args.get("limit", 30, type=int)
    resp = jsonify({"ok": True, "rows": store.list_history(limit=limit)})
    return _private(resp)


@bp.route("/ai-research/api/report/<run_id>")
def api_report(run_id: str):
    payload = store.get_report(run_id)
    if not payload:
        resp = jsonify({"ok": False, "error": "not_found"})
        resp.status_code = 404
        return _private(resp)
    resp = jsonify({"ok": True, **payload})
    return _private(resp)


@bp.route("/ai-research/api/site-checker/latest")
def api_site_checker_latest():
    from . import site_checker_runner

    payload = site_checker_runner.load_latest()
    if not payload:
        resp = jsonify({"ok": False, "error": "none_yet"})
        resp.status_code = 404
        return _private(resp)
    resp = jsonify({"ok": True, **payload})
    return _private(resp)
