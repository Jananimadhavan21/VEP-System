"""Requisition -> approval -> RFQ -> quotations -> award -> purchase order -> receipt -> inspection -> invoice."""
import io, json
from datetime import timedelta
from flask import Blueprint, render_template, request, redirect, g, flash, send_file
from ..db import get_db
from ..util import now, today, iso, next_code, money, pdate, plus, num
from ..web import *
from ..web import need, action, Bad
from ..services import recommend, insights, reports, ml

bp = Blueprint("buying", __name__)
BUY = ("admin", "manager", "officer")


def not_self(uid):
    if uid == g.user["id"]: raise Bad("You created this record, so another person must approve it.")


# ---------------------------------------------------------------- requisitions
@bp.route("/requisitions", methods=["GET", "POST"])
def requisitions():
    db = get_db()
    if request.method == "POST":
        if g.user["role"] not in BUY: abort(403)
        try:
            item = db.one("SELECT * FROM items WHERE id=?", [request.form.get("item_id", type=int)])
            if not item: raise Bad("Choose an item.")
            c = next_code(db, "requisitions", "PR")
            i = db.insert("requisitions", code=c, item_id=item["id"], specification=text("specification") or item["specification"], quantity=number("quantity", low=.001), required_date=day("required_date", low=iso(today())),
                          est_unit_price=number("est_unit_price", "Estimated unit price", low=0, required=False), justification=text("justification", limit=1000), status="Submitted", created_by=g.user["id"], created_at=now())
            log("Requisition created", "requisition", i, c); db.commit(); flash(f"{c} sent for approval.", "success")
        except Bad as e: db.rollback(); flash(str(e), "danger")
        return redirect("/requisitions")
    st = request.args.get("status", ""); w, a = (" WHERE r.status=?", [st]) if st else ("", [])
    rows, pg = paginate("SELECT r.*, i.name AS item, i.unit, u.full_name AS who, (SELECT MAX(f.id) FROM rfqs f WHERE f.requisition_id=r.id AND f.status<>'Cancelled') AS rfq_id FROM requisitions r JOIN items i ON i.id=r.item_id LEFT JOIN users u ON u.id=r.created_by" + w + " ORDER BY r.id DESC", a, "SELECT COUNT(*) FROM requisitions r" + w)
    return render_template("requisitions.html", rows=rows, pg=pg, st=st, items=db.q("SELECT i.*, c.name AS cat FROM items i JOIN categories c ON c.id=i.category_id ORDER BY c.name, i.name"))


@bp.post("/requisitions/<int:id>/decide")
@need("admin", "manager")
@action("/approvals")
def req_decide(id):
    db = get_db(); r = get_or_404("SELECT * FROM requisitions WHERE id=?", [id])
    if r["status"] != "Submitted": raise Bad("This requisition was already decided.")
    not_self(r["created_by"]); ok = request.form.get("decision") == "approve"
    db.update("requisitions", id, status="Approved" if ok else "Rejected", approved_by=g.user["id"], approved_at=now(), decision_note=text("note", not ok, "A reason for rejecting"))
    log("Requisition " + ("approved" if ok else "rejected"), "requisition", id, r["code"]); db.commit(); flash(f"{r['code']} {'approved' if ok else 'rejected'}.", "success")


# ---------------------------------------------------------------- RFQ and quotations
@bp.get("/rfqs")
def rfqs():
    st = request.args.get("status", ""); w, a = (" WHERE f.status=?", [st]) if st else ("", [])
    rows, pg = paginate("SELECT f.*, r.code AS req, r.quantity, i.name AS item, i.unit, (SELECT COUNT(*) FROM rfq_vendors x WHERE x.rfq_id=f.id) AS invited, (SELECT COUNT(*) FROM quotations q WHERE q.rfq_id=f.id) AS quotes FROM rfqs f JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id" + w + " ORDER BY f.id DESC", a, "SELECT COUNT(*) FROM rfqs f" + w)
    ready = get_db().q("SELECT r.*, i.name AS item, i.unit FROM requisitions r JOIN items i ON i.id=r.item_id WHERE r.status='Approved' AND NOT EXISTS (SELECT 1 FROM rfqs f WHERE f.requisition_id=r.id AND f.status<>'Cancelled') ORDER BY r.id DESC")
    return render_template("rfqs.html", rows=rows, pg=pg, st=st, ready=ready)


