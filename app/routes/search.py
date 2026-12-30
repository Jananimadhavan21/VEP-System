"""Global search in the top bar. Staff only: the request guard keeps vendors inside /portal."""
from urllib.parse import quote_plus
from flask import Blueprint, render_template, request, jsonify
from ..db import get_db
from ..util import money, num

bp = Blueprint("search", __name__)


def like(q):
    """A LIKE pattern in which % and _ typed by the user are ordinary characters (used with ESCAPE '!')."""
    return "%" + q.lower().replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def where(*cols): return "(" + " OR ".join(f"LOWER({c}) LIKE ? ESCAPE '!'" for c in cols) + ")"


def find(db, q, n):
    p, u = like(q), quote_plus(q)
    run = lambda sql, cols, order: db.q(f"{sql} WHERE {where(*cols)} ORDER BY {order} LIMIT {int(n)}", [p] * len(cols))
    groups = [
        ("Vendors", "building", "/vendors?q=" + u, [dict(title=r["name"], sub=" · ".join(x for x in (r["code"], r["city"]) if x), status=r["status"], url=f"/vendors/{r['id']}") for r in run("SELECT * FROM vendors", ["name", "code", "city", "contact_person", "email"], "name")]),
        ("Purchase orders", "truck", "/orders?q=" + u, [dict(title=r["code"], sub=f"{r['vendor']} · {r['item']} · {money(r['order_value'])}", status=r["status"], url=f"/orders/{r['id']}") for r in run("SELECT p.*, v.name AS vendor, i.name AS item FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id", ["p.code", "v.name", "i.name"], "p.id DESC")]),
        ("Requisitions", "clipboard-list", None, [dict(title=r["code"], sub=f"{num(r['quantity'])} {r['unit'] or ''} of {r['item']}", status=r["status"], url=f"/rfqs/{r['rfq_id']}" if r["rfq_id"] else "/approvals" if r["status"] == "Submitted" else "/requisitions?status=" + r["status"]) for r in run("SELECT r.*, i.name AS item, i.unit, (SELECT MAX(f.id) FROM rfqs f WHERE f.requisition_id=r.id AND f.status<>'Cancelled') AS rfq_id FROM requisitions r JOIN items i ON i.id=r.item_id", ["r.code", "i.name"], "r.id DESC")]),
        ("Quotation requests", "file-signature", None, [dict(title=r["code"], sub=r["item"], status=r["status"], url=f"/rfqs/{r['id']}") for r in run("SELECT f.*, i.name AS item FROM rfqs f JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id", ["f.code", "i.name"], "f.id DESC")]),
        ("Invoices", "file-invoice", None, [dict(title=r["invoice_no"], sub=f"{r['vendor']} · {r['code']} · {money(r['amount'])}", status=r["payment_status"], url=f"/orders/{r['po_id']}") for r in run("SELECT n.*, p.code, v.name AS vendor FROM invoices n JOIN purchase_orders p ON p.id=n.po_id JOIN vendors v ON v.id=p.vendor_id", ["n.invoice_no", "p.code", "v.name"], "n.id DESC")]),
    ]
    return [dict(name=a, icon=i, more=m, rows=r) for a, i, m, r in groups if r]


@bp.get("/search")
def page():
    q = request.args.get("q", "").strip()[:100]
    return render_template("search.html", q=q, groups=find(get_db(), q, 10) if len(q) > 1 else [])


@bp.get("/search.json")
def suggest():
    q = request.args.get("q", "").strip()[:100]
    return jsonify(find(get_db(), q, 4) if len(q) > 1 else [])
