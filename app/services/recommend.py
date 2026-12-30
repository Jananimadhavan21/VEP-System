"""Ranks the quotations of one RFQ. It is a transparent weighted score; staff make the final choice."""
from datetime import timedelta
from ..util import today, iso, pdate, money, show_date
from . import ml, scoring

PARTS = [("price", "Quoted price"), ("quality", "Past quality"), ("delivery", "Past on-time delivery"), ("delay_risk", "Predicted delay"), ("quality_risk", "Predicted quality risk"), ("payment", "Payment terms")]


def quotes(db, rfq_id):
    return db.q("""SELECT q.*, v.name AS vendor, v.code AS vendor_code, v.status AS vendor_status, r.quantity, r.item_id, r.required_date, r.est_unit_price, i.category_id, i.name AS item, i.unit
        FROM quotations q JOIN vendors v ON v.id=q.vendor_id JOIN rfqs f ON f.id=q.rfq_id JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id
        WHERE q.rfq_id=? ORDER BY q.unit_price""", [rfq_id])


def rank(db, folder, rfq_id, s=None):
    s = s or db.settings()
    qs = quotes(db, rfq_id)
    if not qs: return []
    cards = {c["vendor"]["id"]: c for c in scoring.scorecards(db, s)}
    regs = {(r["vendor_id"], r["category_id"]) for r in db.q("SELECT vendor_id, category_id FROM vendor_categories")}
    preds = ml.predict(db, folder, [dict(vendor_id=q["vendor_id"], item_id=q["item_id"], category_id=q["category_id"], quantity=q["quantity"], unit_price=q["unit_price"], lead=q["lead_time_days"]) for q in qs], s)
    T = iso(today())
    for q, p in zip(qs, preds):
        c = cards[q["vendor_id"]]
        q.update(pred=p, card=c, total=q["unit_price"] * q["quantity"], fail=[], warn=[])
        if q["vendor_status"] != "Active": q["fail"].append(f"Vendor status is {q['vendor_status']}")
        if c["expired"]: q["fail"].append("Mandatory document expired: " + ", ".join(c["expired"]))
        if (q["vendor_id"], q["category_id"]) not in regs: q["fail"].append("Vendor is not registered for this category")
        if q["spec_match"] == "No": q["fail"].append("Does not meet the specification")
        if q["valid_until"] and q["valid_until"] < T: q["fail"].append("Quotation has expired")
        if q["spec_match"] == "Partial": q["warn"].append("Meets the specification only partly")
        promised = today() + timedelta(days=q["lead_time_days"])
        q["promised"], q["expected"] = iso(promised), iso(promised + timedelta(days=round(p["delay"])))
        need = pdate(q["required_date"])
        if need and promised > need: q["warn"].append(f"Promised date is {(promised - need).days} day(s) after the required date")
        elif need and q["expected"] > iso(need): q["warn"].append(f"Predicted to arrive after the required date ({show_date(q['expected'])})")
        if p["history"] < 5: q["warn"].append(f"Only {p['history']} past orders, so history-based scores are weak")
        q["eligible"] = not q["fail"]
    pool = [q for q in qs if q["eligible"]] or qs
    low = min(q["unit_price"] for q in pool)
    w = {k: float(s["r_" + k]) for k, _ in PARTS}
    for q in qs:
        p, c = q["pred"], q["card"]["c"]
        q["parts"] = dict(price=min(100, 100 * low / q["unit_price"]), quality=50 if c["quality"] is None else c["quality"], delivery=50 if c["delivery"] is None else c["delivery"],
                          delay_risk=max(0, min(100, 100 - 10 * max(0, p["delay"]))), quality_risk=50 if p["q"] is None else 100 - p["q"], payment=min(60, q["payment_days"] or 0) / 60 * 100)
        q["score"] = sum(w[k] * q["parts"][k] for k in w) / (sum(w.values()) or 1)
    qs.sort(key=lambda q: (not q["eligible"], -q["score"]))
    n = 0
    for q in qs:
        n += q["eligible"]; q["rank"] = n if q["eligible"] else None
    return qs


def tradeoffs(qs):
    ok = [q for q in qs if q["eligible"]]
    if not ok: return ["No quotation passes the eligibility checks. Fix the listed problems or invite more vendors."]
    top, cheap = ok[0], min(ok, key=lambda q: q["unit_price"])
    out = []
    if top is not cheap:
        out.append(f"{cheap['vendor']} is cheaper by {money(top['total'] - cheap['total'])}, but {top['vendor']} scores higher overall. "
                   f"Predicted delay: {cheap['pred']['delay']:+.1f} days for {cheap['vendor']}, {top['pred']['delay']:+.1f} days for {top['vendor']}.")
        if top["pred"]["q"] is not None:
            out.append(f"Quality-issue risk: {cheap['pred']['q']:.0f}% for {cheap['vendor']}, {top['pred']['q']:.0f}% for {top['vendor']}.")
    else:
        out.append(f"{top['vendor']} has the lowest eligible price and also the highest overall score.")
    if len(ok) > 1 and ok[0]["score"] - ok[1]["score"] < 2:
        out.append(f"The first two scores are only {ok[0]['score'] - ok[1]['score']:.1f} points apart, so treat {ok[0]['vendor']} and {ok[1]['vendor']} as nearly equal.")
    return out
