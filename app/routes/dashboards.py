"""One start page per role. HOME decides where a user goes; the role always comes from the users table."""
from datetime import timedelta
from flask import Blueprint, render_template, redirect, g, abort
from ..db import get_db
from ..util import today, iso, plus, pdate
from ..web import need, models
from ..services import scoring, insights

bp = Blueprint("dashboards", __name__)
HOME = {"admin": "/dashboard/admin", "manager": "/dashboard/manager", "officer": "/dashboard/officer", "inspector": "/dashboard/inspector", "vendor": "/portal"}

PO = "SELECT p.*, v.name AS vendor, i.name AS item, i.unit FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id WHERE "
OVERDUE = "status IN ('Ordered','Partially Received') AND promised_date<?"
WAITING = "FROM receipts r JOIN purchase_orders p ON p.id=r.po_id JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id WHERE NOT EXISTS (SELECT 1 FROM inspections n WHERE n.receipt_id=r.id)"


@bp.get("/")
def start():
    """Sends each user to the dashboard of their own role. An unknown role gets no dashboard, never the administrator's."""
    return redirect(HOME[g.user["role"]]) if g.user["role"] in HOME else abort(403)


def daily_alerts(db):
    if g.s.get("last_alert_run") != iso(today()): insights.refresh_alerts(db, models())


def open_alerts(db): return db.q("SELECT * FROM alerts WHERE status='Open' ORDER BY CASE severity WHEN 'High' THEN 0 ELSE 1 END, id DESC LIMIT 6")


def flag(row, value, need, bud, limit):
    """Why one waiting approval deserves attention first, or None. Uses the budget, dates and approval limit in the database."""
    b, T = bud.get(row["category_id"]), today(); left = (pdate(need) - T).days if need else None; age = (T - pdate(row["created_at"][:10])).days if row["created_at"] else 0
    after = 100 * (b["spent"] + (value or 0)) / b["annual_budget"] if b and b["annual_budget"] else 0
    if after >= 100: return dict(text=f"Budget goes to {after:.0f}%", tone="bad", why=f"{b['name']} budget is {b['pct']:.0f}% used and would reach {after:.0f}% with this")
    if left is not None and left <= 7: return dict(text="Date has passed" if left < 0 else f"Needed in {left} days" if left > 1 else "Needed now", tone="bad", why="The needed date is close")
    if age > 3: return dict(text=f"Waiting {age} days", tone="warn", why="Raised more than 3 days ago")
    if limit and (value or 0) > limit: return dict(text="Needs final approval", tone="warn", why="Above the final approval limit, so an administrator approves after you")


