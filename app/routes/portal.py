"""Vendor self-service. A vendor only ever sees records that carry its own vendor id."""
from datetime import timedelta
from flask import Blueprint, render_template, request, redirect, g, flash
from ..db import get_db
from ..util import now, today, iso, plus, pdate, money_short
from ..web import *
from ..web import action, Bad
from ..services import scoring
from .buying import save_quote

bp = Blueprint("portal", __name__)
R = "SELECT f.*, r.item_id, r.quantity, r.specification, r.required_date, i.name AS item, i.unit, q.id AS qid, q.unit_price, q.lead_time_days, q.payment_days, q.warranty_months, q.spec_match, q.valid_until, q.notes, q.status AS qstatus FROM rfqs f JOIN rfq_vendors x ON x.rfq_id=f.id JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id LEFT JOIN quotations q ON q.rfq_id=f.id AND q.vendor_id=x.vendor_id WHERE x.vendor_id=?"


def _portal_extra(db, vid, c, rfqs, orders, docs):
    """Build live database metrics & chart series for the redesigned Vendor Portal."""
    T = today()
    T_iso = iso(T)
    comps = scoring.COMPONENTS

    # Radar points & strongest/lowest area insight
    radar = []
    for k, label in comps:
        val = c["c"].get(k)
        radar.append(dict(key=k, label=label, value=round(val) if val is not None else 0, raw=val))
    rated_axes = [r for r in radar if r["raw"] is not None]
    strongest = max(rated_axes, key=lambda x: x["raw"]) if rated_axes else None
    lowest = min(rated_axes, key=lambda x: x["raw"]) if rated_axes else None

    # Mark lowest axis for amber accent highlight on radar
    if lowest:
        for r in radar:
            r["low"] = (r["key"] == lowest["key"] and r["raw"] < 70)
    else:
        for r in radar:
            r["low"] = False

    # Action Card 1: Most urgent open RFQ without a quote (fallback: any open RFQ)
    open_rfqs = [r for r in rfqs if r["status"] == "Open" and r["close_date"] >= T_iso]
    unquoted = sorted([r for r in open_rfqs if not r["qid"]], key=lambda x: (x["close_date"], x["id"]))
    action_rfq = unquoted[0] if unquoted else (sorted(open_rfqs, key=lambda x: (x["close_date"], x["id"]))[0] if open_rfqs else None)
    if action_rfq:
        dl = (pdate(action_rfq["close_date"]) - T).days if action_rfq.get("close_date") else 0
        action_rfq = dict(action_rfq)
        action_rfq["urgency"] = "Closes today" if dl == 0 else ("Closes tomorrow" if dl == 1 else f"Closes in {dl} days")
        action_rfq["is_urgent"] = dl <= 1
        # Earlier quotes by THIS vendor for the same item
        prev_q = db.q(
            "SELECT q.unit_price, q.status, f.close_date FROM quotations q "
            "JOIN rfqs f ON f.id=q.rfq_id JOIN requisitions r ON r.id=f.requisition_id "
            "WHERE q.vendor_id=? AND r.item_id=? AND f.id<>? "
            "ORDER BY f.close_date DESC, q.id DESC LIMIT 2",
            [vid, action_rfq["item_id"], action_rfq["id"]],
        )
        for pq in prev_q:
            dt = pdate(pq["close_date"])
            pq["when"] = (dt.strftime("%b %Y") if dt else "") + (", " + (pq["status"] or "").lower() if pq.get("status") else "")
        action_rfq["prev_quotes"] = prev_q

    # Action Card 2: Most urgent unconfirmed order
    unconfirmed = [p for p in orders if not p["vendor_ack_at"] and p["status"] in ("Ordered", "Partially Received")]
    action_po = unconfirmed[0] if unconfirmed else None
    if action_po:
        action_po = dict(action_po)
        prev_po = db.one(
            "SELECT unit_price, order_date, promised_date FROM purchase_orders "
            "WHERE vendor_id=? AND item_id=? AND id<>? AND status IN ('Ordered','Partially Received','Completed') "
            "ORDER BY COALESCE(order_date, promised_date) DESC, id DESC LIMIT 1",
            [vid, action_po["item_id"], action_po["id"]],
        )
        if prev_po:
            dt = pdate(prev_po["order_date"] or prev_po["promised_date"])
            prev_po["when"] = "Last order, " + (dt.strftime("%b %Y") if dt else "")
        action_po["prev_po"] = prev_po

    # Summary KPI strip (from the 15 shown orders & closed RFQs matching the portal lists)
    to_deliver = [p for p in orders if p["status"] in ("Ordered", "Partially Received")]
    completed_orders = [p for p in orders if p["status"] == "Completed"]
    total_order_val = sum(p["order_value"] or 0 for p in orders)
    to_deliver_val = sum(p["order_value"] or 0 for p in to_deliver)
    completed_val = sum(p["order_value"] or 0 for p in completed_orders)

    del_dates = []
    for p in sorted(to_deliver, key=lambda x: x["promised_date"] or ""):
        dt = pdate(p["promised_date"])
        if dt:
            del_dates.append(dt.strftime("%d %b").lstrip("0"))
    if len(del_dates) == 2 and del_dates[0][-3:] == del_dates[1][-3:]:
        to_del_note = f"2 orders, {del_dates[0][:-4]} and {del_dates[1]}"
    elif del_dates:
        to_del_note = f"{len(to_deliver)} {'order' if len(to_deliver) == 1 else 'orders'}, " + ", ".join(del_dates[:2])
    else:
        to_del_note = "Nothing pending"

    # Closed RFQs pill stats
    closed_rfqs = [r for r in rfqs if r["status"] != "Open" or r["close_date"] < T_iso]
    selected_n = sum(r.get("qstatus") == "Selected" for r in closed_rfqs)
    closed_dots = [("win" if r.get("qstatus") == "Selected" else "miss") for r in closed_rfqs]
    earliest_closed = min([r["close_date"] for r in closed_rfqs if r.get("close_date")] or [None])
    since_lbl = f"closed since {pdate(earliest_closed).strftime('%b')}" if earliest_closed and pdate(earliest_closed) else ""

    # Order value by delivery month (span from earliest order month in `orders` up to latest promised month)
    month_bars = []
    if orders:
        ym_set = {}
        for p in orders:
            d = p["promised_date"] or p["order_date"]
            if not d:
                continue
            ym = d[:7]
            rec = ym_set.setdefault(ym, dict(val=0.0, n=0, pending=False))
            rec["val"] += float(p["order_value"] or 0)
            rec["n"] += 1
            if p["status"] in ("Ordered", "Partially Received"):
                rec["pending"] = True
        if ym_set:
            lo_ym, hi_ym = min(ym_set), max(ym_set)
            lo_y, lo_m = int(lo_ym[:4]), int(lo_ym[5:7])
            hi_y, hi_m = int(hi_ym[:4]), int(hi_ym[5:7])
            k_cur, k_end = lo_y * 12 + lo_m - 1, hi_y * 12 + hi_m - 1
            if k_end - k_cur > 11:
                k_cur = k_end - 11
            for kk in range(k_cur, k_end + 1):
                ym = f"{kk // 12}-{kk % 12 + 1:02d}"
                dt = pdate(ym + "-01")
                info = ym_set.get(ym, dict(val=0.0, n=0, pending=False))
                month_bars.append(dict(
                    ym=ym,
                    label=dt.strftime("%b") if dt else ym,
                    month_name=dt.strftime("%B") if dt else ym,
                    val=round(info["val"], 2),
                    val_short=money_short(info["val"]) if info["val"] > 0 else "None",
                    n=info["n"],
                    sub=f"{info['n']} {'order' if info['n'] == 1 else 'orders'}" if info["n"] else "No orders",
                    pending=info["pending"],
                ))
    max_m_val = max([b["val"] for b in month_bars] or [1])
    for b in month_bars:
        b["pct"] = round(100 * b["val"] / max_m_val, 1) if max_m_val > 0 and b["val"] > 0 else 0
    peak_m = max(month_bars, key=lambda x: x["val"]) if month_bars and max_m_val > 0 else None
    pending_ms = [b["month_name"] for b in month_bars if b["pending"]]
    if peak_m and pending_ms:
        month_sub = f"{peak_m['month_name']} was your biggest month. {pending_ms[-1]} is still to deliver."
    elif peak_m:
        month_sub = f"{peak_m['month_name']} was your biggest month."
    else:
        month_sub = "No orders recorded yet."

    # Order value by item (from the displayed orders)
    item_map = {}
    for p in orders:
        it = p["item"]
        item_map[it] = item_map.get(it, 0.0) + float(p["order_value"] or 0)
    item_sorted = sorted(item_map.items(), key=lambda x: -x[1])[:7]
    max_iv = item_sorted[0][1] if item_sorted else 1
    item_bars = [
        dict(name=nm, val=v, val_short=money_short(v), pct=round(100 * v / max_iv, 1) if max_iv else 0)
        for nm, v in item_sorted
    ]
    top_item_share = round(100 * item_sorted[0][1] / total_order_val) if item_sorted and total_order_val else 0
    top_item_note = f"{item_sorted[0][0].replace(' 40 W', '')} is {top_item_share}% of the total" if item_sorted else "No orders yet."

    # Documents with days remaining / expired
    doc_rows = []
    expired_n = 0
    for d in docs:
        ed = pdate(d["expiry_date"]) if d.get("expiry_date") else None
        left = (ed - T).days if ed else None
        is_exp = left is not None and left < 0
        if is_exp:
            expired_n += 1
        doc_rows.append(dict(
            doc_type=d["doc_type"],
            expiry_date=d["expiry_date"],
            days_left=left,
            is_expired=is_exp,
            tone="bad" if is_exp else ("warn" if left is not None and left <= 30 else "ok"),
            badge=f"{abs(left)} days overdue" if is_exp else (f"{left} days left" if left is not None else "Valid"),
        ))
    docs_sub = f"All {len(doc_rows)} are valid" if doc_rows and expired_n == 0 else (f"{expired_n} expired" if expired_n else "No documents uploaded.")

    # Annotate RFQ rows for table badges
    for r in rfqs:
        r["is_open"] = (r["status"] == "Open" and r["close_date"] >= T_iso)
        r["closes_today"] = (r["is_open"] and r["close_date"] == T_iso)
        r["closes_tomorrow"] = (r["is_open"] and r["close_date"] == plus(1))

    return dict(
        radar=radar,
        strongest=strongest,
        lowest=lowest,
        action_rfq=action_rfq,
        action_po=action_po,
        order_val=total_order_val,
        order_count=len(orders),
        to_deliver_val=to_deliver_val,
        to_deliver_count=len(to_deliver),
        to_deliver_note=to_del_note,
        completed_count=len(completed_orders),
        completed_val=completed_val,
        rfq_open_count=len(open_rfqs),
        rfq_closed_count=len(closed_rfqs),
        quotes_selected=selected_n,
        closed_dots=closed_dots,
        closed_since=since_lbl,
        month_bars=month_bars,
        month_sub=month_sub,
        item_bars=item_bars,
        top_item_note=top_item_note,
        doc_rows=doc_rows,
        docs_sub=docs_sub,
    )


