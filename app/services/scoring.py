"""Vendor scorecards, trends and vendor risk. Everything here is transparent arithmetic, not machine learning.

Component scores (0-100), measured over the evaluation window (Settings):
  price        average of (lowest quote in the RFQ / this vendor's quote) x 100
  quality      100 - 5 x rejection %            (20% rejected or worse = 0)
  delivery     % of completed orders received on or before the promised date
  fulfilment   quantity received / quantity ordered on completed orders, %
  reliability  100 - 8 x standard deviation of delay in days (min 0)
A component with no data is left out and the other weights are scaled up; `coverage` shows how much weight was available.
"""
import statistics as st
from datetime import timedelta
from ..util import today, iso, pdate

COMPONENTS = [("price", "Price"), ("quality", "Quality"), ("delivery", "Delivery"), ("fulfilment", "Fulfilment"), ("reliability", "Reliability")]


def completed(db, since=None, until=None, vendor_id=None, category_id=None):
    sql = """SELECT p.id, p.code, p.vendor_id, p.quantity, p.received_qty, p.order_value, p.order_date, p.promised_date, p.actual_date, i.category_id,
             (SELECT SUM(n.inspected_qty) FROM inspections n WHERE n.po_id=p.id) AS inspected,
             (SELECT SUM(n.rejected_qty) FROM inspections n WHERE n.po_id=p.id) AS rejected,
             (SELECT SUM(n.returned_qty) FROM inspections n WHERE n.po_id=p.id) AS returned
             FROM purchase_orders p JOIN items i ON i.id=p.item_id WHERE p.status='Completed' AND p.actual_date IS NOT NULL"""
    a = []
    for cond, v in (("p.actual_date>=?", since), ("p.actual_date<=?", until), ("p.vendor_id=?", vendor_id), ("i.category_id=?", category_id)):
        if v: sql += " AND " + cond; a.append(v)
    rows = db.q(sql + " ORDER BY p.actual_date", a)
    for r in rows:
        r["delay"] = (pdate(r["actual_date"]) - pdate(r["promised_date"])).days
    return rows


def summarise(rows):
    if not rows:
        return dict(orders=0, on_time=None, avg_delay=None, reject=None, returned=None, fulfil=None, sd=None)
    d = [r["delay"] for r in rows]
    ins = sum(r["inspected"] or 0 for r in rows)
    return dict(orders=len(rows), on_time=100 * sum(x <= 0 for x in d) / len(d), avg_delay=sum(d) / len(d),
                reject=100 * sum(r["rejected"] or 0 for r in rows) / ins if ins else None,
                returned=100 * sum(r["returned"] or 0 for r in rows) / ins if ins else None,
                fulfil=min(100, 100 * sum(r["received_qty"] or 0 for r in rows) / sum(r["quantity"] for r in rows)),
                sd=st.pstdev(d) if len(d) > 2 else None)


def trend(rows, s):
    """Last 90 days against the 12 months before that."""
    cut, old = iso(today() - timedelta(days=90)), iso(today() - timedelta(days=455))
    rec, prev = summarise([r for r in rows if r["actual_date"] >= cut]), summarise([r for r in rows if old <= r["actual_date"] < cut])
    out = dict(label="Not enough data", recent=rec, previous=prev, reasons=[])
    if rec["orders"] < 5 or prev["orders"] < 5:
        return out
    drop = float(s["alert_ontime_drop"])
    dt, dd = rec["on_time"] - prev["on_time"], rec["avg_delay"] - prev["avg_delay"]
    dq = (rec["reject"] - prev["reject"]) if rec["reject"] is not None and prev["reject"] is not None else 0
    worse, better = [], []
    if dt <= -drop: worse.append(f"on-time rate fell {-dt:.0f} points to {rec['on_time']:.0f}%")
    if dt >= drop: better.append(f"on-time rate rose {dt:.0f} points to {rec['on_time']:.0f}%")
    if dd >= 1.5: worse.append(f"average delay grew by {dd:.1f} days")
    if dd <= -1.5: better.append(f"average delay shrank by {-dd:.1f} days")
    if dq >= 2: worse.append(f"rejection rate grew by {dq:.1f} points")
    if dq <= -2: better.append(f"rejection rate fell by {-dq:.1f} points")
    out["reasons"] = worse + better
    out["label"] = "Mixed" if worse and better else "Deteriorating" if worse else "Improving" if better else "Stable"
    return out