def manager_extra(db, cards, bud, reqs, pos):
    """Trends and totals for the manager's page. Reads only; every figure comes from the records."""
    from .admin_home import months, spark, change, LIVE
    T = today(); ks = months(24); yr = ks[12:]; by = lambda sql: {r["m"]: r["n"] or 0 for r in db.q(sql, [ks[0] + "-01"])}
    raised = by("SELECT substr(created_at,1,7) AS m, COUNT(*) AS n FROM requisitions WHERE created_at>=? GROUP BY substr(created_at,1,7)")
    orders = by("SELECT substr(created_at,1,7) AS m, COUNT(*) AS n FROM purchase_orders WHERE created_at>=? GROUP BY substr(created_at,1,7)")
    wrong = by("SELECT substr(invoice_date,1,7) AS m, COUNT(*) AS n FROM invoices WHERE match_status='Mismatch' AND invoice_date>=? GROUP BY substr(invoice_date,1,7)")
    spend = by(f"SELECT substr(order_date,1,7) AS m, SUM(order_value) AS n FROM purchase_orders WHERE {LIVE} AND order_date>=? GROUP BY substr(order_date,1,7)")
    # Overdue on a past day: placed and promised before that day, and not finished by it
    rows = db.q("SELECT order_date, promised_date, actual_date FROM purchase_orders WHERE status<>'Cancelled' AND order_date IS NOT NULL AND promised_date IS NOT NULL")
    late_on = lambda d: sum(r["order_date"] <= d and r["promised_date"] < d and (not r["actual_date"] or r["actual_date"] > d) for r in rows)
    late = [late_on(plus(-30 * x)) for x in range(11, -1, -1)]
    total = sum(b["annual_budget"] or 0 for b in bud); used, cum = 0, []
    for m in [m for m in yr if m[:4] == str(T.year)]: used += spend.get(m, 0); cum.append(100 * used / total if total else None)
    val = lambda k: [spend.get(m, 0) for m in k]; now, was = sum(val(yr)), sum(val(ks[:12])); full = [m for m in yr[:-1]]; top = max(yr, key=lambda m: spend.get(m, 0))
    pair = lambda n: dict(type="gbar", unit="money", height=262, rich=1, grad=1, change=1, colors=["--prev", "--s1"], labels=yr[-n:], series=[dict(name="Same month a year earlier", data=val(ks[12 - n:12])), dict(name="This period", data=val(yr[-n:]))])
    cats, lim = {b["id"]: b for b in bud}, float(g.s["final_approval_limit"])
    for r in reqs: r["flag"] = flag(r, r["quantity"] * (r["est_unit_price"] or 0), r["required_date"], cats, 0)
    for p in pos: p["flag"] = flag(p, p["order_value"], p["promised_date"], cats, lim)
    live = [c for c in cards if c["vendor"]["status"] != "Inactive"]
    return dict(raised=val_of(raised, yr), orders=val_of(orders, yr), wrong=val_of(wrong, yr), used=spark(cum), late=spark(late), late_change=late[-1] - late[-2],
                risk=[(n, sum(c["risk"] == n for c in live)) for n in ("Low", "Medium", "High", "Not rated")], vendors=len(live),
                value=sum(r["quantity"] * (r["est_unit_price"] or 0) for r in reqs) + sum(p["order_value"] for p in pos), req_value=sum(r["quantity"] * (r["est_unit_price"] or 0) for r in reqs), po_value=sum(p["order_value"] for p in pos),
                spend=[("12 months", pair(12)), ("6 months", pair(6)), ("24 months", dict(type="bar", unit="money", height=262, rich=1, grad=1, labels=ks, series=[dict(name="Ordered value", data=val(ks))]))], total=now, change=change(now, was), average=sum(val(full)) / len(full), top=top, top_value=spend.get(top, 0),
                alerts={r["severity"]: r["n"] for r in db.q("SELECT severity, COUNT(*) AS n FROM alerts WHERE status='Open' GROUP BY severity")})


def val_of(d, keys): return [d.get(k, 0) for k in keys]


@bp.get("/dashboard/manager")
@need("manager")
def manager():
    db, T = get_db(), today(); daily_alerts(db)
    reqs = db.q("SELECT r.*, i.name AS item, i.unit, i.category_id, u.full_name AS who FROM requisitions r JOIN items i ON i.id=r.item_id LEFT JOIN users u ON u.id=r.created_by WHERE r.status='Submitted' ORDER BY r.id")
    pos = db.q(PO.replace("i.unit", "i.unit, i.category_id") + "p.status='Pending Approval' ORDER BY p.id")
    bud = insights.budgets(db); spent, budget = sum(b["spent"] for b in bud), sum(b["annual_budget"] or 0 for b in bud)
    cards = scoring.scorecards(db, g.s); risky = [c for c in cards if c["risk"] == "High" and c["vendor"]["status"] != "Inactive"]
    keys, ms = scoring.monthly(scoring.completed(db, since=iso(T - timedelta(days=370))), 12)
    k = dict(reqs=len(reqs), pos=len(pos), final=db.val("SELECT COUNT(*) FROM purchase_orders WHERE status='Pending Final Approval'"), spent=spent, budget=budget, used=100 * spent / budget if budget else None,
             overdue=db.val("SELECT COUNT(*) FROM purchase_orders WHERE " + OVERDUE, [iso(T)]), risky=len(risky), mismatch=db.val("SELECT COUNT(*) FROM invoices WHERE match_status='Mismatch' AND payment_status<>'Paid'"))
    return render_template("dashboard_manager.html", extra=manager_extra(db, cards, bud, reqs, pos), k=k, reqs=reqs[:6], pos=pos[:6], bud=bud, risky=risky[:6], alerts=open_alerts(db),
                           ontime=dict(type="line", unit="%", min=0, max=100, labels=keys, series=[dict(name="On-time delivery", data=[m["on_time"] for m in ms])]))


