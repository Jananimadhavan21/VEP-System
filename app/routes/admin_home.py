"""Administrator dashboard: KPI cards, charts and the searchable tables. Every figure is read from the database."""
from flask import Blueprint, render_template, request, abort, g
from ..db import get_db
from ..util import today, iso, plus, pdate, num, money, money_short
from ..web import need, paginate
from ..services import scoring, insights
from .dashboards import daily_alerts, OVERDUE, WAITING
from .search import like, where

bp = Blueprint("admin_home", __name__)
LIVE = "status IN ('Ordered','Partially Received','Completed')"


def change(new, old): return 100 * (new - old) / old if old else None


def months(n):
    """The last n months as YYYY-MM, oldest first."""
    t = today(); k = t.year * 12 + t.month - 1
    return [f"{x // 12}-{x % 12 + 1:02d}" for x in range(k - n + 1, k + 1)]


def spark(v):
    """Smooth cubic path points and area fill of a trend line in a 120 x 32 box, plus the last point coordinates."""
    if len(v) < 2 or any(x is None for x in v): return None
    lo, hi = min(v), max(v); n = len(v)
    pts = [(round(120 * i / (n - 1), 1), round(27 - 22 * (x - lo) / (hi - lo) if hi > lo else 16, 1)) for i, x in enumerate(v)]
    d = f"M{pts[0][0]},{pts[0][1]}"
    for i in range(n - 1):
        x0, y0 = pts[i]; x1, y1 = pts[i + 1]; cx = round((x0 + x1) / 2, 1)
        d += f" C{cx},{y0} {cx},{y1} {x1},{y1}"
    area = f"{d} L120,32 L0,32 Z"
    return dict(d=d, area=area, ex=pts[-1][0], ey=pts[-1][1],
                points=" ".join(f"{x},{y}" for x, y in pts), end=round(100 * pts[-1][1] / 32, 1))


