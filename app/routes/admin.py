"""Reports, history, budgets and catalogue, import, users, settings, audit, backup."""
import json, os, re, secrets, sqlite3, time
from flask import Blueprint, render_template, request, redirect, g, flash, send_file, session, current_app
from werkzeug.security import generate_password_hash, check_password_hash
from ..db import get_db, DEFAULT_SETTINGS, TABLES
from ..util import now, today, iso, verify_audit, show_date
from ..web import *
from ..web import need, action, Bad
from ..services import reports, insights, importer, scoring, recommend

bp = Blueprint("admin", __name__)


@bp.get("/reports")
def report():
    db = get_db(); k = request.args.get("kind", "vendors"); f = {x: request.args.get(x, "") for x in ("vendor", "category", "status", "from", "to")}
    if k not in reports.REPORTS: abort(404)
    for x in ("vendor", "category"):
        if not f[x].isdigit(): f[x] = ""
    cols, rows = reports.build(db, k, f); fmt = request.args.get("format"); title = reports.REPORTS[k][0]
    bits = [f"Created {show_date(iso(today()))}", f"{len(rows)} rows"] + ([f"From {show_date(f['from'])}"] if f["from"] else []) + ([f"To {show_date(f['to'])}"] if f["to"] else []) + (["SAMPLE DATA, not real records"] if g.s["sample_data"] == "1" else [])
    if fmt in ("csv", "xlsx", "pdf"):
        if fmt == "pdf" and len(rows) > 1500: flash("The PDF would be too long. Choose a shorter date range, or use Excel.", "danger"); return redirect("/reports?kind=" + k)
        b = reports.to_csv(cols, rows) if fmt == "csv" else (reports.to_xlsx if fmt == "xlsx" else reports.to_pdf)(title, cols, rows, " | ".join(bits))
        log("Report exported", "report", k, fmt); db.commit()
        return send_file(b, as_attachment=True, download_name=f"{k}_report_{iso(today())}.{fmt}", mimetype={"csv": "text/csv", "pdf": "application/pdf", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}[fmt])
    from urllib.parse import urlencode
    return render_template("reports.html", kinds=reports.REPORTS, k=k, title=title, f=f, cols=cols, rows=rows[:100], n=len(rows), qs=urlencode(dict(f, kind=k)), vendors=db.q("SELECT id, name FROM vendors ORDER BY name"), cats=db.q("SELECT * FROM categories ORDER BY name"))


@bp.get("/history")
def history():
    db, q, t = get_db(), request.args.get("q", "").strip().lower(), request.args.get("type", "")
    P = "JOIN purchase_orders p ON p.id=x.po_id JOIN vendors v ON v.id=p.vendor_id"
    parts = {"Order": "SELECT p.order_date AS d, 'Order' AS t, p.code AS code, p.id AS id, v.name AS vendor, p.status AS note, p.order_value AS amt FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id WHERE p.order_date IS NOT NULL",
             "Receipt": f"SELECT x.receipt_date AS d, 'Receipt' AS t, p.code AS code, p.id AS id, v.name AS vendor, x.delivery_note AS note, x.quantity*p.unit_price AS amt FROM receipts x {P} WHERE 1=1",
             "Inspection": f"SELECT x.inspection_date AS d, 'Inspection' AS t, p.code AS code, p.id AS id, v.name AS vendor, x.result AS note, x.rejected_qty*p.unit_price AS amt FROM inspections x {P} WHERE 1=1",
             "Invoice": f"SELECT x.invoice_date AS d, 'Invoice' AS t, p.code AS code, p.id AS id, v.name AS vendor, x.invoice_no AS note, x.amount AS amt FROM invoices x {P} WHERE 1=1"}
    use = [parts[t]] if t in parts else list(parts.values()); a = []
    if q: use = [s + " AND (LOWER(p.code) LIKE ? OR LOWER(v.name) LIKE ?)" for s in use]; a = [f"%{q}%"] * 2 * len(use)
    U = " UNION ALL ".join(use)
    rows, pg = paginate(f"SELECT * FROM ({U}) z ORDER BY d DESC, id DESC", a, f"SELECT COUNT(*) FROM ({U}) z", 40)
    from urllib.parse import urlencode
    return render_template("history.html", rows=rows, pg=pg, q=q, t=t, types=list(parts), qs=urlencode(dict(q=q, type=t)))