def _item_icon(name):
    """Map an item name to a clean inline vector illustration key."""
    s = (name or "").lower()
    if "sheet" in s or "plate" in s: return "sheet"
    if "bearing" in s or "gear" in s: return "bearing"
    if "laptop" in s or "computer" in s or "monitor" in s: return "laptop"
    if "cable" in s or "wire" in s: return "cable"
    if "box" in s or "carton" in s or "pack" in s: return "box"
    if "helmet" in s: return "helmet"
    if "tape" in s: return "tape"
    if "rod" in s or "bar" in s or "pipe" in s: return "rod"
    if "shoe" in s or "boot" in s: return "shoes"
    if "mcb" in s or "switch" in s or "breaker" in s: return "mcb"
    return "default"


def _rel_day(d):
    if d < 0: return f"{abs(d)} {'day' if d == -1 else 'days'} ago"
    if d == 0: return "Today"
    if d == 1: return "Tomorrow"
    return f"{d} days left"


def officer_extra(db, ready, rfqs, late, alerts):
    """Additional live database context powering the redesigned Officer Dashboard."""
    T = today()
    for f in rfqs:
        dl = (pdate(f["close_date"]) - T).days if f.get("close_date") else None
        f["days_left"] = dl
        f["close_note"] = _rel_day(dl) if dl is not None else ""
        f["urgent"] = dl is not None and dl <= 1
        f["done"] = f["invited"] > 0 and f["quotes"] >= f["invited"]
        f["icon"] = _item_icon(f.get("item"))

    for r in ready:
        r["icon"] = _item_icon(r.get("item"))

    max_late = max([(T - pdate(p["promised_date"])).days for p in late if p.get("promised_date")] or [1])
    for p in late:
        dl = max(0, (T - pdate(p["promised_date"])).days) if p.get("promised_date") else 0
        p["days_late"] = dl
        p["bar_pct"] = round(100 * dl / max(max_late, 1), 1)
        p["icon"] = _item_icon(p.get("item"))

    # Focus card ("Do this first")
    focus = None
    missing = [f for f in rfqs if f["invited"] > f["quotes"]]
    pick = missing[0] if missing else (rfqs[0] if rfqs else None)
    if pick:
        short = pick["item"].split(" 2 ")[0].split(" 4 ")[0]
        when = "closes today" if pick["days_left"] == 0 else ("closes tomorrow" if pick["days_left"] == 1 else (f"closes in {pick['days_left']} days" if pick["days_left"] and pick["days_left"] > 1 else "needs follow-up"))
        focus = dict(
            eyebrow="Do this first",
            title=f"{short} RFQ {when}",
            quotes=pick["quotes"],
            invited=pick["invited"],
            note=f"{pick['quotes']} of {pick['invited']} quotations are in",
            cta="Remind vendor" if pick["quotes"] < pick["invited"] else "Compare quotes",
            url=f"/rfqs/{pick['id']}",
        )
    elif late:
        p = late[0]
        focus = dict(
            eyebrow="Do this first",
            title=f"Follow up {p['code']} ({p['days_late']} days late)",
            quotes=0, invited=0,
            note=f"{p['vendor']} · {p['item']}",
            cta="Open order",
            url=f"/orders/{p['id']}",
        )
    elif ready:
        r = ready[0]
        focus = dict(
            eyebrow="Do this first",
            title=f"Create RFQ for {r['item']}",
            quotes=0, invited=0,
            note=f"{r['code']} · needed by {r['required_date']}",
            cta="Create RFQ",
            url=f"/rfqs/new/{r['id']}",
        )

    # 8-day RFQ closing calendar strip
    days = []
    for i in range(8):
        dt = T + timedelta(days=i)
        days.append(dict(dow=dt.strftime("%a"), dom=dt.day, iso=iso(dt), is_today=(i == 0)))
    gantt_bars = []
    for f in rfqs[:4]:
        dl = 0 if f["days_left"] is None else max(0, min(7, f["days_left"]))
        span_cols = dl + 1
        tone = "red" if (f["days_left"] is not None and f["days_left"] <= 1) else ("teal" if dl <= 4 else "green")
        label = f["item"].replace("Mild steel sheet 2 mm", "Steel sheet")
        gantt_bars.append(dict(
            id=f["id"], label=label, quotes=f["quotes"], invited=f["invited"],
            span_pct=round(100 * span_cols / 8, 2), tone=tone,
            url=f"/rfqs/{f['id']}",
        ))

    # Budgets (top 2 by % used)
    bud_rows = sorted([b for b in insights.budgets(db) if b.get("annual_budget")], key=lambda b: -(b.get("pct") or 0))[:2]

    # Alerts severity counts
    high_n = sum(a["severity"] == "High" for a in alerts)
    med_n = sum(a["severity"] == "Medium" for a in alerts)
    req_dates = [r["required_date"] for r in ready if r.get("required_date")]

    return dict(
        day=T.strftime("%A, ") + str(T.day) + T.strftime(" %B %Y"),
        focus=focus,
        quotes_in=sum(f["quotes"] for f in rfqs),
        quotes_invited=sum(f["invited"] for f in rfqs),
        ready_due=min(req_dates) if req_dates else None,
        gantt_days=days,
        gantt_range=f"{days[0]['dom']} {T.strftime('%b')} to {days[-1]['dom']} {(T + timedelta(days=7)).strftime('%b')}",
        gantt_bars=gantt_bars,
        top_budgets=bud_rows,
        alerts_high=high_n,
        alerts_med=med_n,
    )


