import configparser, os, secrets
from flask import Flask, g, session, request, render_template, abort, redirect, flash
from .db import DB, close_db, create_schema, get_db
from . import util


def create_app(base=None, **over):
    root = base or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    inst = over.get("INSTANCE") or os.path.join(root, "instance")
    for d in ("", "uploads", "models", "tmp"): os.makedirs(os.path.join(inst, d), exist_ok=True)
    cp = configparser.ConfigParser(interpolation=None); cp.read(os.path.join(root, "config.ini"), encoding="utf-8")
    # Order: environment variable (VEP_DATABASE_PASSWORD, ...), then config.ini, then the default.
    c = lambda s, k, d: os.environ.get(f"VEP_{s}_{k}".upper(), cp.get(s, k, fallback=d)).strip()
    live = os.environ.get("VEP_PRODUCTION") == "1"  # set only on the public server, see docs/PYTHONANYWHERE.md
    app = Flask(__name__, instance_path=os.path.abspath(inst))
    key, kf = os.environ.get("VEP_SECRET_KEY", "").strip(), os.path.join(inst, "secret.key")
    if live and len(key) < 32: raise RuntimeError("VEP_SECRET_KEY is missing or too short. Run deploy_setup.py.")
    if not key:
        if not os.path.exists(kf):
            with open(kf, "w") as f: f.write(secrets.token_hex(32))
        with open(kf) as f: key = f.read().strip()
    app.config.update(SECRET_KEY=key, DB_TYPE=c("database", "type", "sqlite").lower(), SQLITE_PATH=os.path.join(inst, "procurement.db"), MYSQL_HOST=c("database", "host", "127.0.0.1"),
                      MYSQL_PORT=c("database", "port", "3306"), MYSQL_USER=c("database", "user", "root"), MYSQL_PASSWORD=c("database", "password", ""), MYSQL_DATABASE=c("database", "name", "vendor_procurement"),
                      HOST=c("server", "host", "127.0.0.1"), PORT=int(c("server", "port", "5000")), UPLOADS=os.path.join(inst, "uploads"), MODELS=os.path.join(inst, "models"), TMP=os.path.join(inst, "tmp"),
                      MAX_CONTENT_LENGTH=8 * 1024 * 1024, TEMPLATES_AUTO_RELOAD=True, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", PERMANENT_SESSION_LIFETIME=8 * 3600)
    if live:
        hosts = [h.strip() for h in os.environ.get("VEP_ALLOWED_HOSTS", "").split(",") if h.strip()]
        if not hosts: raise RuntimeError("VEP_ALLOWED_HOSTS is missing. Run deploy_setup.py.")
        app.config.update(DEBUG=False, TRUSTED_HOSTS=hosts, SESSION_COOKIE_SECURE=True, TEMPLATES_AUTO_RELOAD=False)
    app.config.update(over)
    app.teardown_appcontext(close_db)
    app.jinja_env.filters.update(d=lambda x: util.show_date(x).replace(" ", "\u00a0"), money=util.money, short=util.money_short, num=util.num)
    app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True

    @app.before_request
    def guard():
        if request.endpoint == "static": return
        db = get_db()
        g.s = db.settings()
        g.user = db.one("SELECT * FROM users WHERE id=? AND active=1", [session["uid"]]) if session.get("uid") else None
        session.setdefault("csrf", secrets.token_hex(16))
        if request.method == "POST" and not secrets.compare_digest(request.form.get("csrf", "") or request.headers.get("X-CSRF", ""), session["csrf"]):
            abort(400, "This form has expired. Go back, refresh the page and try again.")
        if request.path == "/login": return
        if not g.user: return redirect("/login")
        if not session.permanent: session.modified = True  # renew the 8-hour limit on each request, as Flask does for permanent sessions
        if g.user["role"] == "vendor" and not request.path.startswith(("/portal", "/logout")):
            return redirect("/portal") if request.path == "/" else abort(403)
        if g.user["role"] != "vendor" and request.path.startswith("/portal"): abort(403)

    @app.context_processor
    def ctx():
        u = getattr(g, "user", None)
        staff = bool(u) and u["role"] != "vendor"
        n = get_db().val("SELECT COUNT(*) FROM alerts WHERE status='Open'") if staff else 0
        pending = sum(get_db().val(q) or 0 for q in ("SELECT COUNT(*) FROM requisitions WHERE status='Submitted'", "SELECT COUNT(*) FROM purchase_orders WHERE status IN ('Pending Approval','Pending Final Approval')")) if staff else 0
        notices = dashboards.open_alerts(get_db()) if staff else []
        return dict(user=u, home=dashboards.HOME.get(u["role"], "/") if u else "/", s=getattr(g, "s", {}), csrf_token=session.get("csrf", ""), can=lambda *r: bool(u) and u["role"] in r, open_alerts=n, notices=notices, pending=pending, path=request.path, today=util.iso(util.today()))

    @app.after_request
    def headers(r):
        r.headers["X-Content-Type-Options"] = "nosniff"; r.headers["X-Frame-Options"] = "DENY"; r.headers["Referrer-Policy"] = "same-origin"
        if request.endpoint != "static": r.headers["Cache-Control"] = "no-store"
        return r

    def err(e):
        code = getattr(e, "code", 500)
        msg = {403: "Your role does not have access to this page.", 404: "This page or record does not exist.", 413: "The file is larger than 8 MB."}.get(code) or (e.description if code == 400 else "Something went wrong. " + ("Please tell the administrator." if live else "The details are in the black window where the application is running."))
        if code == 500: app.logger.error("Unhandled error", exc_info=getattr(e, "original_exception", None) or e)
        return render_template("error.html", code=code, msg=msg), code
    for c_ in (400, 403, 404, 413, 500): app.register_error_handler(c_, err)

    from .routes import core, dashboards, search, admin_home, buying, intel, admin, portal
    for m in (core, dashboards, search, admin_home, buying, intel, admin, portal): app.register_blueprint(m.bp)
    return app


def first_run(app, say=print):
    """Creates tables, sample data, models and alerts the first time the application starts."""
    from .seed import seed
    from .services import ml, insights
    db = DB(app.config)
    try:
        if not db.has_schema():
            say("First start: creating the database and sample data ..."); create_schema(db); seed(db)
            say("Training the prediction models (about 10-60 seconds) ...")
            for k in ("delay", "quality"): say("  " + ml.train(db, app.config["MODELS"], k)[1])
            insights.refresh_alerts(db, app.config["MODELS"])
    finally: db.close()