def kpis(db, cards, k, spend):
    a, b, t = plus(-29), plus(-59), iso(today())          # the last 30 days, and the 30 days before them
    n, n0 = [db.val("SELECT COUNT(*) FROM purchase_orders WHERE order_date BETWEEN ? AND ?", p) or 0 for p in ((a, t), (b, plus(-30)))]
    keys = months(12); placed = {r["m"]: r["n"] for r in db.q("SELECT substr(order_date,1,7) AS m, COUNT(*) AS n FROM purchase_orders WHERE order_date>=? GROUP BY substr(order_date,1,7)", [keys[0] + "-01"])}
    # Overdue on a past day: placed and promised before that day, and not finished by it
    rows = db.q("SELECT order_date, promised_date, actual_date FROM purchase_orders WHERE status<>'Cancelled' AND order_date IS NOT NULL AND promised_date IS NOT NULL")
    late_on = lambda d: sum(r["order_date"] <= d and r["promised_date"] < d and (not r["actual_date"] or r["actual_date"] > d) for r in rows)
    late = db.one("SELECT COUNT(*) AS n, SUM(order_value) AS v FROM purchase_orders WHERE " + OVERDUE, [t]); late0 = late_on(plus(-30))
    q, q0 = [scoring.summarise(scoring.completed(db, since=x, until=y))["on_time"] for x, y in ((plus(-90), None), (plus(-181), plus(-91)))]
    ms = [m["on_time"] for m in scoring.monthly(scoring.completed(db, since=keys[0] + "-01"), 12)[1]]
    vs = db.one("SELECT COUNT(*) AS n, SUM(CASE WHEN status='Active' THEN 1 ELSE 0 END) AS active FROM vendors")
    rated = [c for c in cards if c["score"] is not None and c["vendor"]["status"] != "Inactive"]
    last = str(int(t[:4]) - 1)        # this year so far, against the same dates last year
    year, year0 = [db.val(f"SELECT SUM(order_value) FROM purchase_orders WHERE {LIVE} AND order_date BETWEEN ? AND ?", p) or 0 for p in ((t[:4] + "-01-01", t), (last + "-01-01", last + t[4:]))]
    # delta: change against the earlier period; good: which direction is good news (None = neither)
    c = lambda label, url, value, note, delta=None, unit="%", good=None, small="", line=None, parts=None, tone="green", icon="wallet": dict(label=label, url=url, value=value, small=small, note=note, delta=delta, unit=unit, good=good, line=spark(line) if line else None, parts=parts, tone=tone, icon=icon)
    risk = [(r, sum(x["risk"] == r and x["vendor"]["status"] != "Inactive" for x in cards), tone) for r, tone in (("Low", "ok"), ("Medium", "mid"), ("High", "late"))]
    req_m = {r["m"]: r["n"] for r in db.q("SELECT substr(created_at,1,7) AS m, COUNT(*) AS n FROM requisitions WHERE created_at>=? GROUP BY substr(created_at,1,7)", [keys[0] + "-01"])}
    pend_line = [req_m.get(m, 0) for m in keys]
    if sum(pend_line) == 0: pend_line = [placed.get(m, 0) for m in keys]
    return [
        c("Spend this year", "/analytics", money_short(year), "vs. last year", change(year, year0), good="up", line=[spend.get(m, 0) or 0 for m in keys], tone="green", icon="coins"),
        c("Purchase orders", "/orders", num(db.val("SELECT COUNT(*) FROM purchase_orders") or 0, 0), "vs. prior 30 days", change(n, n0), good="up", line=[placed.get(m, 0) for m in keys], tone="blue", icon="cart-shopping"),
        c("On-time delivery", "/trends", "–" if q is None else f"{num(q, 0)}%", "vs. prior 90 days", None if q is None or q0 is None else q - q0, " pts", "up", line=ms, tone="violet", icon="truck-fast"),
        c("Overdue orders", "/orders?status=Overdue", num(late["n"], 0), "vs. 30 days ago", late["n"] - late0, "", "down", line=[late_on(plus(-30 * x)) for x in range(11, -1, -1)], tone="red", icon="triangle-exclamation"),
        c("Pending approvals", "/approvals", num(k["reqs"] + k["pos"], 0), f"{money_short(sum(r['value'] or 0 for r in k['rows']))} waiting", line=pend_line, tone="amber", icon="shield-halved"),
        c("Vendor score", "/evaluation", num(sum(x["score"] for x in rated) / len(rated) / 20, 1) if rated else "–", f"{num(vs['n'], 0)} vendors, {num(vs['active'] or 0, 0)} active", small="/ 5" if rated else "", parts=risk, tone="mint", icon="award"),
    ]


def pipeline(db, k):
    """Open work at each step from request to payment: how many records, their value, and what is late."""
    t = iso(today()); one = lambda sql, a=(): db.one("SELECT COUNT(*) AS n, " + sql, a)
    po = lambda *s: one(f"SUM(order_value) AS v FROM purchase_orders WHERE status IN ({','.join('?' * len(s))})", s)
    req = [r["value"] or 0 for r in k["rows"] if r["kind"] == "Requisition"]
    late = db.val("SELECT COUNT(*) FROM purchase_orders WHERE " + OVERDUE, [t]) or 0; due = db.val("SELECT COUNT(*) FROM invoices WHERE payment_status<>'Paid' AND due_date<?", [t]) or 0
    closing = db.val("SELECT COUNT(*) FROM rfqs WHERE status='Open' AND close_date<=?", [plus(3)]) or 0
    return [("Requisitions", "to approve", dict(n=len(req), v=sum(req)), "/approvals", ""), ("Quotations", "open RFQs", dict(n=db.val("SELECT COUNT(*) FROM rfqs WHERE status='Open'") or 0, v=None), "/rfqs?status=Open", f"{closing} closing in 3 days" if closing else ""),
            ("Order approval", "to approve", po("Pending Approval", "Pending Final Approval"), "/approvals", ""), ("Ready to place", "approved orders", po("Approved"), "/orders?status=Approved", ""),
            ("On order", "awaiting delivery", po("Ordered", "Partially Received"), "/orders?status=Ordered", f"{late} overdue" if late else ""), ("Inspection", "deliveries waiting", dict(n=db.val("SELECT COUNT(*) " + WAITING) or 0, v=None), "/orders?status=To+inspect", ""),
            ("Payment", "unpaid invoices", one("SUM(amount) AS v FROM invoices WHERE payment_status<>'Paid'"), "/invoices", f"{due} past due" if due else "")]