@bp.get("/dashboard/officer")
@need("officer")
def officer():
    db, T = get_db(), iso(today()); daily_alerts(db); n = lambda w, a=(): db.val("SELECT COUNT(*) FROM purchase_orders WHERE " + w, a)
    ready = db.q("SELECT r.*, i.name AS item, i.unit FROM requisitions r JOIN items i ON i.id=r.item_id WHERE r.status='Approved' AND NOT EXISTS (SELECT 1 FROM rfqs f WHERE f.requisition_id=r.id AND f.status<>'Cancelled') ORDER BY r.required_date")
    rfqs = db.q("SELECT f.*, r.quantity, i.name AS item, i.unit, (SELECT COUNT(*) FROM rfq_vendors x WHERE x.rfq_id=f.id) AS invited, (SELECT COUNT(*) FROM quotations q WHERE q.rfq_id=f.id) AS quotes FROM rfqs f JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id WHERE f.status='Open' ORDER BY f.close_date")
    late = db.q(PO + "p." + OVERDUE.replace("promised", "p.promised") + " ORDER BY p.promised_date LIMIT 8", [T])
    alerts = open_alerts(db)
    k = dict(ready=len(ready), rfqs=len(rfqs), draft=n("status='Draft'"), place=n("status='Approved'"), overdue=n(OVERDUE, [T]), week=n("status IN ('Ordered','Partially Received') AND promised_date BETWEEN ? AND ?", [T, plus(7)]))
    return render_template("dashboard_officer.html", k=k, ready=ready[:6], rfqs=rfqs[:8], act=db.q(PO + "p.status IN ('Draft','Approved') ORDER BY p.id DESC LIMIT 8"), late=late, alerts=alerts, ox=officer_extra(db, ready[:6], rfqs[:8], late, alerts))