@bp.route("/budgets", methods=["GET", "POST"])
def budgets():
    db = get_db()
    if request.method == "POST":
        if not g.user["role"] in ("admin", "manager"): abort(403)
        try:
            act = request.form.get("act")
            if act == "budget":
                for c in db.q("SELECT * FROM categories"):
                    n = number(f"b{c['id']}", f"{c['name']} budget", low=0, required=False)
                    if n is not None and n != c["annual_budget"]: db.update("categories", c["id"], annual_budget=n); log("Budget changed", "category", c["id"], f"{c['name']}: {c['annual_budget']:.0f} to {n:.0f}")
            elif act == "category":
                n = text("name", True, limit=100)
                if db.one("SELECT id FROM categories WHERE LOWER(name)=?", [n.lower()]): raise Bad("This category already exists.")
                log("Category added", "category", db.insert("categories", name=n, annual_budget=0), n)
            elif act == "item":
                n, c = text("name", True, limit=140), request.form.get("category_id", type=int)
                if db.one("SELECT id FROM items WHERE LOWER(name)=?", [n.lower()]): raise Bad("This item already exists.")
                if not db.one("SELECT id FROM categories WHERE id=?", [c]): raise Bad("Choose a category.")
                log("Item added", "item", db.insert("items", name=n, category_id=c, unit=text("unit", limit=20) or "pcs", specification=text("specification")), n)
            db.commit(); flash("Saved.", "success")
        except Bad as e: db.rollback(); flash(str(e), "danger")
        return redirect("/budgets")
    b = insights.budgets(db)
    return render_template("budgets.html", rows=b, items=db.q("SELECT i.*, c.name AS cat, (SELECT COUNT(*) FROM purchase_orders p WHERE p.item_id=i.id) AS n FROM items i JOIN categories c ON c.id=i.category_id ORDER BY c.name, i.name"))


# ---------------------------------------------------------------- import
@bp.route("/import", methods=["GET", "POST"])
@need("admin", "manager", "officer")
def import_data():
    db, tmp = get_db(), current_app.config["TMP"]
    res = None
    if request.method == "POST":
        k = request.form.get("kind")
        if k not in importer.COLS: abort(400)
        for f in os.listdir(tmp):
            if time.time() - os.path.getmtime(os.path.join(tmp, f)) > 3600: os.remove(os.path.join(tmp, f))
        if request.form.get("token"):
            tk = request.form["token"]; p = os.path.join(tmp, tk + ".json")
            if tk != session.get("import") or not re.fullmatch(r"[0-9a-f]{24}", tk) or not os.path.exists(p): flash("This upload has expired. Upload the file again.", "danger"); return redirect("/import")
            with open(p, encoding="utf-8") as fh: rows = json.load(fh)
            os.remove(p); session.pop("import")
            try: importer.save(db, k, rows, g.user["id"])
            except Exception:
                db.rollback(); current_app.logger.exception("Import failed"); flash("Nothing was imported because a record could not be saved. The data may have changed since the check; upload the file again.", "danger"); return redirect("/import")
            log("Data imported", "import", k, f"{len(rows)} rows"); db.commit(); flash(f"{len(rows)} rows imported." + (" Open Model Monitoring and retrain to use them for predictions." if k == "orders" else ""), "success"); return redirect("/import")
        f = request.files.get("file"); ext = f.filename.rsplit(".", 1)[-1].lower() if f and f.filename else ""
        if ext not in ("csv", "xlsx"): flash("Choose a .csv or .xlsx file.", "danger"); return redirect("/import")
        tk = secrets.token_hex(12); p = os.path.join(tmp, tk + "." + ext); f.save(p)
        try:
            good, bad = importer.parse(p, ext, k, db); session["import"] = tk
            with open(os.path.join(tmp, tk + ".json"), "w", encoding="utf-8") as fh: json.dump(good, fh)
            res = dict(kind=k, good=len(good), bad=bad[:100], nbad=len(bad), token=tk, sample=good[:5], cols=importer.COLS[k])
        except ValueError as e: flash(str(e), "danger")
        except Exception: flash("This file could not be read. Check that it is a normal CSV or Excel file.", "danger")
        finally: os.remove(p)
    return render_template("import.html", res=res)