@bp.route("/rfqs/new/<int:rid>", methods=["GET", "POST"])
@need(*BUY)
def rfq_new(rid):
    db = get_db(); r = get_or_404("SELECT r.*, i.name AS item, i.unit, i.category_id FROM requisitions r JOIN items i ON i.id=r.item_id WHERE r.id=?", [rid])
    if r["status"] != "Approved" or db.one("SELECT id FROM rfqs WHERE requisition_id=? AND status<>'Cancelled'", [rid]):
        flash("This requisition is not ready for an RFQ, or already has one.", "danger"); return redirect("/rfqs")
    from ..services.scoring import scorecards
    cards = [c for c in scorecards(db, g.s, r["category_id"]) if c["vendor"]["status"] == "Active"]
    if request.method == "POST":
        try:
            ids = {int(x) for x in request.form.getlist("vendors") if x.isdigit()} & {c["vendor"]["id"] for c in cards}
            if not ids: raise Bad("Invite at least one vendor.")
            c = next_code(db, "rfqs", "RFQ"); i = db.insert("rfqs", code=c, requisition_id=rid, issue_date=iso(today()), close_date=day("close_date", low=iso(today())), status="Open", created_by=g.user["id"])
            for v in ids: db.insert("rfq_vendors", rfq_id=i, vendor_id=v)
            log("RFQ issued", "rfq", i, f"{c}, {len(ids)} vendors invited"); db.commit(); flash(f"{c} issued.", "success"); return redirect(f"/rfqs/{i}")
        except Bad as e: db.rollback(); flash(str(e), "danger")
    return render_template("rfq_new.html", r=r, cards=cards, close=plus(7))


@bp.get("/rfqs/<int:id>")
def rfq(id):
    db = get_db()
    f = get_or_404("SELECT f.*, r.code AS req, r.quantity, r.specification, r.required_date, r.est_unit_price, r.item_id, i.name AS item, i.unit, i.category_id FROM rfqs f JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id WHERE f.id=?", [id])
    live = f["status"] in ("Open", "Closed")
    qs = recommend.rank(db, models(), id, g.s) if live else recommend.quotes(db, id)
    dec = db.one("SELECT d.*, u.full_name, v.name AS vendor, p.id AS po_id, p.code AS po FROM decisions d LEFT JOIN users u ON u.id=d.decided_by JOIN quotations q ON q.id=d.quotation_id JOIN vendors v ON v.id=q.vendor_id LEFT JOIN purchase_orders p ON p.quotation_id=q.id WHERE d.rfq_id=? ORDER BY d.id DESC LIMIT 1", [id])
    if dec: dec["ranking"] = json.loads(dec["ranking_json"] or "[]")
    price = db.one("SELECT COUNT(*) AS n, MIN(unit_price) AS lo, AVG(unit_price) AS av, MAX(unit_price) AS hi FROM purchase_orders WHERE item_id=? AND status='Completed' AND order_date>=?", [f["item_id"], plus(-365)])
    return render_template("rfq.html", f=f, qs=qs, live=live, dec=dec, price=price, parts=recommend.PARTS, trade=recommend.tradeoffs(qs) if live and qs else [],
                           invited=db.q("SELECT v.id, v.name, q.id AS qid FROM rfq_vendors x JOIN vendors v ON v.id=x.vendor_id LEFT JOIN quotations q ON q.rfq_id=x.rfq_id AND q.vendor_id=v.id WHERE x.rfq_id=? ORDER BY v.name", [id]),
                           js=[dict(id=q["id"], v=q["vendor"], ok=q["eligible"], p=q["parts"]) for q in qs] if live else [], w={k: float(g.s["r_" + k]) for k, _ in recommend.PARTS})