def inspector_extra(db, k, queue, recent, defects, coming, keys, ms):
    """Rich live-DB payload for the redesigned Inspector Dashboard."""
    T = today()
    lim = float(g.s.get("quality_fail_pct") or 5)
    done_n = k["done"] or 0
    failed_n = k["failed"] or 0
    pass_pct = round(100 * (done_n - failed_n) / done_n) if done_n else None
    fail_pct = (100 - pass_pct) if pass_pct is not None else 0

    # Monthly rejection series for dual-color threshold chart
    monthly = []
    for ym, m in zip(keys, ms):
        dt = pdate(ym + "-01")
        monthly.append(dict(
            label=dt.strftime("%b") if dt else ym,
            full=dt.strftime("%b %Y") if dt else ym,
            val=round(float(m["reject"]), 2) if m["reject"] is not None else None,
        ))

    # Deliveries waiting timeline (oldest receipt -> Today)
    q_days = []
    q_rows = []
    if queue:
        earliest = pdate(queue[0]["receipt_date"])
        span = max(1, (T - earliest).days)
        start_dt = earliest if span <= 40 else (T - timedelta(days=40))
        eff_span = max(1, (T - start_dt).days)
        # 5 evenly spaced date ticks + Today
        step = max(1, eff_span // 5)
        tick_dates = []
        d_cur = start_dt
        while d_cur < T and len(tick_dates) < 5:
            tick_dates.append(d_cur)
            d_cur = d_cur + timedelta(days=step)
        for td in tick_dates:
            q_days.append(dict(label=td.strftime("%d %b"), is_today=False))
        q_days.append(dict(label="Today", is_today=True))

        for r in queue:
            rd = pdate(r["receipt_date"])
            dw = max(0, (T - rd).days)
            tone = "red" if dw > 30 else ("amber" if dw >= 10 else "green")
            left_pct = round(100 * max(0, (rd - start_dt).days) / (eff_span + 1.2), 2)
            end_pct = round(100 * (eff_span + 0.35) / (eff_span + 1.2), 2)
            width_pct = round(max(4.5, end_pct - left_pct), 2)
            q_rows.append(dict(
                id=r["id"], code=r["code"], vendor=r["vendor"], item=r["item"],
                received=r["received"], unit=r["unit"] or "", receipt_date=r["receipt_date"],
                days_wait=dw, wait_text=f"{dw} {'day' if dw == 1 else 'days'}",
                tone=tone, left_pct=left_pct, width_pct=width_pct,
                inside_label=width_pct >= 24,
            ))

    # Defects concentric radial arcs (top 5)
    palette = ["#0a5b42", "#16805c", "#2ca57a", "#78cda9", "#ebb248"]
    def_tot = sum(d["n"] for d in defects) or 0
    def_max = max([d["n"] for d in defects] or [1])
    def_rows = []
    for i, d in enumerate(defects[:5]):
        def_rows.append(dict(
            name=d["name"],
            n=d["n"],
            pct=round(100 * d["n"] / def_tot) if def_tot else 0,
            arc=round(100 * d["n"] / def_max, 1),
            color=palette[i % len(palette)],
        ))

    # Recent inspections + scatter data
    rec_rows = []
    scatter = []
    for n in recent:
        qty = float(n["inspected_qty"] or 0)
        rej = float(n["rejected_qty"] or 0)
        rate = round(100 * rej / qty, 1) if qty else 0.0
        dt = pdate(n["inspection_date"])
        rec_rows.append(dict(
            po_id=n["po_id"], code=n["code"], vendor=n["vendor"], item=n["item"],
            date_short=dt.strftime("%d %b") if dt else n["inspection_date"],
            rej=rej, qty=qty, rate=rate, result=n["result"],
        ))
        if qty > 0:
            scatter.append(dict(item=n["item"], code=n["code"], qty=qty, rate=rate, result=n["result"]))
    rec_passed = sum(x["result"] == "Pass" for x in rec_rows)
    rec_failed = sum(x["result"] == "Fail" for x in rec_rows)

    # Next expected deliveries grouped by date
    groups = []
    by_date = {}
    for p in coming:
        by_date.setdefault(p["promised_date"], []).append(p)
    for d_iso, items in sorted(by_date.items()):
        dt = pdate(d_iso)
        diff = (dt - T).days if dt else 0
        rel = "Today" if diff == 0 else ("Tomorrow" if diff == 1 else f"In {diff} days")
        groups.append(dict(
            day_num=str(dt.day) if dt else "",
            mon=dt.strftime("%b") if dt else d_iso,
            rel=rel,
            orders=items,
            span=len(items),
        ))

    return dict(
        day=f"{T.day} {T.strftime('%b %Y')}",
        limit_pct=lim,
        pass_pct=pass_pct,
        fail_pct=fail_pct,
        monthly=monthly,
        queue_days=q_days,
        queue_rows=q_rows,
        defects_total=def_tot,
        defects_rows=def_rows,
        recent_rows=rec_rows,
        recent_passed=rec_passed,
        recent_failed=rec_failed,
        scatter=scatter,
        coming_groups=groups,
    )


@bp.get("/dashboard/inspector")
@need("inspector")
def inspector():
    db, T, M = get_db(), iso(today()), plus(-30); daily_alerts(db)
    done = db.one("SELECT COUNT(*) AS n, SUM(CASE WHEN result='Fail' THEN 1 ELSE 0 END) AS failed, SUM(inspected_qty) AS qty, SUM(rejected_qty) AS rej FROM inspections WHERE inspection_date>=?", [M])
    k = dict(waiting=db.val("SELECT COUNT(*) " + WAITING), oldest=db.val("SELECT MIN(r.receipt_date) " + WAITING), done=done["n"], failed=done["failed"] or 0, reject=100 * (done["rej"] or 0) / done["qty"] if done["qty"] else None,
             week=db.val("SELECT COUNT(*) FROM purchase_orders WHERE status IN ('Ordered','Partially Received') AND promised_date BETWEEN ? AND ?", [T, plus(7)]))
    keys, ms = scoring.monthly(scoring.completed(db, since=plus(-370)), 12)
    queue = db.q("SELECT r.receipt_date, r.quantity AS received, p.id, p.code, v.name AS vendor, i.name AS item, i.unit " + WAITING + " ORDER BY r.receipt_date, r.id LIMIT 10")
    recent = db.q("SELECT n.*, p.code, v.name AS vendor, i.name AS item FROM inspections n JOIN purchase_orders p ON p.id=n.po_id JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id ORDER BY n.inspection_date DESC, n.id DESC LIMIT 8")
    defects = db.q("SELECT defect_type AS name, COUNT(*) AS n, SUM(rejected_qty) AS qty FROM inspections WHERE rejected_qty>0 AND defect_type<>'' AND inspection_date>=? GROUP BY defect_type ORDER BY 2 DESC", [plus(-90)])
    coming = db.q(PO + "p.status IN ('Ordered','Partially Received') AND p.promised_date>=? ORDER BY p.promised_date, p.id LIMIT 6", [T])
    return render_template("dashboard_inspector.html", k=k, queue=queue, recent=recent, defects=defects, coming=coming,
                           ix=inspector_extra(db, k, queue, recent, defects, coming, keys, ms),
                           rej=dict(type="line", unit="%", min=0, labels=keys, series=[dict(name="Rejected quantity", data=[m["reject"] for m in ms])]))
