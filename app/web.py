"""Helpers shared by the route files."""
import os, secrets
from functools import wraps
from flask import g, abort, request, flash, redirect, current_app, send_from_directory
from .db import get_db
from .util import audit, pdate, iso

ALLOWED = {"pdf", "png", "jpg", "jpeg", "docx", "xlsx"}


class Bad(Exception):
    """A problem the user can fix; shown as a message."""


def need(*roles):
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            if g.user["role"] not in roles: abort(403)
            return f(*a, **k)
        return w
    return deco


def action(back):
    """For POST routes: shows Bad errors as messages, rolls back, and returns to `back`."""
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            try: return f(*a, **k) or redirect(back.format(**k))
            except Bad as e:
                get_db().rollback(); flash(str(e), "danger"); return redirect(back.format(**k))
        return w
    return deco


def log(act, entity="", eid="", detail=""): audit(get_db(), g.user["username"], act, entity, eid, detail)


def text(name, required=False, label=None, limit=250):
    v = request.form.get(name, "").strip()
    if required and not v: raise Bad(f"{label or name.replace('_', ' ').capitalize()} is required.")
    return v[:limit]


def number(name, label=None, low=None, high=None, required=True, whole=False):
    lab, v = label or name.replace("_", " ").capitalize(), request.form.get(name, "").strip().replace(",", "")
    if not v:
        if required: raise Bad(f"{lab} is required.")
        return None
    try: n = float(v)
    except ValueError: raise Bad(f"{lab} must be a number.")
    if n != n or abs(n) > 1e12: raise Bad(f"{lab} is out of range.")
    if low is not None and n < low: raise Bad(f"{lab} must be at least {low:g}.")
    if high is not None and n > high: raise Bad(f"{lab} must be at most {high:g}.")
    return int(n) if whole else n


def day(name, label=None, required=True, low=None, high=None):
    lab, v = label or name.replace("_", " ").capitalize(), request.form.get(name, "").strip()
    if not v:
        if required: raise Bad(f"{lab} is required.")
        return None
    d = pdate(v)
    if not d: raise Bad(f"{lab} is not a valid date.")
    if low and iso(d) < low: raise Bad(f"{lab} cannot be before {pdate(low):%d %b %Y}.")
    if high and iso(d) > high: raise Bad(f"{lab} cannot be after {pdate(high):%d %b %Y}.")
    return iso(d)


def get_or_404(sql, p):
    r = get_db().one(sql, p)
    if not r: abort(404)
    return r


def upload(name):
    f = request.files.get(name)
    if not f or not f.filename: return None, None
    ext = f.filename.rsplit(".", 1)[-1].lower() if "." in f.filename else ""
    if ext not in ALLOWED: raise Bad("Allowed file types: " + ", ".join(sorted(ALLOWED)) + ".")
    path = secrets.token_hex(12) + "." + ext
    f.save(os.path.join(current_app.config["UPLOADS"], path))
    return os.path.basename(f.filename.replace("\\", "/"))[:180], path


def send_upload(row):
    if not row or not row["file_path"]: abort(404)
    return send_from_directory(current_app.config["UPLOADS"], row["file_path"], as_attachment=True, download_name=row["file_name"])


def models(): return current_app.config["MODELS"]


def paginate(sql, params, count_sql, per=25):
    db = get_db(); total = db.val(count_sql, params) or 0
    pages = max(1, -(-total // per)); page = min(max(request.args.get("page", 1, int), 1), pages)
    return db.q(sql + f" LIMIT {per} OFFSET {(page - 1) * per}", params), dict(total=total, pages=pages, page=page)