def save_quote(db, rfq_id, vendor_id):
    f = get_or_404("SELECT * FROM rfqs WHERE id=?", [rfq_id])
    if f["status"] != "Open": raise Bad("This RFQ is closed.")
    if not db.one("SELECT 1 AS x FROM rfq_vendors WHERE rfq_id=? AND vendor_id=?", [rfq_id, vendor_id]): raise Bad("This vendor was not invited to the RFQ.")
    d = dict(unit_price=number("unit_price", low=.01), lead_time_days=number("lead_time_days", "Lead time", low=1, high=730, whole=True), payment_days=number("payment_days", low=0, high=365, whole=True), warranty_months=number("warranty_months", low=0, high=240, whole=True, required=False) or 0,
             spec_match=request.form.get("spec_match") if request.form.get("spec_match") in ("Yes", "Partial", "No") else "Yes", valid_until=day("valid_until", low=iso(today())), notes=text("notes", limit=1000), submitted_at=now(), status="Submitted")
    fn, fp = upload("file")
    if fp: d.update(file_name=fn, file_path=fp)
    old = db.one("SELECT id FROM quotations WHERE rfq_id=? AND vendor_id=?", [rfq_id, vendor_id])
    if old: db.update("quotations", old["id"], **d)
    else: db.insert("quotations", rfq_id=rfq_id, vendor_id=vendor_id, **d)
    log("Quotation " + ("updated" if old else "recorded"), "rfq", rfq_id, f"vendor {vendor_id}, unit price {d['unit_price']}"); db.commit()


@bp.post("/rfqs/<int:id>/quote")
@need(*BUY)
@action("/rfqs/{id}")
def quote_add(id):
    save_quote(get_db(), id, request.form.get("vendor_id", type=int)); flash("Quotation saved.", "success")


@bp.post("/rfqs/<int:id>/status")
@need(*BUY)
@action("/rfqs/{id}")
def rfq_status(id):
    db = get_db(); f = get_or_404("SELECT * FROM rfqs WHERE id=?", [id]); to = request.form.get("to")
    if f["status"] not in ("Open", "Closed") or to not in ("Open", "Closed", "Cancelled"): raise Bad("This change is not allowed.")
    db.update("rfqs", id, status=to); log(f"RFQ {to.lower()}", "rfq", id, f["code"]); db.commit(); flash(f"{f['code']} is now {to.lower()}.", "success")


@bp.post("/rfqs/<int:id>/award")
@need(*BUY)
@action("/rfqs/{id}")
def award(id):
    db = get_db(); f = get_or_404("SELECT * FROM rfqs WHERE id=?", [id])
    if f["status"] not in ("Open", "Closed"): raise Bad("This RFQ was already awarded or cancelled.")
    qs = recommend.rank(db, models(), id, g.s); q = next((q for q in qs if q["id"] == request.form.get("quotation_id", type=int)), None)
    if not q: raise Bad("Choose a quotation.")
    if not q["eligible"]: raise Bad("This quotation cannot be selected: " + "; ".join(q["fail"]) + ".")
    why = text("reason", True, "A reason for the selection", 1000)
    if q["rank"] != 1 and len(why) < 15: raise Bad("You are choosing a vendor that is not ranked first. Please explain why in at least 15 characters.")
    db.insert("decisions", rfq_id=id, quotation_id=q["id"], reason=why, decided_by=g.user["id"], decided_at=now(), ranking_json=json.dumps([dict(vendor=x["vendor"], score=round(x["score"], 1), rank=x["rank"], price=x["unit_price"], delay=round(x["pred"]["delay"], 1)) for x in qs]))
    db.x("UPDATE quotations SET status='Not selected' WHERE rfq_id=?", [id]); db.update("quotations", q["id"], status="Selected"); db.update("rfqs", id, status="Awarded")
    c = next_code(db, "purchase_orders", "PO")
    po = db.insert("purchase_orders", code=c, vendor_id=q["vendor_id"], item_id=q["item_id"], requisition_id=f["requisition_id"], quotation_id=q["id"], quantity=q["quantity"], unit_price=q["unit_price"], order_value=round(q["quantity"] * q["unit_price"], 2),
                   payment_days=q["payment_days"], promised_date=plus(q["lead_time_days"]), status="Draft", created_by=g.user["id"], created_at=now(), selection_reason=why)
    log("RFQ awarded", "rfq", id, f"{f['code']} to {q['vendor']} (rank {q['rank']}), {c} drafted"); db.commit(); flash(f"{q['vendor']} selected. {c} is ready as a draft.", "success"); return redirect(f"/orders/{po}")


