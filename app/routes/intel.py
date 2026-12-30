"""Evaluation, trends, predictions, comparison, analytics, forecast, review flags, model monitoring."""
import json
from datetime import timedelta
from flask import Blueprint, render_template, request, redirect, g, flash
from ..db import get_db
from ..util import today, iso, pdate, plus
from ..web import *
from ..web import need, Bad
from ..services import scoring, ml, insights, recommend

bp = Blueprint("intel", __name__)
cats = lambda db: db.q("SELECT * FROM categories ORDER BY name")
vends = lambda db: db.q("SELECT id, name, status FROM vendors ORDER BY name")


@bp.get("/evaluation")
def evaluation():
    db, c, r = get_db(), request.args.get("category", type=int), request.args.get("risk", "")
    rows = [x for x in scoring.scorecards(db, g.s, c) if not r or x["risk"] == r]
    return render_template("evaluation.html", rows=rows, cats=cats(db), cat=c, risk=r, comps=scoring.COMPONENTS)


@bp.get("/trends")
def trends():
    db = get_db(); v, c = request.args.get("vendor", type=int), request.args.get("category", type=int)
    fr, to, q = request.args.get("from") or plus(-730), request.args.get("to") or iso(today()), request.args.get("by", "quarter") == "quarter"
    rows = scoring.completed(db, fr, to, v, c); keys, ms = scoring.monthly(rows, 60, q)
    L = lambda n, k, u, **x: dict(type="line", unit=u, labels=keys, series=[dict(name=n, data=[m[k] for m in ms])], **x)
    tr = [(x["vendor"], x["trend"]) for x in scoring.scorecards(db, g.s, c) if (not v or x["vendor"]["id"] == v)]
    order = {"Deteriorating": 0, "Mixed": 1, "Improving": 2, "Stable": 3}
    return render_template("trends.html", v=v, c=c, fr=fr, to=to, q=q, n=len(rows), charts=[("Average delay", L("Average delay", "avg_delay", " days")), ("On-time delivery", L("On time", "on_time", "%", min=0, max=100)), ("Rejection rate", L("Rejected", "reject", "%", min=0)), ("Return rate", L("Returned", "returned", "%", min=0))],
                           tr=sorted(tr, key=lambda x: order.get(x[1]["label"], 4)), vendors=vends(db), cats=cats(db))


@bp.get("/predict")
def predict():
    db, a, res, err = get_db(), request.args, None, None
    items = db.q("SELECT i.*, c.name AS cat FROM items i JOIN categories c ON c.id=i.category_id ORDER BY c.name, i.name")
    if a.get("vendor"):
        try:
            v = db.one("SELECT * FROM vendors WHERE id=?", [a.get("vendor", type=int)]); it = next((i for i in items if i["id"] == a.get("item", type=int)), None)
            qty, price, lead = a.get("quantity", type=float), a.get("price", type=float), a.get("lead", type=int)
            if not v or not it or not qty or not price or not lead or min(qty, price, lead) <= 0 or lead > 730 or max(qty, price) > 1e9: raise Bad("Fill in every field with a value above zero (lead time up to 730 days).")
            o = dict(vendor_id=v["id"], item_id=it["id"], category_id=it["category_id"], quantity=qty, unit_price=price, lead=lead)
            p = ml.predict(db, models(), [o], g.s)[0]; T = today()
            res = dict(p=p, v=v, it=it, promised=iso(T + timedelta(days=lead)), expected=iso(T + timedelta(days=lead + round(p["delay"]))), lo=iso(T + timedelta(days=lead + round(p["low"]))) if p["low"] is not None else None, hi=iso(T + timedelta(days=lead + round(p["high"]))) if p["high"] is not None else None, ex={})
            names = {c["id"]: c["name"] for c in cats(db)}
            for k in ("delay", "quality"):
                e = ml.explain(db, models(), p["features"], k)
                if e:
                    for i in e["items"]: i["shown"] = names.get(int(i["value"]), "?") if i["key"] == "category" else _fmt(i["key"], i["value"])
                    res["ex"][k] = dict(e, chart=dict(type="contrib", unit=" days" if k == "delay" else " pts", labels=[f"{i['feature']}: {i['shown']}" for i in e["items"][:7]], series=[dict(name="Effect", data=[i["effect"] for i in e["items"][:7]])]))
            hold = [x for x in ml.predict(db, models(), [dict(o, vendor_id=x["id"]) for x in db.q("SELECT v.id FROM vendors v JOIN vendor_categories y ON y.vendor_id=v.id WHERE y.category_id=? AND v.status='Active' AND v.id<>?", [it["category_id"], v["id"]])], g.s)]
            others = db.q("SELECT v.id, v.name FROM vendors v JOIN vendor_categories y ON y.vendor_id=v.id WHERE y.category_id=? AND v.status='Active' AND v.id<>?", [it["category_id"], v["id"]])
            res["alt"] = sorted([dict(name=x["name"], id=x["id"], p=y) for x, y in zip(others, hold)], key=lambda x: x["p"]["delay"])[:5]
        except Bad as e: err = str(e)
    act = {r["model_type"]: dict(r, m=json.loads(r["metrics_json"])) for r in db.q("SELECT * FROM model_versions WHERE active=1")}
    return render_template("predict.html", res=res, err=err, a=a, vendors=vends(db), items=items, act=act)


