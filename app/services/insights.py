"""Alerts, review flags, supply concentration, budget use and spend forecast."""
from datetime import timedelta
import numpy as np
from ..util import today, iso, now, money, money_short, show_date
from . import ml, scoring


def ensure_predictions(db, folder, s, po_ids=None):
    """Stores one prediction per placed order, using only what was known on its order date."""
    rows = db.q("""SELECT p.*, i.category_id FROM purchase_orders p JOIN items i ON i.id=p.item_id LEFT JOIN predictions r ON r.po_id=p.id
                   WHERE r.id IS NULL AND p.status IN ('Ordered','Partially Received') AND p.order_date IS NOT NULL AND p.promised_date IS NOT NULL""")
    rows = [r for r in rows if po_ids is None or r["id"] in po_ids]
    from ..util import pdate
    for r in rows:
        r["asof"] = pdate(r["order_date"]).toordinal(); r["lead"] = (pdate(r["promised_date"]) - pdate(r["order_date"])).days
    m = ml.load(db, folder, "delay")
    for r, p in zip(rows, ml.predict(db, folder, rows, s)):
        db.insert("predictions", po_id=r["id"], model_version=m["version"] if m and m["use"] else "historical-average", predicted_delay=p["delay"], low_delay=p["low"], high_delay=p["high"],
                  delay_risk=p["risk"], quality_prob=p["q"], quality_risk=p["q_risk"], created_at=now())


def budgets(db):
    y = str(today().year)
    sp = {r["c"]: r["v"] for r in db.q("SELECT i.category_id AS c, SUM(p.order_value) AS v FROM purchase_orders p JOIN items i ON i.id=p.item_id WHERE p.status IN ('Ordered','Partially Received','Completed') AND substr(p.order_date,1,4)=? GROUP BY i.category_id", [y])}
    out = db.q("SELECT * FROM categories ORDER BY name")
    for c in out:
        c["spent"] = sp.get(c["id"], 0) or 0; c["pct"] = 100 * c["spent"] / c["annual_budget"] if c["annual_budget"] else None
    return out


def refresh_alerts(db, folder):
    s, T = db.settings(), today()
    ensure_predictions(db, folder, s)
    found, mth = {}, T.strftime("%Y-%m")

    def add(key, typ, sev, title, msg, link): found[key] = (typ, sev, title, msg, link)
    for c in scoring.scorecards(db, s):
        v = c["vendor"]
        if v["status"] == "Inactive": continue
        if c["trend"]["label"] == "Deteriorating":
            add(f"trend-{v['id']}-{mth}", "Performance", "High" if c["risk"] == "High" else "Medium", f"{v['name']}: performance is getting worse", "Last 90 days against the 12 months before: " + ", ".join(c["trend"]["reasons"]) + ".", f"/vendors/{v['id']}")
        r = c["trend"]["recent"]
        if r["orders"] >= 5 and r["reject"] is not None and r["reject"] > float(s["alert_reject_pct"]):
            add(f"reject-{v['id']}-{mth}", "Quality", "High", f"{v['name']}: rejection rate {r['reject']:.1f}%", f"In the last 90 days, {r['reject']:.1f}% of inspected quantity was rejected. The alert limit is {float(s['alert_reject_pct']):g}%.", f"/vendors/{v['id']}")
    for p in db.q("""SELECT p.id, p.code, p.promised_date, p.order_value, v.name, r.predicted_delay, r.delay_risk, r.quality_risk, r.quality_prob FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id
                     LEFT JOIN predictions r ON r.po_id=p.id WHERE p.status IN ('Ordered','Partially Received')"""):
        if p["promised_date"] and p["promised_date"] < iso(T):
            n = (T - T.fromisoformat(p["promised_date"])).days
            add(f"overdue-{p['id']}", "Overdue", "High" if n > 7 else "Medium", f"{p['code']} is {n} days overdue", f"{p['name']} promised delivery by {show_date(p['promised_date'])}. Order value {money(p['order_value'])}.", f"/orders/{p['id']}")
        elif p["delay_risk"] == "High":
            add(f"pdelay-{p['id']}", "Predicted risk", "Medium", f"{p['code']} may arrive late", f"Predicted delay for {p['name']} is {p['predicted_delay']:.1f} days, above the high-risk limit of {float(s['delay_high']):g} days. This is an estimate.", f"/orders/{p['id']}")
    lim = iso(T + timedelta(days=int(float(s["alert_expiry_days"]))))
    for d in db.q("SELECT d.*, v.name FROM vendor_documents d JOIN vendors v ON v.id=d.vendor_id WHERE v.status<>'Inactive' AND d.expiry_date IS NOT NULL AND d.expiry_date<=?", [lim]):
        gone = d["expiry_date"] < iso(T)
        add(f"doc-{d['id']}-{d['expiry_date']}", "Compliance", "High" if gone and d["mandatory"] else "Medium", f"{d['name']}: {d['doc_type']} {'has expired' if gone else 'expires soon'}", f"Expiry date {show_date(d['expiry_date'])}." + (" It is mandatory, so new awards are blocked once it expires." if d["mandatory"] else ""), f"/vendors/{d['vendor_id']}")
    for d in db.q("SELECT c.*, v.name FROM contracts c JOIN vendors v ON v.id=c.vendor_id WHERE c.end_date<=? AND c.end_date>=?", [lim, iso(T)]):
        add(f"contract-{d['id']}-{d['end_date']}", "Compliance", "Medium", f"{d['name']}: contract ends soon", f"{d['title']} ({d['reference_no']}) ends on {show_date(d['end_date'])}.", f"/vendors/{d['vendor_id']}")
    for b in budgets(db):
        if b["pct"] is not None and b["pct"] >= float(s["alert_budget_pct"]):
            over = b["pct"] >= 100
            add(f"budget-{b['id']}-{T.year}-{'over' if over else 'near'}", "Budget", "High" if over else "Medium", f"{b['name']} budget is {b['pct']:.0f}% used", f"{money_short(b['spent'])} of {money_short(b['annual_budget'])} has been ordered in {T.year}.", "/budgets")
    have = {r["alert_key"]: r for r in db.q("SELECT * FROM alerts")}
    new = 0
    for k, (typ, sev, ti, msg, link) in found.items():
        if k not in have:
            db.insert("alerts", alert_key=k, alert_type=typ, severity=sev, title=ti, message=msg, link=link, status="Open", created_at=now()); new += 1
        elif have[k]["status"] == "Open": db.update("alerts", have[k]["id"], title=ti, message=msg, severity=sev)
        elif have[k]["status"] == "Cleared": db.update("alerts", have[k]["id"], title=ti, message=msg, severity=sev, status="Open")
    for k, r in have.items():
        if r["status"] == "Open" and k not in found:
            db.update("alerts", r["id"], status="Cleared", resolved_at=now(), note="Condition no longer applies")
    db.set("last_alert_run", iso(T))
    db.commit()
    return new


