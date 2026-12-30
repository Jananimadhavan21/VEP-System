"""Login, dashboard, vendors, alerts, assistant."""
import secrets
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, redirect, session, g, flash
from werkzeug.security import check_password_hash, generate_password_hash
from ..db import get_db
from ..util import now, today, iso, next_code, audit
from ..web import *
from ..web import need, action, Bad
from ..services import scoring, insights, assistant
from .dashboards import HOME

bp = Blueprint("core", __name__)
DUMMY = generate_password_hash("x")


@bp.route("/login", methods=["GET", "POST"])
def login():
    db = get_db()
    if request.method == "POST":
        name = request.form.get("username", "").strip().lower()
        u = db.one("SELECT * FROM users WHERE username=?", [name])
        if u and u["locked_until"] and u["locked_until"] > now():
            flash("Too many wrong attempts. Try again after 10 minutes.", "danger")
        elif check_password_hash(u["password_hash"] if u else DUMMY, request.form.get("password", "")) and u and u["active"]:
            db.update("users", u["id"], failed_logins=0, locked_until=None); audit(db, u["username"], "Signed in", "user", u["id"]); db.commit()
            session.clear(); session["uid"] = u["id"]; session["csrf"] = secrets.token_hex(16); session.permanent = bool(request.form.get("remember"))  # ticked: the login survives closing the browser
            return redirect(HOME.get(u["role"], "/"))
        else:
            if u:
                n = u["failed_logins"] + 1
                db.update("users", u["id"], failed_logins=0 if n >= 5 else n, locked_until=(datetime.now() + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S") if n >= 5 else None); db.commit()
            flash("Wrong username or password.", "danger")
    return render_template("login.html")


@bp.post("/logout")
def logout():
    session.clear(); return redirect("/login")


@bp.route("/password", methods=["GET", "POST"])
@need("admin")
def password():
    """The administrator's own password. Other accounts are reset under /users, which is also for administrators only."""
    if request.method == "POST":
        new = request.form.get("new", "")
        if not check_password_hash(g.user["password_hash"], request.form.get("old", "")): flash("The current password is wrong.", "danger")
        elif len(new) < 8: flash("Use at least 8 characters.", "danger")
        elif new != request.form.get("again"): flash("The two new passwords do not match.", "danger")
        else:
            get_db().update("users", g.user["id"], password_hash=generate_password_hash(new)); log("Password changed", "user", g.user["id"]); get_db().commit()
            flash("Password changed.", "success"); return redirect("/")
    return render_template("password.html")


# ---------------------------------------------------------------- vendors
@bp.get("/vendors")
def vendors():
    db, q, st, cat = get_db(), request.args.get("q", "").strip(), request.args.get("status", ""), request.args.get("category", type=int)
    cards = scoring.scorecards(db, g.s)
    regs = {}
    for r in db.q("SELECT x.vendor_id, c.id, c.name FROM vendor_categories x JOIN categories c ON c.id=x.category_id ORDER BY c.name"): regs.setdefault(r["vendor_id"], []).append(r)
    rows = [c for c in sorted(cards, key=lambda c: c["vendor"]["name"]) if (not q or q.lower() in " ".join(str(c["vendor"][f] or "") for f in ("name", "code", "contact_person", "city", "email")).lower())
            and (not st or c["vendor"]["status"] == st) and (not cat or any(r["id"] == cat for r in regs.get(c["vendor"]["id"], [])))]
    return render_template("vendors.html", rows=rows, regs=regs, q=q, st=st, cat=cat, cats=db.q("SELECT * FROM categories ORDER BY name"))


VF = ["name", "contact_person", "phone", "email", "address", "city", "tax_no", "notes"]


@bp.route("/vendors/new", methods=["GET", "POST"])
@bp.route("/vendors/<int:id>/edit", methods=["GET", "POST"])
@need("admin", "manager", "officer")
def vendor_form(id=None):
    db = get_db()
    v = get_or_404("SELECT * FROM vendors WHERE id=?", [id]) if id else dict(status="Active")
    mine = {r["category_id"] for r in db.q("SELECT category_id FROM vendor_categories WHERE vendor_id=?", [id])} if id else set()
    if request.method == "POST":
        try:
            d = {f: text(f, required=f == "name", limit=2000 if f == "notes" else 160) for f in VF}
            d["status"] = request.form.get("status") if request.form.get("status") in ("Active", "Inactive", "Under Review") else "Active"
            v = dict(v, **d); mine = {int(x) for x in request.form.getlist("categories") if x.isdigit()}
            if db.one("SELECT id FROM vendors WHERE LOWER(name)=? AND id<>?", [d["name"].lower(), id or 0]): raise Bad("A vendor with this name already exists.")
            if not mine: raise Bad("Choose at least one category.")
            if id: db.update("vendors", id, **d)
            else:
                id = db.insert("vendors", created_at=now(), **d); db.update("vendors", id, code=f"V{id:03d}")
            db.x("DELETE FROM vendor_categories WHERE vendor_id=?", [id])
            for c in mine: db.insert("vendor_categories", vendor_id=id, category_id=c)
            log("Vendor saved", "vendor", id, f"{d['name']} ({d['status']})"); db.commit(); flash("Vendor saved.", "success")
            return redirect(f"/vendors/{id}")
        except Bad as e: db.rollback(); flash(str(e), "danger")
    return render_template("vendor_form.html", v=v, mine=mine, cats=db.q("SELECT * FROM categories ORDER BY name"))


@bp.get("/vendors/<int:id>")
def vendor(id):
    db = get_db(); v = get_or_404("SELECT * FROM vendors WHERE id=?", [id])
    c = next(c for c in scoring.scorecards(db, g.s) if c["vendor"]["id"] == id)
    keys, ms = scoring.monthly(scoring.completed(db, vendor_id=id), 24, True)
    return render_template("vendor.html", v=v, c=c, comps=scoring.COMPONENTS, cats=db.q("SELECT c.name FROM vendor_categories x JOIN categories c ON c.id=x.category_id WHERE x.vendor_id=?", [id]),
                           docs=db.q("SELECT * FROM vendor_documents WHERE vendor_id=? ORDER BY expiry_date", [id]), contracts=db.q("SELECT * FROM contracts WHERE vendor_id=? ORDER BY end_date DESC", [id]),
                           orders=db.q("SELECT p.*, i.name AS item FROM purchase_orders p JOIN items i ON i.id=p.item_id WHERE p.vendor_id=? ORDER BY p.id DESC LIMIT 12", [id]),
                           quotes=db.q("SELECT q.*, f.code, i.name AS item FROM quotations q JOIN rfqs f ON f.id=q.rfq_id JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id WHERE q.vendor_id=? ORDER BY q.id DESC LIMIT 8", [id]),
                           delay=dict(type="line", unit=" days", labels=keys, series=[dict(name="Average delay", data=[m["avg_delay"] for m in ms])]), rej=dict(type="line", unit="%", min=0, labels=keys, series=[dict(name="Rejected quantity", data=[m["reject"] for m in ms])]))


@bp.post("/vendors/<int:id>/documents")
@need("admin", "manager", "officer")
@action("/vendors/{id}")
def add_document(id):
    db = get_db(); get_or_404("SELECT id FROM vendors WHERE id=?", [id])
    fn, fp = upload("file"); iss = day("issue_date", required=False)
    db.insert("vendor_documents", vendor_id=id, doc_type=text("doc_type", True, limit=80), reference_no=text("reference_no", limit=80), issue_date=iss, expiry_date=day("expiry_date", required=False, low=iss), mandatory=int("mandatory" in request.form), file_name=fn, file_path=fp)
    log("Vendor document added", "vendor", id, text("doc_type")); db.commit(); flash("Document added.", "success")


@bp.post("/vendors/<int:id>/documents/<int:did>/delete")
@need("admin", "manager")
@action("/vendors/{id}")
def del_document(id, did):
    db = get_db(); d = get_or_404("SELECT * FROM vendor_documents WHERE id=? AND vendor_id=?", [did, id])
    db.x("DELETE FROM vendor_documents WHERE id=?", [did]); log("Vendor document removed", "vendor", id, d["doc_type"]); db.commit(); flash("Document removed.", "success")


@bp.get("/files/<kind>/<int:id>")
def files(kind, id):
    if kind not in ("document", "quotation"): abort(404)
    return send_upload(get_db().one("SELECT * FROM " + ("vendor_documents" if kind == "document" else "quotations") + " WHERE id=?", [id]))


@bp.post("/vendors/<int:id>/contracts")
@need("admin", "manager", "officer")
@action("/vendors/{id}")
def add_contract(id):
    db = get_db(); get_or_404("SELECT id FROM vendors WHERE id=?", [id]); a = day("start_date")
    db.insert("contracts", vendor_id=id, title=text("title", True, limit=160), reference_no=text("reference_no", limit=80), start_date=a, end_date=day("end_date", low=a), contract_value=number("contract_value", low=0, required=False) or 0)
    log("Contract added", "vendor", id, text("title")); db.commit(); flash("Contract added.", "success")


# ---------------------------------------------------------------- alerts, assistant
@bp.get("/alerts")
def alerts():
    st, ty = request.args.get("status", "Open"), request.args.get("type", "")
    sql, a = "SELECT * FROM alerts WHERE 1=1", []
    if st != "All": sql += " AND status=?"; a.append(st)
    if ty: sql += " AND alert_type=?"; a.append(ty)
    db = get_db()
    return render_template("alerts.html", rows=db.q(sql + " ORDER BY CASE severity WHEN 'High' THEN 0 ELSE 1 END, id DESC LIMIT 200", a), st=st, ty=ty, types=[r["alert_type"] for r in db.q("SELECT DISTINCT alert_type FROM alerts ORDER BY alert_type")])


@bp.post("/alerts/refresh")
def alerts_refresh():
    n = insights.refresh_alerts(get_db(), models()); flash(f"Alerts checked. {n} new.", "success"); return redirect("/alerts")


@bp.post("/alerts/<int:id>/resolve")
@need("admin", "manager", "officer", "inspector")
@action("/alerts")
def alert_resolve(id):
    db = get_db(); a = get_or_404("SELECT * FROM alerts WHERE id=?", [id])
    db.update("alerts", id, status="Resolved", resolved_by=g.user["id"], resolved_at=now(), note=text("note", True, "A short note")); log("Alert resolved", "alert", id, a["title"]); db.commit(); flash("Alert resolved.", "success")


@bp.get("/ask")
def ask():
    q = request.args.get("q", "").strip()[:200]
    return render_template("ask.html", q=q, a=assistant.answer(get_db(), q) if q else None, examples=assistant.EXAMPLES)