def queue(db, k):
    """The oldest records that need somebody to act."""
    t = today(); days = lambda d: (t - pdate(d)).days if d else 0; ago = lambda n: "today" if n < 1 else "1 day" if n == 1 else f"{n} days"
    late = db.q("SELECT p.id, p.code, p.order_value, p.promised_date, v.name AS vendor FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id WHERE p.status IN ('Ordered','Partially Received') AND p.promised_date<? ORDER BY p.promised_date, p.id", [iso(t)])
    wait = db.q("SELECT p.id, p.code, r.quantity, r.receipt_date, v.name AS vendor, i.unit " + WAITING + " ORDER BY r.receipt_date, r.id")
    big = sorted(k["rows"], key=lambda r: -(r["value"] or 0))
    return [("approve", "Approve", len(big), "/approvals", [dict(url=f"/orders/{r['id']}" if r["kind"] == "Purchase order" else "/approvals", code=r["code"], sub=r["vendor"] or r["item"], value=money(r["value"]), meta="Final approval" if r["status"] == "Pending Final Approval" else r["kind"], bad=False) for r in big[:5]]),
            ("late", "Overdue", len(late), "/orders?status=Overdue", [dict(url=f"/orders/{r['id']}", code=r["code"], sub=r["vendor"], value=money(r["order_value"]), meta=f"{ago(days(r['promised_date']))} late", bad=True) for r in late[:5]]),
            ("inspect", "Inspect", len(wait), "/orders?status=To+inspect", [dict(url=f"/orders/{r['id']}", code=r["code"], sub=r["vendor"], value=f"{num(r['quantity'])} {r['unit'] or ''}", meta=f"waiting {ago(days(r['receipt_date']))}" if days(r["receipt_date"]) else "received today", bad=days(r["receipt_date"]) > 7) for r in wait[:5]])]