# ---------------------------------------------------------------- purchase orders
STATUSES = ["Draft", "Pending Approval", "Pending Final Approval", "Approved", "Ordered", "Partially Received", "Completed", "Cancelled"]


@bp.get("/orders")
def orders():
    db = get_db(); f = {k: request.args.get(k, "").strip() for k in ("q", "status", "vendor", "category", "from", "to")}
    c, a = ["1=1"], []
    if f["q"]: c.append("(LOWER(p.code) LIKE ? OR LOWER(v.name) LIKE ? OR LOWER(i.name) LIKE ?)"); a += ["%" + f["q"].lower() + "%"] * 3
    if f["status"] == "Overdue": c.append("p.status IN ('Ordered','Partially Received') AND p.promised_date<?"); a.append(iso(today()))
    elif f["status"] == "To inspect": c.append("EXISTS (SELECT 1 FROM receipts r WHERE r.po_id=p.id AND NOT EXISTS (SELECT 1 FROM inspections n WHERE n.receipt_id=r.id))")
    elif f["status"]: c.append("p.status=?"); a.append(f["status"])
    for k, col, op in (("vendor", "p.vendor_id", "="), ("category", "i.category_id", "="), ("from", "p.order_date", ">="), ("to", "p.order_date", "<=")):
        if f[k]: c.append(f"{col}{op}?"); a.append(int(f[k]) if k in ("vendor", "category") and f[k].isdigit() else f[k])
    J = " FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id LEFT JOIN predictions r ON r.po_id=p.id WHERE " + " AND ".join(c)
    rows, pg = paginate("SELECT p.*, v.name AS vendor, i.name AS item, i.unit, r.delay_risk" + J + " ORDER BY p.id DESC", a, "SELECT COUNT(*)" + J)
    from urllib.parse import urlencode
    return render_template("orders.html", rows=rows, pg=pg, f=f, statuses=["Overdue", "To inspect"] + STATUSES, vendors=db.q("SELECT id, name, status FROM vendors ORDER BY name"), cats=db.q("SELECT * FROM categories ORDER BY name"), items=db.q("SELECT i.*, c.name AS cat FROM items i JOIN categories c ON c.id=i.category_id ORDER BY c.name, i.name"), qs=urlencode({k: v for k, v in f.items() if v}))


@bp.post("/orders/new")
@need(*BUY)
@action("/orders")
def order_new():
    db = get_db(); v = db.one("SELECT * FROM vendors WHERE id=?", [request.form.get("vendor_id", type=int)]); it = db.one("SELECT * FROM items WHERE id=?", [request.form.get("item_id", type=int)])
    if not v or not it: raise Bad("Choose a vendor and an item.")
    if v["status"] != "Active": raise Bad(f"{v['name']} is {v['status'].lower()}, so new orders are blocked.")
    q, p = number("quantity", low=.001), number("unit_price", low=.01); c = next_code(db, "purchase_orders", "PO")
    i = db.insert("purchase_orders", code=c, vendor_id=v["id"], item_id=it["id"], quantity=q, unit_price=p, order_value=round(q * p, 2), promised_date=day("promised_date", low=iso(today())), payment_days=30, status="Draft", created_by=g.user["id"], created_at=now(), selection_reason=text("reason", True, "A reason for ordering without an RFQ", 1000))
    log("Direct purchase order created", "order", i, c); db.commit(); flash(f"{c} saved as a draft.", "success"); return redirect(f"/orders/{i}")