def _fmt(k, v):
    from ..util import money, num
    import calendar
    if k == "order_value": return money(v)
    if k == "month": return calendar.month_abbr[int(v)]
    if k in ("hist_ontime", "hist_fail"): return f"{100 * v:.0f}%"
    if k in ("quantity_ratio", "price_ratio"): return f"{v:.2f}x usual"
    if k in ("lead_time", "hist_delay", "recent_delay"): return f"{num(v)} days"
    return num(v)


@bp.get("/recommendations")
def recommendations():
    db, out = get_db(), []
    for f in db.q("SELECT f.*, i.name AS item, i.unit, r.quantity FROM rfqs f JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id WHERE f.status IN ('Open','Closed') ORDER BY f.close_date LIMIT 20"):
        qs = recommend.rank(db, models(), f["id"], g.s); out.append((f, qs, recommend.tradeoffs(qs) if qs else []))
    return render_template("recommendations.html", rows=out, parts=recommend.PARTS)


@bp.get("/compare")
def compare():
    db = get_db(); ids = list(dict.fromkeys(request.args.getlist("v", type=int)))[:4]; rid = request.args.get("rfq", type=int)
    cards = {c["vendor"]["id"]: c for c in scoring.scorecards(db, g.s)}
    qs = {q["vendor_id"]: q for q in recommend.rank(db, models(), rid, g.s)} if rid else {}
    if rid and not ids: ids = [k for k in qs][:4]
    sel = [cards[i] for i in ids if i in cards]; diff = []
    if len(sel) > 1:
        for k, n in scoring.COMPONENTS:
            h = [(c["c"][k], c["vendor"]["name"]) for c in sel if c["c"][k] is not None]
            if len(h) > 1 and max(h)[0] - min(h)[0] >= 10: diff.append(f"{n}: {max(h)[1]} leads with {max(h)[0]:.0f}, {min(h)[1]} has {min(h)[0]:.0f}.")
    return render_template("compare.html", sel=sel, ids=ids, rid=rid, qs=qs, diff=diff, comps=scoring.COMPONENTS, vendors=vends(db), rfqs=db.q("SELECT f.id, f.code, i.name AS item FROM rfqs f JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id WHERE f.status IN ('Open','Closed') ORDER BY f.id DESC"),
                           chart=dict(type="gbar", unit="", min=0, max=100, labels=[n for _, n in scoring.COMPONENTS], series=[dict(name=c["vendor"]["name"], data=[c["c"][k] for k, _ in scoring.COMPONENTS]) for c in sel]))


@bp.get("/analytics")
def analytics():
    db = get_db(); f = {k: request.args.get(k, "") for k in ("vendor", "category", "status")}; f["from"] = request.args.get("from") or plus(-365); f["to"] = request.args.get("to") or iso(today())
    c, a = ["p.order_date>=?", "p.order_date<=?"], [f["from"], f["to"]]
    if f["status"]: c.append("p.status=?"); a.append(f["status"])
    else: c.append("p.status<>'Cancelled'")
    if f["vendor"].isdigit(): c.append("p.vendor_id=?"); a.append(int(f["vendor"]))
    if f["category"].isdigit(): c.append("i.category_id=?"); a.append(int(f["category"]))
    J = " FROM purchase_orders p JOIN items i ON i.id=p.item_id JOIN vendors v ON v.id=p.vendor_id JOIN categories c ON c.id=i.category_id WHERE " + " AND ".join(c)
    grp = lambda col: db.q(f"SELECT {col} AS k, SUM(p.order_value) AS v, COUNT(*) AS n{J} GROUP BY {col} ORDER BY v DESC", a)
    bv, bc = grp("v.name"), grp("c.name"); bm = sorted(grp("substr(p.order_date,1,7)"), key=lambda r: r["k"])
    done = {r["id"] for r in db.q("SELECT p.id" + J, a)}; m = scoring.summarise([r for r in scoring.completed(db) if r["id"] in done])
    H = lambda rows, k, u: dict(type="hbar", unit=u, labels=[r["k"] for r in rows[:10]], series=[dict(name="Value" if k == "v" else "Orders", data=[r[k] for r in rows[:10]])])
    return render_template("analytics.html", f=f, stats=m, total=sum(r["v"] for r in bv), n=sum(r["n"] for r in bv), charts=[("Spend by month", dict(type="bar", unit="money", labels=[r["k"] for r in bm], series=[dict(name="Order value", data=[r["v"] for r in bm])])), ("Spend by category", H(bc, "v", "money")), ("Spend by vendor (top 10)", H(bv, "v", "money")), ("Orders by vendor (top 10)", H(sorted(bv, key=lambda r: -r["n"]), "n", ""))],
                           conc=insights.concentration(db), vendors=vends(db), cats=cats(db))