def charts(db, cards, spend):
    t = iso(today())
    keys = months(24); val = lambda ks: [spend.get(m, 0) or 0 for m in ks]
    pair = lambda n: dict(type="gbar", unit="money", height=188, colors=["--prev", "--s1"], labels=keys[-n:], series=[dict(name="Same month a year earlier", data=val(keys[12 - n:12])), dict(name="This period", data=val(keys[-n:]))])
    delays = [r["delay"] for r in scoring.completed(db, since=plus(-90))]; lim = float(g.s["delay_high"]); share = lambda f: 100 * sum(map(f, delays)) / len(delays)
    split = [("On time", share(lambda d: d <= 0), "ok"), (f"Up to {num(lim, 0)} days late", share(lambda d: 0 < d <= lim), "mid"), ("Later", share(lambda d: d > lim), "late")] if delays else []
    ks, ms = scoring.monthly(scoring.completed(db, since=months(12)[0] + "-01"), 12)
    line = lambda f, name, unit, **kw: dict(type="line", unit=unit, area=1, height=196, labels=ks, series=[dict(name=name, data=[m[f] for m in ms])], **kw)
    rated = [c for c in cards if c["score"] is not None and c["vendor"]["status"] != "Inactive"]

    # Purchase Order Status donut (Completed, In Progress, Overdue) from real DB counts
    done_n = db.val("SELECT COUNT(*) FROM purchase_orders WHERE status='Completed'") or 0
    overdue_n = db.val("SELECT COUNT(*) FROM purchase_orders WHERE " + OVERDUE, [t]) or 0
    inprog_n = db.val("SELECT COUNT(*) FROM purchase_orders WHERE status IN ('Draft','Pending Approval','Pending Final Approval','Approved','Ordered','Partially Received')") or 0
    inprog_n = max(0, inprog_n - overdue_n)
    po_status = dict(type="donut", centre="Total Orders", colors=["--ok", "--mid", "--late"], labels=["Completed", "In Progress", "Overdue"], series=[dict(name="Orders", data=[done_n, inprog_n, overdue_n])])

    # Spend by Category (top 4 + Others) from real DB spend
    cat_rows = db.q(f"SELECT c.name, SUM(p.order_value) AS v FROM purchase_orders p JOIN items i ON i.id=p.item_id JOIN categories c ON c.id=i.category_id WHERE p.{LIVE} AND p.order_value>0 GROUP BY c.id ORDER BY v DESC")
    total_cat = sum(r["v"] for r in cat_rows) or 0
    shades = ["#0c6b4b", "#148760", "#2ea97b", "#64c29a", "#a3dbc2"]
    cat_spend = []
    if total_cat:
        top4 = cat_rows[:4]; rest = sum(r["v"] for r in cat_rows[4:])
        for idx, r in enumerate(top4):
            cat_spend.append(dict(name=r["name"], value=r["v"], pct=round(100 * r["v"] / total_cat), color=shades[idx]))
        if rest > 0:
            cat_spend.append(dict(name="Others", value=rest, pct=max(1, 100 - sum(x["pct"] for x in cat_spend)), color=shades[4]))
        max_pct = max(x["pct"] for x in cat_spend) or 1
        for x in cat_spend:
            x["bar"] = round(100 * x["pct"] / max_pct)

    # Recent 5 purchase orders
    recent = db.q("SELECT p.id, p.code, p.order_value, p.status, p.order_date, p.promised_date, p.created_at, v.name AS vendor, c.name AS category FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id JOIN categories c ON c.id=i.category_id ORDER BY p.id DESC LIMIT 5")

    # Top 5 vendors scored out of 5
    top5 = [dict(id=c["vendor"]["id"], name=c["vendor"]["name"], score5=c["score"] / 20, pct=c["score"]) for c in rated[:5]]

    # Alerts & Key Actions summary rows
    wait_n = db.val("SELECT COUNT(*) " + WAITING) or 0
    pend_po = db.val("SELECT COUNT(*) FROM purchase_orders WHERE status IN ('Pending Approval','Pending Final Approval')") or 0
    open_rfq = db.val("SELECT COUNT(*) FROM rfqs WHERE status='Open'") or 0
    unpaid_inv = db.val("SELECT COUNT(*) FROM invoices WHERE payment_status<>'Paid'") or 0
    action_rows = [
        ("Overdue POs", overdue_n, "/orders?status=Overdue", "triangle-exclamation", "red"),
        ("Deliveries to inspect", wait_n, "/orders?status=To+inspect", "clock", "amber"),
        ("POs to approve", pend_po, "/approvals", "file-signature", "blue"),
        ("Open RFQs", open_rfq, "/rfqs?status=Open", "comments", "violet"),
        ("Unpaid invoices", unpaid_inv, "/invoices", "file-invoice", "slate"),
    ]

    return dict(spend=[("12 months", pair(12)), ("6 months", pair(6)), ("24 months", dict(type="bar", unit="money", height=188, colors=["--s1"], labels=keys, series=[dict(name="Ordered value", data=val(keys))]))],
                total=sum(val(keys[12:])), total0=sum(val(keys[:12])), split=split, delivered=len(delays),
                trend=[("On time", line("on_time", "On-time delivery", "%", min=0, max=100)), ("Delay", line("avg_delay", "Average delay", " days")), ("Rejected", line("reject", "Rejected quantity", "%", min=0))],
                vendors=[("top", "Highest", rated[:6]), ("low", "Lowest", rated[::-1][:6])], budgets=sorted(insights.budgets(db), key=lambda b: -(b["pct"] or 0)),
                po_status=po_status, cat_spend=cat_spend, recent=recent, top5=top5, action_rows=action_rows,
                po_total=done_n + inprog_n + overdue_n)


# ---------------------------------------------------------------- tables
TABLES = {"orders": ("Purchase orders", ["Draft", "Pending Approval", "Pending Final Approval", "Approved", "Ordered", "Partially Received", "Completed", "Cancelled", "Overdue"], "Order, vendor or item"),
          "approvals": ("Pending approvals", ["Requisition", "Purchase order"], "Number, item or person"),
          "vendors": ("Vendor registrations", ["Active", "Under Review", "Inactive"], "Name, code, city or category"),
          "deliveries": ("Latest deliveries", ["To inspect", "Pass", "Fail", "Late"], "Order, vendor or item"),
          "alerts": ("Important alerts", ["High", "Medium"], "Alert text or type")}
PER = 8