@bp.get("/portal")
def home():
    db, v = get_db(), g.user["vendor_id"]
    c = next((c for c in scoring.scorecards(db, g.s) if c["vendor"]["id"] == v), None)
    if not c: abort(404)
    rfqs = [dict(r) for r in db.q(R + " ORDER BY f.id DESC LIMIT 15", [v])]
    docs = [dict(d) for d in db.q("SELECT * FROM vendor_documents WHERE vendor_id=? ORDER BY expiry_date", [v])]
    orders = [dict(p) for p in db.q("SELECT p.id, p.code, p.item_id, p.quantity, p.unit_price, p.order_value, p.order_date, p.promised_date, p.status, p.vendor_ack_at, i.name AS item, i.unit FROM purchase_orders p JOIN items i ON i.id=p.item_id WHERE p.vendor_id=? AND p.status IN ('Ordered','Partially Received','Completed') ORDER BY p.id DESC LIMIT 15", [v])]
    return render_template("portal.html", c=c, comps=scoring.COMPONENTS, rfqs=rfqs, docs=docs, orders=orders, vx=_portal_extra(db, v, c, rfqs, orders, docs))


@bp.route("/portal/rfqs/<int:id>", methods=["GET", "POST"])
def rfq(id):
    db, v = get_db(), g.user["vendor_id"]; r = get_or_404(R + " AND f.id=?", [v, id]); can = r["status"] == "Open" and r["close_date"] >= iso(today())
    if request.method == "POST":
        try:
            if not can: raise Bad("The closing date has passed.")
            save_quote(db, id, v); flash("Your quotation was submitted.", "success"); return redirect("/portal")
        except Bad as e: db.rollback(); flash(str(e), "danger"); return redirect(f"/portal/rfqs/{id}")
    return render_template("portal_rfq.html", r=r, can_quote=can, valid=r["valid_until"] or plus(45))


@bp.post("/portal/orders/<int:id>/ack")
@action("/portal")
def ack(id):
    db = get_db(); p = get_or_404("SELECT * FROM purchase_orders WHERE id=? AND vendor_id=? AND status IN ('Ordered','Partially Received')", [id, g.user["vendor_id"]])
    if p["vendor_ack_at"]: raise Bad("You already confirmed this order.")
    db.update("purchase_orders", id, vendor_ack_at=now()); log("Vendor confirmed order", "order", id, p["code"]); db.commit(); flash(f"{p['code']} confirmed.", "success")