def review_flags(db, days=180):
    """Unusual records worth a second look. A flag is a question, not proof of wrongdoing."""
    s, out, since = db.settings(), [], iso(today() - timedelta(days=days))
    lim = float(s["approval_limit"])
    rows = db.q("""SELECT p.id, p.code, p.vendor_id, p.item_id, p.unit_price, p.order_value, p.order_date, p.created_by, v.name AS vendor, i.name AS item FROM purchase_orders p
                   JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id WHERE p.order_date IS NOT NULL AND p.status<>'Cancelled' ORDER BY p.order_date, p.id""")
    past, last = {}, {}
    for r in rows:
        h = past.setdefault(r["item_id"], [])
        if len(h) >= 8 and r["order_date"] >= since:
            med = float(np.median(h[-30:])); mad = float(np.median(np.abs(np.array(h[-30:]) - med))) * 1.4826 or med * .02
            z, pc = (r["unit_price"] - med) / mad, 100 * (r["unit_price"] / med - 1)
            if z > 3.5 and pc > 15:
                out.append(dict(type="Unusual price", sev="High" if pc > 30 else "Medium", title=f"{r['code']}: {r['item']} at {money(r['unit_price'])}", why=f"{pc:.0f}% above the usual price of {money(med)} (median of the last {min(30, len(h))} orders). Vendor: {r['vendor']}.", link=f"/orders/{r['id']}", date=r["order_date"]))
        h.append(r["unit_price"])
        k = (r["vendor_id"], r["item_id"], r["created_by"]); p = last.get(k)
        if p and r["order_date"] >= since and p["order_value"] < lim and r["order_value"] < lim and p["order_value"] + r["order_value"] >= lim and (today().fromisoformat(r["order_date"]) - today().fromisoformat(p["order_date"])).days <= 7:
            out.append(dict(type="Possible split order", sev="Medium", title=f"{p['code']} and {r['code']}", why=f"Same item, vendor and buyer within 7 days. Each is below the approval limit of {money(lim)}, together they are {money(p['order_value'] + r['order_value'])}.", link=f"/orders/{r['id']}", date=r["order_date"]))
        last[k] = r
    for r in db.q("SELECT p.vendor_id, v.name, n.invoice_no, COUNT(*) AS n, MAX(n.amount) AS amount, MAX(n.po_id) AS po_id, MAX(n.invoice_date) AS d FROM invoices n JOIN purchase_orders p ON p.id=n.po_id JOIN vendors v ON v.id=p.vendor_id GROUP BY p.vendor_id, v.name, n.invoice_no HAVING COUNT(*)>1"):
        out.append(dict(type="Repeated invoice", sev="High", title=f"Invoice {r['invoice_no']} entered {r['n']} times", why=f"{r['name']}, {money(r['amount'])} each. Check before paying.", link=f"/orders/{r['po_id']}", date=r["d"]))
    for r in db.q("SELECT n.*, p.code, v.name FROM invoices n JOIN purchase_orders p ON p.id=n.po_id JOIN vendors v ON v.id=p.vendor_id WHERE n.match_status='Mismatch' AND n.payment_status<>'Paid'"):
        out.append(dict(type="Invoice mismatch", sev="Medium", title=f"{r['invoice_no']} for {r['code']}", why=f"{r['match_note']}. Vendor: {r['name']}.", link=f"/orders/{r['po_id']}", date=r["invoice_date"]))
    out.sort(key=lambda r: (r["sev"] != "High", -int((r["date"] or "0").replace("-", ""))))
    return out