@bp.get("/forecast")
def forecast():
    db = get_db(); c = request.args.get("category", type=int); f = insights.forecast(db, c); ch = None
    if f:
        n, k = len(f["values"]), len(f["future"])
        ch = dict(type="line", unit="money", min=0, labels=f["months"] + [x["month"] for x in f["future"]], series=[dict(name="Actual", data=f["values"] + [None] * k), dict(name="Forecast", dash=True, data=[None] * (n - 1) + [f["values"][-1]] + [x["value"] for x in f["future"]])],
                  band=dict(lo=[None] * (n - 1) + [f["values"][-1]] + [x["low"] for x in f["future"]], hi=[None] * (n - 1) + [f["values"][-1]] + [x["high"] for x in f["future"]]))
    return render_template("forecast.html", f=f, chart=ch, cats=cats(db), c=c)


@bp.get("/flags")
def flags(): return render_template("flags.html", rows=insights.review_flags(get_db()))


@bp.get("/models")
def monitoring():
    db = get_db(); vs = [dict(r, m=json.loads(r["metrics_json"])) for r in db.q("SELECT * FROM model_versions ORDER BY id DESC LIMIT 40")]; out = {}
    for k in ("delay", "quality"):
        a = next((v for v in vs if v["model_type"] == k and v["active"]), None)
        if not a: continue
        m = a["m"]; bm = m["by_month"]; imp = sorted(m["importance"].items(), key=lambda x: -x[1])[:8]
        a["ok"] = ml.load(db, models(), k) is not None
        a["chart"] = dict(type="line", unit=" days" if k == "delay" else "%", min=0, labels=[x["month"] for x in bm], series=[dict(name="Model error (MAE)" if k == "delay" else "Predicted risk", data=[x["model"] for x in bm]), dict(name="Baseline error (MAE)" if k == "delay" else "Actual failure rate", data=[x["baseline"] for x in bm])])
        a["imp"] = dict(type="hbar", unit=" days" if k == "delay" else "", labels=[i for i, _ in imp], series=[dict(name="Loss when shuffled", data=[max(0, x) for _, x in imp])])
        if k == "delay": a["sc"] = dict(type="scatter", unit=" days", points=m["scatter"], xlabel="Predicted delay", ylabel="Actual delay")
        out[k] = a
    live = db.q("SELECT p.code, p.id, p.actual_date, p.promised_date, r.* , p.id AS pid FROM predictions r JOIN purchase_orders p ON p.id=r.po_id WHERE p.status='Completed' AND p.actual_date IS NOT NULL ORDER BY p.actual_date DESC LIMIT 200")
    for r in live: r["actual"] = (pdate(r["actual_date"]) - pdate(r["promised_date"])).days
    return render_template("models.html", vs=vs, act=out, dq=ml.data_quality(db), live=live, live_mae=sum(abs(r["actual"] - r["predicted_delay"]) for r in live) / len(live) if live else None, waiting=db.val("SELECT COUNT(*) FROM predictions r JOIN purchase_orders p ON p.id=r.po_id WHERE p.status IN ('Ordered','Partially Received')"))


@bp.post("/models/train")
@need("admin", "manager")
def retrain():
    for k in ("delay", "quality"):
        ok, msg = ml.train(get_db(), models(), k); flash(msg, "success" if ok else "warning")
    log("Models retrained", "model"); get_db().commit(); return redirect("/models")


@bp.post("/models/<int:id>/activate")
@need("admin", "manager")
def activate(id):
    db = get_db(); r = get_or_404("SELECT * FROM model_versions WHERE id=?", [id]); db.x("UPDATE model_versions SET active=0 WHERE model_type=?", [r["model_type"]]); db.update("model_versions", id, active=1); log("Model version activated", "model", id, r["version"]); db.commit(); flash(f"{r['version']} is now in use.", "success"); return redirect("/models")