def get_po(id): return get_or_404("SELECT p.*, v.name AS vendor, v.address, v.city, v.contact_person, v.status AS vendor_status, i.name AS item, i.unit, i.specification, i.category_id, r.code AS req FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id LEFT JOIN requisitions r ON r.id=p.requisition_id WHERE p.id=?", [id])


@bp.get("/orders/<int:id>")
def order(id):
    db = get_db(); p = get_po(id)
    names = {u["id"]: u["full_name"] for u in db.q("SELECT id, full_name FROM users")}
    rec = db.q("SELECT r.*, n.id AS nid, n.inspected_qty, n.rejected_qty, n.returned_qty, n.result, n.defect_type, n.inspection_date FROM receipts r LEFT JOIN inspections n ON n.receipt_id=r.id WHERE r.po_id=? ORDER BY r.id", [id])
    late = (pdate(p["actual_date"]) - pdate(p["promised_date"])).days if p["actual_date"] and p["promised_date"] else None
    return render_template("order.html", p=p, rec=rec, late=late, names=names, pred=db.one("SELECT * FROM predictions WHERE po_id=?", [id]), inv=db.q("SELECT * FROM invoices WHERE po_id=? ORDER BY id", [id]),
                           log=db.q("SELECT * FROM audit_log WHERE entity='order' AND entity_id=? ORDER BY id DESC LIMIT 20", [str(id)]), left=p["quantity"] - (p["received_qty"] or 0), defects=["Dimension out of tolerance", "Surface damage", "Wrong specification", "Packing damage", "Functional failure", "Other"], due=plus(p["payment_days"] or 30),
                           steps=["Draft", "Approved", "Ordered", "Partially Received", "Completed"])


@bp.get("/orders/<int:id>/pdf")
def order_pdf(id):
    p = get_po(id); return send_file(reports.po_pdf(p, g.s["company_name"], g.s["sample_data"] == "1"), mimetype="application/pdf", as_attachment=True, download_name=p["code"] + ".pdf")