def approvals():
    db = get_db()
    rows = db.q("SELECT r.id, r.code, 'Requisition' AS kind, i.name AS item, NULL AS vendor, r.quantity * r.est_unit_price AS value, u.full_name AS who, r.created_at, r.status FROM requisitions r JOIN items i ON i.id=r.item_id LEFT JOIN users u ON u.id=r.created_by WHERE r.status='Submitted'")
    rows += db.q("SELECT p.id, p.code, 'Purchase order' AS kind, i.name AS item, v.name AS vendor, p.order_value AS value, u.full_name AS who, p.created_at, p.status FROM purchase_orders p JOIN items i ON i.id=p.item_id JOIN vendors v ON v.id=p.vendor_id LEFT JOIN users u ON u.id=p.created_by WHERE p.status IN ('Pending Approval','Pending Final Approval')")
    return sorted(rows, key=lambda r: (r["created_at"] or "", r["code"]))


def table(name):
    """One page of a table, using the q (search), f (filter) and page arguments of the request."""
    q, f = request.args.get("q", "").strip()[:100], request.args.get("f", ""); f = f if f in TABLES[name][1] else ""
    c, a = ["1=1"], []
    def add(sql, *v): c.append(sql); a.extend(v)
    def search(*cols):
        if q: add(where(*cols), *[like(q)] * len(cols))
    def rows(cols, src, order): w = src + " WHERE " + " AND ".join(c); return paginate(f"SELECT {cols} {w} ORDER BY {order}", a, "SELECT COUNT(*) " + w, PER)

    if name == "orders":
        search("p.code", "v.name", "i.name")
        if f == "Overdue": add("p.status IN ('Ordered','Partially Received') AND p.promised_date<?", iso(today()))
        elif f: add("p.status=?", f)
        out, pg = rows("p.*, v.name AS vendor, i.name AS item", "FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id", "p.id DESC")
    elif name == "approvals":
        out = [r for r in approvals() if (not f or r["kind"] == f) and (not q or q.lower() in " ".join(str(r[x] or "") for x in ("code", "item", "vendor", "who")).lower())]
        n = len(out); pages = max(1, -(-n // PER)); p = min(max(request.args.get("page", 1, int), 1), pages); out, pg = out[(p - 1) * PER:p * PER], dict(total=n, pages=pages, page=p)
    elif name == "vendors":
        if q: add("(" + where("v.name", "v.code", "v.city") + " OR EXISTS (SELECT 1 FROM vendor_categories x JOIN categories k ON k.id=x.category_id WHERE x.vendor_id=v.id AND LOWER(k.name) LIKE ? ESCAPE '!'))", *[like(q)] * 4)
        if f: add("v.status=?", f)
        out, pg = rows("v.*", "FROM vendors v", "v.created_at DESC, v.id DESC"); cats = {}
        for r in get_db().q("SELECT x.vendor_id, k.name FROM vendor_categories x JOIN categories k ON k.id=x.category_id ORDER BY k.name"): cats.setdefault(r["vendor_id"], []).append(r["name"])
        for r in out: r["cats"] = ", ".join(cats.get(r["id"], []))
    elif name == "deliveries":
        search("p.code", "v.name", "i.name")
        res = "(SELECT MAX(n.result) FROM inspections n WHERE n.receipt_id=r.id)"
        if f == "To inspect": add(f"{res} IS NULL")
        elif f == "Late": add("r.receipt_date>p.promised_date")
        elif f: add(f"{res}=?", f)
        out, pg = rows(f"r.*, p.code, p.promised_date, v.name AS vendor, i.name AS item, i.unit, {res} AS result", "FROM receipts r JOIN purchase_orders p ON p.id=r.po_id JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id", "r.receipt_date DESC, r.id DESC")
    else:
        add("status='Open'"); search("title", "message", "alert_type")
        if f: add("severity=?", f)
        out, pg = rows("*", "FROM alerts", "CASE severity WHEN 'High' THEN 0 ELSE 1 END, id DESC")
    return dict(name=name, rows=out, pg=pg, per=PER, filtered=bool(q or f))


def erp_payload(db, cards, k, spend):
    """Live database payload tailored for the Executive Admin ERP Dashboard."""
    t = iso(today()); last = str(int(t[:4]) - 1)
    keys24 = months(24)
    val = lambda ks: [round(spend.get(m, 0) or 0, 2) for m in ks]
    year, year0 = [db.val(f"SELECT SUM(order_value) FROM purchase_orders WHERE {LIVE} AND order_date BETWEEN ? AND ?", p) or 0
                   for p in ((t[:4] + "-01-01", t), (last + "-01-01", last + t[4:]))]
    short_m = lambda ym: pdate(ym + "-01").strftime("%b") if pdate(ym + "-01") else ym
    short_my = lambda ym: pdate(ym + "-01").strftime("%b %y") if pdate(ym + "-01") else ym

    spend_data = dict(
        year=year,
        year0=year0,
        delta=change(year, year0),
        periods={
            "6": dict(labels=[short_m(m) for m in keys24[-6:]], cur=val(keys24[-6:]), prev=val(keys24[12 - 6:12]), title="6 months", total=sum(val(keys24[-6:])), prev_total=sum(val(keys24[12 - 6:12]))),
            "12": dict(labels=[short_m(m) for m in keys24[-12:]], cur=val(keys24[-12:]), prev=val(keys24[:12]), title="12 months", total=sum(val(keys24[-12:])), prev_total=sum(val(keys24[:12]))),
            "24": dict(labels=[short_my(m) for m in keys24], cur=val(keys24), prev=[], title="24 months", total=sum(val(keys24)), prev_total=0),
        },
    )

    # On-time delivery gauge
    q, q0 = [scoring.summarise(scoring.completed(db, since=x, until=y))["on_time"] for x, y in ((plus(-90), None), (plus(-181), plus(-91)))]
    awaiting = db.val("SELECT COUNT(*) FROM purchase_orders WHERE status IN ('Ordered','Partially Received')") or 0
    overdue_n = db.val("SELECT COUNT(*) FROM purchase_orders WHERE " + OVERDUE, [t]) or 0
    delivery = dict(
        pct=q,
        prior=q0,
        delta=None if q is None or q0 is None else q - q0,
        awaiting=awaiting,
        overdue=overdue_n,
    )

    # Purchase orders monthly trend
    a, b = plus(-29), plus(-59)
    po_total = db.val("SELECT COUNT(*) FROM purchase_orders") or 0
    n30, n0 = [db.val("SELECT COUNT(*) FROM purchase_orders WHERE order_date BETWEEN ? AND ?", p) or 0 for p in ((a, t), (b, plus(-30)))]
    keys12 = keys24[-12:]
    placed_map = {r["m"]: r["n"] for r in db.q("SELECT substr(order_date,1,7) AS m, COUNT(*) AS n FROM purchase_orders WHERE order_date>=? GROUP BY substr(order_date,1,7)", [keys12[0] + "-01"])}
    po_data = dict(
        total=po_total,
        last30=n30,
        prev30=n0,
        delta=change(n30, n0),
        labels=[short_m(m) for m in keys12],
        counts=[placed_map.get(m, 0) for m in keys12],
    )

    # Pending approvals breakdown
    req_rows = [r for r in k["rows"] if r["kind"] == "Requisition"]
    po_rows = [r for r in k["rows"] if r["kind"] == "Purchase order"]
    req_val = sum(r["value"] or 0 for r in req_rows)
    po_val = sum(r["value"] or 0 for r in po_rows)
    tot_val = req_val + po_val
    appr_data = dict(
        count=len(k["rows"]),
        value=tot_val,
        req_count=len(req_rows),
        req_value=req_val,
        po_count=len(po_rows),
        po_value=po_val,
        req_pct=round(100 * req_val / tot_val, 1) if tot_val else (50 if req_rows and po_rows else (100 if req_rows else 0)),
        po_pct=round(100 * po_val / tot_val, 1) if tot_val else (50 if req_rows and po_rows else (100 if po_rows else 0)),
    )

    # Vendor score & waffle risk squares (one square per non-inactive vendor)
    vs = db.one("SELECT COUNT(*) AS n, SUM(CASE WHEN status='Active' THEN 1 ELSE 0 END) AS active FROM vendors")
    active_cards = [c for c in cards if c["vendor"]["status"] != "Inactive"]
    rated = [c for c in active_cards if c["score"] is not None]
    avg5 = (sum(c["score"] for c in rated) / len(rated) / 20) if rated else None
    risk_order = {"Low": 0, "Medium": 1, "High": 2}
    squares = sorted(
        [dict(id=c["vendor"]["id"], name=c["vendor"]["name"], risk=c["risk"] or "Medium", score5=round(c["score"] / 20, 1) if c["score"] is not None else None) for c in active_cards],
        key=lambda x: (risk_order.get(x["risk"], 3), -(x["score5"] or 0), x["name"]),
    )
    low_n = sum(x["risk"] == "Low" for x in squares)
    med_n = sum(x["risk"] == "Medium" for x in squares)
    high_n = sum(x["risk"] == "High" for x in squares)
    tot_risk = max(low_n + med_n + high_n, 1)
    # Concentric ring fill ratios (kept proportional to actual vendor counts, never fake)
    low_arc = round(100 * low_n / tot_risk, 1) if (low_n + med_n + high_n) else 0
    med_arc = round(100 * med_n / tot_risk, 1) if (low_n + med_n + high_n) else 0
    high_arc = round(100 * high_n / tot_risk, 1) if (low_n + med_n + high_n) else 0
    vendor_data = dict(total=vs["n"] or 0, active=vs["active"] or 0, avg5=avg5, low=low_n, medium=med_n, high=high_n,
                       low_arc=low_arc, med_arc=med_arc, high_arc=high_arc, squares=squares)

    # Needs attention items
    all_po = db.q("SELECT order_date, promised_date, actual_date FROM purchase_orders WHERE status<>'Cancelled' AND order_date IS NOT NULL AND promised_date IS NOT NULL")
    late_30 = sum(r["order_date"] <= plus(-30) and r["promised_date"] < plus(-30) and (not r["actual_date"] or r["actual_date"] > plus(-30)) for r in all_po)
    late_diff = overdue_n - late_30
    late_note = f"Up {late_diff} from 30 days ago" if late_diff > 0 else (f"Down {abs(late_diff)} from 30 days ago" if late_diff < 0 else "No change from 30 days ago")
    unpaid_inv = db.val("SELECT COUNT(*) FROM invoices WHERE payment_status<>'Paid'") or 0
    due_inv = db.val("SELECT COUNT(*) FROM invoices WHERE payment_status<>'Paid' AND due_date<?", [t]) or 0
    open_rfq = db.val("SELECT COUNT(*) FROM rfqs WHERE status='Open'") or 0
    closing_rfq = db.val("SELECT COUNT(*) FROM rfqs WHERE status='Open' AND close_date<=?", [plus(3)]) or 0
    attention = [
        dict(icon="truck", tone="red", count=overdue_n, label=f"{'order is' if overdue_n == 1 else 'orders are'} overdue", title=f"{overdue_n} {'order is' if overdue_n == 1 else 'orders are'} overdue", sub=late_note, url="/orders?status=Overdue"),
        dict(icon="file-invoice-dollar", tone="red", count=due_inv, label=f"{'invoice is' if due_inv == 1 else 'invoices are'} past due", title=f"{due_inv} {'invoice is' if due_inv == 1 else 'invoices are'} past due", sub=f"Out of {unpaid_inv} unpaid", url="/invoices"),
        dict(icon="clock", tone="amber", count=closing_rfq, label=f"{'RFQ closes' if closing_rfq == 1 else 'RFQs close'} in 3 days", title=f"{closing_rfq} {'RFQ closes' if closing_rfq == 1 else 'RFQs close'} in 3 days", sub=f"{open_rfq} {'RFQ is' if open_rfq == 1 else 'RFQs are'} open", url="/rfqs?status=Open"),
        dict(icon="triangle-exclamation", tone="red", count=high_n, label=f"{'vendor is' if high_n == 1 else 'vendors are'} high risk", title=f"{high_n} {'vendor is' if high_n == 1 else 'vendors are'} high risk", sub=f"{med_n} more {'is' if med_n == 1 else 'are'} medium risk", url="/evaluation?risk=High"),
    ]

    # Overdue orders timeline (earliest promised date -> Today, max 6 rows shown)
    from datetime import timedelta
    T_dt = today()
    late_rows = db.q(
        "SELECT p.id, p.code, p.promised_date, p.status, v.name AS vendor, i.name AS item "
        "FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id "
        "WHERE p.status IN ('Ordered','Partially Received') AND p.promised_date<? "
        "ORDER BY p.promised_date ASC, p.id ASC",
        [t],
    )
    shown_late = late_rows[:6]
    tl_days = []
    if shown_late:
        earliest = pdate(shown_late[0]["promised_date"])
        span = max(1, (T_dt - earliest).days)
        if span > 11:
            start_dt = T_dt - timedelta(days=11)
            span = 11
        else:
            start_dt = earliest
        for i in range(span + 1):
            dt = start_dt + timedelta(days=i)
            tl_days.append(dict(label="Today" if i == span else dt.strftime("%d %b"), is_today=(i == span)))
        for r in shown_late:
            pd = pdate(r["promised_date"])
            dl = max(1, (T_dt - pd).days)
            col_span = max(1, span)
            offset = max(0, (pd - start_dt).days)
            # Align left edge cleanly to promised date column and end edge at Today column center
            left_pct = round(100 * offset / (col_span + 1), 2)
            end_pct = round(100 * (col_span + 0.55) / (col_span + 1), 2)
            width_pct = round(max(4, end_pct - left_pct), 2)
            r["days_late"] = dl
            r["left_pct"] = left_pct
            r["width_pct"] = width_pct
            r["inside_label"] = width_pct >= 28
            r["late_text"] = f"{dl} {'day' if dl == 1 else 'days'} late"
    overdue_timeline = dict(total=len(late_rows), shown=len(shown_late), days=tl_days, rows=shown_late)

    # Important alerts (up to 6 open alerts, cleanly formatted for title + subtitle)
    raw_alerts = db.q("SELECT severity, alert_type, title, message, link FROM alerts WHERE status='Open' ORDER BY CASE severity WHEN 'High' THEN 0 ELSE 1 END, id DESC LIMIT 6")
    alerts_clean = []
    for a in raw_alerts:
        at = a["title"] or ""
        if " is " in at:
            p0, p1 = at.split(" is ", 1)
            head, sub = p0, p1
        elif ": " in at:
            p0, p1 = at.split(": ", 1)
            head, sub = p0, p1
        else:
            head, sub = at, (a["message"] or "")[:58]
        alerts_clean.append(dict(severity=a["severity"], title=head, sub=sub, link=a["link"]))

    return dict(spend=spend_data, delivery=delivery, po=po_data, approvals=appr_data, vendors=vendor_data,
                attention=attention, overdue_timeline=overdue_timeline, alerts=alerts_clean)


@bp.get("/dashboard/admin")
@need("admin")
def home():
    db = get_db(); daily_alerts(db); cards = scoring.scorecards(db, g.s)
    rows = approvals(); reqs = sum(r["kind"] == "Requisition" for r in rows); k = dict(rows=rows, reqs=reqs, pos=len(rows) - reqs)
    spend = {r["m"]: r["v"] for r in db.q(f"SELECT substr(order_date,1,7) AS m, SUM(order_value) AS v FROM purchase_orders WHERE {LIVE} AND order_date>=? GROUP BY substr(order_date,1,7)", [months(24)[0] + "-01"])}
    return render_template("admin_home.html", kpis=kpis(db, cards, k, spend), flow=pipeline(db, k), queue=queue(db, k), c=charts(db, cards, spend), erp=erp_payload(db, cards, k, spend),
                           tables=TABLES, t=table("orders"), day=today().strftime("%A, ") + str(today().day) + today().strftime(" %B %Y"),
                           counts=dict(approvals=len(rows), alerts=db.val("SELECT COUNT(*) FROM alerts WHERE status='Open'") or 0), activity=db.q("SELECT * FROM audit_log ORDER BY id DESC LIMIT 6"))


@bp.get("/dashboard/admin/table/<name>")
@need("admin")
def table_part(name):
    if name not in TABLES: abort(404)
    return render_template("dashboard_admin_table.html", t=table(name))