def price_scores(db, since):
    rows = db.q("SELECT rfq_id, vendor_id, unit_price FROM quotations WHERE substr(submitted_at,1,10)>=?", [since])
    low, cnt = {}, {}
    for r in rows:
        low[r["rfq_id"]] = min(low.get(r["rfq_id"], 1e18), r["unit_price"]); cnt[r["rfq_id"]] = cnt.get(r["rfq_id"], 0) + 1
    out = {}
    for r in rows:
        if cnt[r["rfq_id"]] > 1 and r["unit_price"] > 0:
            out.setdefault(r["vendor_id"], []).append(100 * low[r["rfq_id"]] / r["unit_price"])
    return {k: sum(v) / len(v) for k, v in out.items()}


def expired_docs(db):
    out = {}
    for r in db.q("SELECT vendor_id, doc_type, expiry_date FROM vendor_documents WHERE mandatory=1 AND expiry_date IS NOT NULL AND expiry_date<?", [iso(today())]):
        out.setdefault(r["vendor_id"], []).append(r["doc_type"])
    return out


def risk_points(m, tr, overdue, expired):
    p, why = 0, []
    if m["on_time"] is not None:
        if m["on_time"] < 60: p += 2; why.append(f"Only {m['on_time']:.0f}% of orders arrived on time (+2)")
        elif m["on_time"] < 80: p += 1; why.append(f"{m['on_time']:.0f}% of orders arrived on time (+1)")
    if m["reject"] is not None:
        if m["reject"] > 6: p += 2; why.append(f"{m['reject']:.1f}% of inspected quantity was rejected (+2)")
        elif m["reject"] > 3: p += 1; why.append(f"{m['reject']:.1f}% of inspected quantity was rejected (+1)")
    if tr["label"] == "Deteriorating": p += 1; why.append("Recent trend is deteriorating: " + ", ".join(tr["reasons"]) + " (+1)")
    if overdue >= 2: p += 1; why.append(f"{overdue} open orders are past their promised date (+1)")
    if expired: p += 1; why.append("Expired mandatory document: " + ", ".join(expired) + " (+1)")
    return p, ("High" if p >= 4 else "Medium" if p >= 2 else "Low"), why or ["No risk rule was triggered"]


def scorecards(db, s=None, category_id=None):
    s = s or db.settings()
    since = iso(today() - timedelta(days=round(float(s["eval_months"]) * 30.44)))
    allrows = {}
    for r in completed(db, since=iso(today() - timedelta(days=460)) if float(s["eval_months"]) <= 15 else since, category_id=category_id):
        allrows.setdefault(r["vendor_id"], []).append(r)
    prices, exp = price_scores(db, since), expired_docs(db)
    overdue = {r["vendor_id"]: r["n"] for r in db.q("SELECT vendor_id, COUNT(*) AS n FROM purchase_orders WHERE status IN ('Ordered','Partially Received') AND promised_date<? GROUP BY vendor_id", [iso(today())])}
    w = {k: float(s["w_" + k]) for k, _ in COMPONENTS}
    vs = db.q("SELECT * FROM vendors ORDER BY name")
    if category_id:
        ok = {r["vendor_id"] for r in db.q("SELECT vendor_id FROM vendor_categories WHERE category_id=?", [category_id])}
        vs = [v for v in vs if v["id"] in ok]
    out = []
    for v in vs:
        rows = allrows.get(v["id"], [])
        m = summarise([r for r in rows if r["actual_date"] >= since])
        c = dict(price=prices.get(v["id"]), quality=None if m["reject"] is None else max(0, 100 - 5 * m["reject"]), delivery=m["on_time"],
                 fulfilment=m["fulfil"], reliability=None if m["sd"] is None else max(0, 100 - 8 * m["sd"]))
        have = sum(w[k] for k in c if c[k] is not None)
        enough = m["orders"] >= int(float(s["min_orders"])) and have > 0
        tr = trend(rows, s)
        pts, risk, why = risk_points(m, tr, overdue.get(v["id"], 0), exp.get(v["id"]))
        out.append(dict(vendor=v, m=m, c=c, score=sum(w[k] * c[k] for k in c if c[k] is not None) / have if enough else None,
                        coverage=100 * have / (sum(w.values()) or 1), trend=tr, risk=risk if enough or pts >= 2 else "Not rated", points=pts, why=why,
                        overdue=overdue.get(v["id"], 0), expired=exp.get(v["id"], [])))
    out.sort(key=lambda r: -(r["score"] if r["score"] is not None else -1))
    for i, r in enumerate(out): r["rank"] = i + 1 if r["score"] is not None else None
    return out


def monthly(rows, months=24, quarterly=False):
    """Period-wise averages for the trend charts."""
    b = {}
    for r in rows:
        y, m = r["actual_date"][:4], int(r["actual_date"][5:7])
        b.setdefault(f"{y} Q{(m - 1) // 3 + 1}" if quarterly else f"{y}-{m:02d}", []).append(r)
    keys = sorted(b)[-(months // 3 if quarterly else months):]
    return keys, [summarise(b[k]) for k in keys]