@bp.post("/orders/<int:id>/<act>")
@action("/orders/{id}")
def order_act(id, act):
    db, r = get_db(), g.user["role"]; p = get_po(id); st, val = p["status"], p["order_value"]
    lim, lim2 = float(g.s["approval_limit"]), float(g.s["final_approval_limit"])
    roles = dict(submit=BUY, approve=("admin", "manager"), reject=("admin", "manager"), place=BUY, cancel=BUY, receive=("admin", "officer", "inspector"), inspect=("admin", "inspector"), invoice=BUY)
    if act not in roles: abort(404)
    if r not in roles[act]: abort(403)

    def must(*ok):
        if st not in ok: raise Bad(f"This step is not possible while the order is {st.lower()}.")
    if act == "submit":
        must("Draft"); to = "Approved" if val <= lim else "Pending Approval"
        db.update("purchase_orders", id, status=to); log("Order submitted", "order", id, to); msg = "Approved automatically because it is within the approval limit." if to == "Approved" else "Sent for approval."
    elif act == "approve":
        must("Pending Approval", "Pending Final Approval"); not_self(p["created_by"])
        if st == "Pending Approval":
            to = "Pending Final Approval" if val > lim2 else "Approved"; db.update("purchase_orders", id, status=to, approved_by=g.user["id"], approved_at=now())
        else:
            if r != "admin": raise Bad("Only an administrator can give the final approval for this value.")
            if p["approved_by"] == g.user["id"]: raise Bad("You gave the first approval, so another administrator must give the final one.")
            to = "Approved"; db.update("purchase_orders", id, status=to, final_approved_by=g.user["id"])
        log("Order approved", "order", id, to); msg = "First approval recorded. An administrator must give the final approval." if to != "Approved" else "Order approved."
    elif act == "reject":
        must("Pending Approval", "Pending Final Approval"); n = text("note", True, "A reason for rejecting"); db.update("purchase_orders", id, status="Draft", remarks="Returned: " + n, approved_by=None, approved_at=None); log("Order returned", "order", id, n); msg = "Order returned to draft."
    elif act == "place":
        must("Approved")
        if p["vendor_status"] != "Active": raise Bad(f"The vendor is {p['vendor_status'].lower()} now, so the order cannot be placed.")
        db.update("purchase_orders", id, status="Ordered", order_date=iso(today()), promised_date=day("promised_date", low=iso(today()))); insights.ensure_predictions(db, models(), g.s, {id}); log("Order placed", "order", id, p["code"]); msg = "Order placed. The delay prediction was saved so it can be checked after delivery."
    elif act == "cancel":
        must("Draft", "Pending Approval", "Pending Final Approval", "Approved", "Ordered"); n = text("note", True, "A reason for cancelling"); db.update("purchase_orders", id, status="Cancelled", remarks="Cancelled: " + n); log("Order cancelled", "order", id, n); msg = "Order cancelled."
    elif act == "receive":
        must("Ordered", "Partially Received"); left = p["quantity"] - (p["received_qty"] or 0); q = number("quantity", low=.001)
        if q > left + 1e-9: raise Bad(f"Only {num(left, 3)} is still outstanding.")
        prev = db.val("SELECT MAX(receipt_date) FROM receipts WHERE po_id=?", [id])
        dt = day("receipt_date", low=max(p["order_date"], prev or ""), high=iso(today())); db.insert("receipts", po_id=id, receipt_date=dt, quantity=q, delivery_note=text("delivery_note", limit=80), received_by=g.user["id"])
        done = q >= left - 1e-9 or "short" in request.form; db.update("purchase_orders", id, received_qty=(p["received_qty"] or 0) + q, status="Completed" if done else "Partially Received", actual_date=dt if done else None)
        log("Goods received", "order", id, f"{num(q, 3)} {p['unit'] or ''}"); msg = "Receipt recorded." + (" The order is complete." if done else "")
    elif act == "inspect":
        rc = db.one("SELECT * FROM receipts WHERE id=? AND po_id=?", [request.form.get("receipt_id", type=int), id])
        if not rc or db.one("SELECT id FROM inspections WHERE receipt_id=?", [rc["id"]]): raise Bad("Choose a delivery that has not been inspected.")
        n = number("inspected_qty", low=.001, high=rc["quantity"]); rej = number("rejected_qty", low=0, high=n); ret = number("returned_qty", low=0, high=rej, required=False) or 0
        res = "Fail" if 100 * rej / n > float(g.s["quality_fail_pct"]) else "Pass"
        db.insert("inspections", po_id=id, receipt_id=rc["id"], inspection_date=day("inspection_date", low=rc["receipt_date"], high=iso(today())), inspected_qty=n, rejected_qty=rej, returned_qty=ret, defect_type=text("defect_type", limit=80) if rej else "", result=res, remarks=text("remarks", limit=1000), inspector_id=g.user["id"])
        log("Inspection recorded", "order", id, f"{res}, {num(rej, 3)} of {num(n, 3)} rejected"); msg = f"Inspection recorded: {res}."
    else:
        must("Partially Received", "Completed"); no = text("invoice_no", True, "Invoice number", 60); q, up = number("quantity", low=.001), number("unit_price", low=.01); dt = day("invoice_date", high=iso(today()))
        ok = (p["received_qty"] or 0) - (db.val("SELECT SUM(rejected_qty) FROM inspections WHERE po_id=?", [id]) or 0); before = db.val("SELECT SUM(quantity) FROM invoices WHERE po_id=?", [id]) or 0; tol = float(g.s["match_tolerance_pct"]) / 100; bad = []
        if db.one("SELECT n.id FROM invoices n JOIN purchase_orders p ON p.id=n.po_id WHERE p.vendor_id=? AND LOWER(n.invoice_no)=?", [p["vendor_id"], no.lower()]): bad.append("This invoice number was already entered for this vendor")
        if up > p["unit_price"] * (1 + tol): bad.append(f"Invoice price {money(up)} is above the PO price {money(p['unit_price'])}")
        if before + q > ok * (1 + tol) + 1e-9: bad.append(f"Invoiced quantity {num(before + q, 3)} is above the accepted quantity {num(ok, 3)}")
        db.insert("invoices", po_id=id, invoice_no=no, invoice_date=dt, due_date=iso(pdate(dt) + timedelta(days=p["payment_days"] or 30)), quantity=q, unit_price=up, amount=round(q * up, 2), match_status="Mismatch" if bad else "Matched", match_note="; ".join(bad) or "PO, receipt and invoice agree", payment_status="Unpaid")
        log("Invoice entered", "order", id, f"{no}: {'Mismatch' if bad else 'Matched'}"); msg = "Invoice saved. " + ("Mismatch: " + "; ".join(bad) + "." if bad else "It matches the order and the accepted quantity.")
    db.commit(); flash(msg, "success")