def concentration(db):
    """How much each category depends on one vendor (last 12 months)."""
    rows = db.q("""SELECT c.name AS category, v.name AS vendor, SUM(p.order_value) AS v FROM purchase_orders p JOIN items i ON i.id=p.item_id JOIN categories c ON c.id=i.category_id JOIN vendors v ON v.id=p.vendor_id
                   WHERE p.status IN ('Ordered','Partially Received','Completed') AND p.order_date>=? GROUP BY c.name, v.name""", [iso(today() - timedelta(days=365))])
    d = {}
    for r in rows: d.setdefault(r["category"], []).append((r["v"], r["vendor"]))
    out = []
    for c, vs in sorted(d.items()):
        t = sum(x for x, _ in vs) or 1; top = max(vs); sh = 100 * top[0] / t
        out.append(dict(category=c, vendors=len(vs), top=top[1], share=sh, hhi=sum((100 * x / t) ** 2 for x, _ in vs), level="High" if sh > 60 or len(vs) == 1 else "Medium" if sh > 40 else "Low"))
    return sorted(out, key=lambda r: -r["share"])


def forecast(db, category_id=None, horizon=3):
    """Compares four simple methods on the last six months and uses the one with the smallest error."""
    sql, a = "SELECT substr(p.order_date,1,7) AS m, SUM(p.order_value) AS v FROM purchase_orders p JOIN items i ON i.id=p.item_id WHERE p.order_date IS NOT NULL AND p.status<>'Cancelled'", []
    if category_id: sql += " AND i.category_id=?"; a.append(category_id)
    rows = {r["m"]: r["v"] for r in db.q(sql + " GROUP BY substr(p.order_date,1,7) ORDER BY 1", a)}
    cur = today().strftime("%Y-%m")
    if not rows: return None
    y, m = map(int, min(rows).split("-")); ks = []
    while f"{y}-{m:02d}" < cur:
        ks.append(f"{y}-{m:02d}"); y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    ks = ks[1:]                       # the first month is usually partial
    v = [rows.get(k, 0) for k in ks]
    if len(v) < 12: return None
    def line(h, n):
        b, c = np.polyfit(np.arange(len(h[-12:])), h[-12:], 1); return max(0, c + b * (len(h[-12:]) - 1 + n))
    M = {"Same as last month": lambda h, n: h[-1], "Average of last 3 months": lambda h, n: np.mean(h[-3:]), "Average of last 12 months": lambda h, n: np.mean(h[-12:]), "12-month straight-line trend": line}
    err = {k: [abs(f(v[:i], 1) - v[i]) for i in range(len(v) - 6, len(v))] for k, f in M.items() if len(v) - 6 >= 6}
    mae = {k: float(np.mean(e)) for k, e in err.items()}
    best = min(mae, key=mae.get)
    fut, w = [], max(err[best])
    y, m = map(int, cur.split("-"))
    for n in range(1, horizon + 1):
        p = float(M[best](v, n)); fut.append(dict(month=f"{y}-{m:02d}", value=p, low=max(0, p - w), high=p + w)); y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return dict(months=ks[-18:], values=v[-18:], future=fut, method=best, mae=mae, avg=float(np.mean(v[-6:])))