@bp.get("/import/template/<kind>")
def import_template(kind):
    if kind not in importer.COLS: abort(404)
    return send_file(reports.to_csv(importer.COLS[kind], [importer.EXAMPLE[kind]]), as_attachment=True, download_name=kind + "_template.csv", mimetype="text/csv")


# ---------------------------------------------------------------- users and settings
ROLES = dict(admin="Administrator", manager="Manager (approves)", officer="Procurement officer", inspector="Quality inspector", vendor="Vendor (portal only)")


@bp.route("/users", methods=["GET", "POST"])
@need("admin")
def users():
    db = get_db()
    if request.method == "POST":
        try:
            act = request.form.get("act")
            if act == "add":
                u, p, r = text("username", True, limit=60).lower(), request.form.get("password", ""), request.form.get("role")
                if not re.fullmatch(r"[a-z0-9._-]{3,60}", u): raise Bad("Username: 3 or more letters, numbers, dots or dashes.")
                if db.one("SELECT id FROM users WHERE username=?", [u]): raise Bad("This username is taken.")
                if len(p) < 8: raise Bad("Use a password with at least 8 characters.")
                if r not in ROLES: raise Bad("Choose a role.")
                v = request.form.get("vendor_id", type=int) if r == "vendor" else None
                if r == "vendor" and not db.one("SELECT id FROM vendors WHERE id=?", [v]): raise Bad("Choose which vendor this login belongs to.")
                i = db.insert("users", username=u, full_name=text("full_name", True, limit=120), email=text("email", limit=160), role=r, vendor_id=v, password_hash=generate_password_hash(p), active=1, created_at=now()); log("User added", "user", i, f"{u} ({r})")
            else:
                t = get_or_404("SELECT * FROM users WHERE id=?", [request.form.get("id", type=int)])
                if act == "toggle":
                    if t["id"] == g.user["id"]: raise Bad("You cannot disable your own account.")
                    db.update("users", t["id"], active=0 if t["active"] else 1); log("User " + ("disabled" if t["active"] else "enabled"), "user", t["id"], t["username"])
                elif act == "reset":
                    if len(request.form.get("password", "")) < 8: raise Bad("Use a password with at least 8 characters.")
                    db.update("users", t["id"], password_hash=generate_password_hash(request.form["password"]), failed_logins=0, locked_until=None); log("Password reset", "user", t["id"], t["username"])
            db.commit(); flash("Saved.", "success")
        except Bad as e: db.rollback(); flash(str(e), "danger")
        return redirect("/users")
    from ..seed import DEMO_USERS, VENDOR_LOGIN
    rows = db.q("SELECT u.*, v.name AS vendor FROM users u LEFT JOIN vendors v ON v.id=u.vendor_id ORDER BY u.id"); demo = {u: p for u, _, _, p in DEMO_USERS} | {VENDOR_LOGIN[0]: VENDOR_LOGIN[1]}
    return render_template("users.html", rows=rows, roles=ROLES, vendors=db.q("SELECT id, name FROM vendors ORDER BY name"), weak=[r["username"] for r in rows if r["active"] and r["username"] in demo and check_password_hash(r["password_hash"], demo[r["username"]])])


GROUPS = [("Company", [("company_name", "Company name", "text"), ("currency_symbol", "Currency symbol", "text")]),
          ("Vendor score weights", [("w_" + k, n, "n") for k, n in scoring.COMPONENTS] + [("eval_months", "Evaluation window (months)", "n"), ("min_orders", "Fewest completed orders needed for a score", "n")]),
          ("Recommendation weights", [("r_" + k, n, "n") for k, n in recommend.PARTS]),
          ("Risk limits", [("delay_medium", "Medium delay risk above (days)", "n"), ("delay_high", "High delay risk above (days)", "n"), ("quality_fail_pct", "Quality issue when rejected above (%)", "n")]),
          ("Alerts", [("alert_ontime_drop", "On-time rate drop (points)", "n"), ("alert_reject_pct", "Rejection rate above (%)", "n"), ("alert_expiry_days", "Warn before document expiry (days)", "n"), ("alert_budget_pct", "Budget used above (%)", "n")]),
          ("Approval and matching", [("approval_limit", "Orders above this need a manager", "n"), ("final_approval_limit", "Orders above this also need an administrator", "n"), ("match_tolerance_pct", "Invoice match tolerance (%)", "n")])]