@bp.get("/approvals")
def approvals():
    db = get_db()
    return render_template("approvals.html", reqs=db.q("SELECT r.*, i.name AS item, i.unit, u.full_name AS who FROM requisitions r JOIN items i ON i.id=r.item_id LEFT JOIN users u ON u.id=r.created_by WHERE r.status='Submitted' ORDER BY r.id"),
                           pos=db.q("SELECT p.*, v.name AS vendor, i.name AS item, i.unit, u.full_name AS who, i.category_id FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id LEFT JOIN users u ON u.id=p.created_by WHERE p.status IN ('Pending Approval','Pending Final Approval') ORDER BY p.id"), bud={b["id"]: b for b in insights.budgets(db)})


@bp.get("/invoices")
def invoices():
    st = request.args.get("status", "Unpaid"); w, a = "", []
    if st in ("Unpaid", "Paid"): w, a = " WHERE n.payment_status=?", [st]
    if st == "Mismatch": w, a = " WHERE n.match_status='Mismatch'", []
    rows, pg = paginate("SELECT n.*, p.code, v.name AS vendor FROM invoices n JOIN purchase_orders p ON p.id=n.po_id JOIN vendors v ON v.id=p.vendor_id" + w + " ORDER BY n.due_date DESC, n.id DESC", a, "SELECT COUNT(*) FROM invoices n" + w)
    return render_template("invoices.html", rows=rows, pg=pg, st=st, due=get_db().one("SELECT COUNT(*) AS n, SUM(amount) AS v FROM invoices WHERE payment_status<>'Paid'"), late=get_db().one("SELECT COUNT(*) AS n, SUM(amount) AS v FROM invoices WHERE payment_status<>'Paid' AND due_date<?", [iso(today())]))


@bp.post("/invoices/<int:id>/pay")
@need("admin", "manager")
@action("/invoices")
def pay(id):
    db = get_db(); n = get_or_404("SELECT * FROM invoices WHERE id=?", [id])
    if n["payment_status"] == "Paid": raise Bad("This invoice is already marked as paid.")
    ref = text("payment_ref", True, "Payment reference", 80); why = text("why")
    if n["match_status"] == "Mismatch" and len(why) < 10: raise Bad("This invoice does not match the order. Explain why it is still being paid (at least 10 characters).")
    db.update("invoices", id, payment_status="Paid", paid_date=iso(today()), payment_ref=ref, match_note=n["match_note"] + (f". Paid because: {why}" if why else "")); log("Invoice marked paid", "order", n["po_id"], f"{n['invoice_no']}, {ref}"); db.commit(); flash("Marked as paid. This records the payment; it does not move any money.", "success")