@bp.route("/settings", methods=["GET", "POST"])
@need("admin")
def settings():
    db = get_db()
    if request.method == "POST":
        try:
            new = {k: (text(k, True, n, 60) if t == "text" else f"{number(k, n, low=0):g}") for _, fs in GROUPS for k, n, t in fs}
            for p, n in (("w_", "vendor score"), ("r_", "recommendation")):
                if sum(float(v) for k, v in new.items() if k.startswith(p)) <= 0: raise Bad(f"At least one {n} weight must be above zero.")
            if float(new["delay_high"]) <= float(new["delay_medium"]): raise Bad("The high delay limit must be above the medium limit.")
            if float(new["final_approval_limit"]) < float(new["approval_limit"]): raise Bad("The administrator limit cannot be below the manager limit.")
            if float(new["eval_months"]) < 1: raise Bad("The evaluation window must be at least 1 month.")
            ch = [k for k, v in new.items() if g.s.get(k) != v]
            for k in ch: db.set(k, new[k])
            if ch: log("Settings changed", "settings", "", ", ".join(f"{k}: {g.s.get(k)} to {new[k]}" for k in ch))
            db.commit(); insights.refresh_alerts(db, models()); flash("Settings saved.", "success")
        except Bad as e: db.rollback(); flash(str(e), "danger")
        return redirect("/settings")
    return render_template("settings.html", groups=GROUPS, sqlite=db.kind == "sqlite", n=db.val("SELECT COUNT(*) FROM purchase_orders"))


@bp.post("/settings/data")
@need("admin")
@action("/settings")
def data_reset():
    db = get_db(); act = request.form.get("act")
    if act == "clear":
        if request.form.get("confirm") != "DELETE": raise Bad("Type DELETE in capital letters to confirm.")
        for f in [r["file_path"] for t in ("vendor_documents", "quotations") for r in db.q(f"SELECT file_path FROM {t} WHERE file_path IS NOT NULL")]:
            p = os.path.join(current_app.config["UPLOADS"], os.path.basename(f))
            if os.path.exists(p): os.remove(p)
        db.x("DELETE FROM users WHERE vendor_id IS NOT NULL")
        for t in reversed(TABLES):
            if t not in ("settings", "users", "audit_log"): db.x(f"DELETE FROM {t}")
        db.set("sample_data", 0); db.set("company_name", "My Company"); log("All business data deleted", "system"); db.commit(); flash("All business data was deleted. Change the demo passwords under Users, then add or import your own records.", "success")
    elif act == "sample":
        if db.val("SELECT COUNT(*) FROM vendors") or db.val("SELECT COUNT(*) FROM categories"): raise Bad("Sample data can only be loaded into an empty system.")
        from ..seed import seed; from ..services import ml
        if db.kind == "sqlite": db.x("DELETE FROM sqlite_sequence WHERE name NOT IN ('users','audit_log')")
        seed(db)
        for k in ("delay", "quality"): ml.train(db, models(), k)
        insights.refresh_alerts(db, models()); flash("Sample data loaded.", "success")


@bp.post("/backup")
@need("admin")
def backup():
    if get_db().kind != "sqlite": flash("For MySQL, use the mysqldump tool to make a backup.", "warning"); return redirect("/settings")
    p = os.path.join(current_app.config["TMP"], "backup.db")
    if os.path.exists(p): os.remove(p)
    log("Database backup downloaded", "system"); get_db().commit(); dst = sqlite3.connect(p); get_db().c.backup(dst); dst.close()
    return send_file(p, as_attachment=True, download_name=f"procurement_backup_{iso(today())}.db")


@bp.get("/audit")
@need("admin", "manager")
def audit_page():
    db, q = get_db(), request.args.get("q", "").strip(); w, a = "", []
    if q: w, a = " WHERE LOWER(username) LIKE ? OR LOWER(action) LIKE ? OR LOWER(detail) LIKE ?", ["%" + q.lower() + "%"] * 3
    rows, pg = paginate("SELECT * FROM audit_log" + w + " ORDER BY id DESC", a, "SELECT COUNT(*) FROM audit_log" + w, 40); ok, at = verify_audit(db)
    return render_template("audit.html", rows=rows, pg=pg, q=q, ok=ok, at=at)
