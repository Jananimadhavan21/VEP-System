"""Creates SYNTHETIC sample data so that every screen can be demonstrated.
Every company, person and number below is invented. Do not present it as real procurement data."""
from datetime import timedelta
import numpy as np
from werkzeug.security import generate_password_hash
from .util import today, iso, now, audit

DEMO_USERS = [("admin", "Asha Raman", "admin", "Admin@123"), ("manager", "Karthik Selvan", "manager", "Manager@123"),
              ("officer", "Divya Prakash", "officer", "Officer@123"), ("inspector", "Imran Basha", "inspector", "Inspect@123")]
VENDOR_LOGIN = ("vendor", "Vendor@123")

CATS = {
    "Raw Materials": (1.6, [("Mild steel sheet 2 mm", "kg", 68), ("Aluminium rod 12 mm", "kg", 235), ("Copper strip 25 mm", "kg", 790)]),
    "Electrical": (1.0, [("Copper cable 4 sq mm", "m", 62), ("MCB 32 A", "pcs", 210), ("LED panel light 40 W", "pcs", 880)]),
    "Mechanical Parts": (1.3, [("Ball bearing 6205", "pcs", 145), ("Hydraulic seal kit", "set", 960), ("V-belt B52", "pcs", 310)]),
    "Packaging": (0.3, [("Corrugated box 18x12", "pcs", 34), ("Stretch film roll", "roll", 420), ("BOPP tape 48 mm", "roll", 46)]),
    "Safety Equipment": (0.6, [("Safety helmet", "pcs", 185), ("Nitrile gloves pair", "pair", 38), ("Safety shoes", "pair", 940)]),
    "IT Equipment": (2.0, [("Office laptop", "pcs", 48500), ("Network switch 24 port", "pcs", 14200), ("Laser printer", "pcs", 16800)]),
    "Chemicals": (1.4, [("Industrial solvent", "litre", 128), ("Cutting oil", "litre", 215), ("Epoxy resin", "kg", 340)]),
    "Office Supplies": (0.2, [("A4 paper ream", "ream", 265), ("Whiteboard marker box", "box", 180), ("Office chair", "pcs", 4600)]),
}
NAMES = ["Kaveri Metals", "Vaigai Industrial Supply", "Sangam Alloys", "Nilgiri Electricals", "Palar Power Products", "Marutham Engineering",
         "Thamarai Components", "Kurinji Bearings", "Mullai Packaging", "Neithal Traders", "Pothigai Safety Gear", "Amaravathi Protective Wear",
         "Bhavani Technologies", "Noyyal Systems", "Tamirabarani Infotech", "Ponni Chemicals", "Cauvery Delta Resins", "Agni Solvents",
         "Sirpi Office World", "Ezhil Stationers", "Vetri Multi Supplies", "Arul Wholesale Mart"]
CONTACTS = ["Ravi Kumar", "Meena Sundar", "Joseph Raj", "Lakshmi Narayan", "Fathima Beevi", "Suresh Babu", "Anitha Mohan", "Prakash Iyer"]
CITIES = ["Chennai", "Coimbatore", "Madurai", "Tiruchirappalli", "Salem", "Tiruppur", "Erode", "Hosur"]
DEFECTS = ["Dimension out of tolerance", "Surface damage", "Wrong specification", "Packing damage", "Functional failure"]


def create_users(db, users, vendor_id=None):
    have = {r["username"] for r in db.q("SELECT username FROM users")}
    for u, n, r, p in users:
        if u not in have: db.insert("users", username=u, full_name=n, email=f"{u}@example.com", role=r, password_hash=generate_password_hash(p), created_at=now(), active=1)
    if vendor_id and VENDOR_LOGIN[0] not in have:
        db.insert("users", username=VENDOR_LOGIN[0], full_name="Vendor portal user", email="vendor@example.com", role="vendor", vendor_id=vendor_id,
                  password_hash=generate_password_hash(VENDOR_LOGIN[1]), created_at=now(), active=1)


def seed(db, n_orders=1350):
    rng = np.random.default_rng(2026)
    T = today()
    start = T - timedelta(days=910)
    cats = {n: db.insert("categories", name=n, annual_budget=0) for n in CATS}
    items = []
    for c, (_, its) in CATS.items():
        for n, u, p in its:
            items.append(dict(id=db.insert("items", name=n, category_id=cats[c], unit=u, specification="Standard grade, supplier test certificate required"),
                              cat=c, price=p))
    cnames = list(CATS)
    vend = []
    for i, n in enumerate(NAMES):
        mine = {cnames[[0, 0, 0, 1, 1, 2, 2, 2, 3, 3, 4, 4, 5, 5, 5, 6, 6, 6, 7, 7, 0, 3][i]]} | set(rng.choice(cnames, 2, replace=False))
        if i >= 20: mine |= set(rng.choice(cnames, 3, replace=False))
        status = "Under Review" if i == 9 else "Inactive" if i == 17 else "Active"
        vid = db.insert("vendors", code=f"V{i + 1:03d}", name=n, contact_person=CONTACTS[i % 8], phone=f"+91 00000 {10000 + i * 137}",
                        email=f"sales@{n.split()[0].lower()}.example.com", address=f"{12 + i}, Industrial Estate", city=CITIES[i % 8], tax_no=f"SAMPLE-GST-{i + 1:03d}",
                        status=status, notes="Synthetic sample vendor", created_at=iso(start) + " 09:00:00")
        for c in mine: db.insert("vendor_categories", vendor_id=vid, category_id=cats[c])
        for j, (dt, mand) in enumerate([("GST registration", 1), ("ISO 9001 certificate", 0), ("Trade licence", 1)]):
            left = int(rng.integers(120, 700))
            if (i, j) == (3, 2): left = 12
            if (i, j) == (6, 1): left = 24
            if (i, j) == (18, 2): left = -9
            db.insert("vendor_documents", vendor_id=vid, doc_type=dt, reference_no=f"DOC-{i + 1:03d}-{j + 1}", issue_date=iso(T - timedelta(days=730 - left)),
                      expiry_date=iso(T + timedelta(days=left)), mandatory=mand)
        if i % 3 == 0:
            db.insert("contracts", vendor_id=vid, title="Annual rate contract", reference_no=f"RC-{i + 1:03d}", start_date=iso(T - timedelta(days=300 - i)),
                      end_date=iso(T + timedelta(days=65 + i * 9 if i else 21)), contract_value=float(rng.integers(5, 40)) * 1e5)
        drift = {4: 3.2, 11: 2.4, 1: -2.6}.get(i, 0)
        vend.append(dict(id=vid, cats=mine, status=status, delay=float(rng.choice([-1.0, 0.2, 1.5, 3.2, 5.0], p=[.22, .28, .24, .16, .10])),
                         noise=float(rng.uniform(1.0, 2.6)), defect=float(rng.normal(-2.7, .75)), price=float(rng.normal(1, .06)), drift=drift, open=[]))
    create_users(db, DEMO_USERS, vend[0]["id"])

    days = np.sort(rng.integers(0, 906, n_orders))
    pos, recs, insp, invs, reqs, rfqs, rfqv, quotes = [], [], [], [], [], [], [], []
    seq, rid, qid, poid, rcid = {}, 0, 0, 0, 0

    def quote_rows(rfq, it, est, on, winner=None, wprice=None, wlead=None, state="Not selected"):
        nonlocal qid
        cand = [v for v in vend if it["cat"] in v["cats"] and v["status"] != "Inactive"]
        rng.shuffle(cand)
        cand = cand[:int(rng.integers(3, 6))]
        if winner and winner not in cand: cand[0] = winner
        won = None
        for v in cand:
            qid += 1
            w = v is winner
            if w: won = qid
            pr = wprice if w else round(est * v["price"] * float(rng.normal(1, .05)), 2)
            rfqv.append((rfq, v["id"]))
            quotes.append((qid, rfq, v["id"], pr, wlead if w else int(rng.integers(6, 34)), int(rng.choice([0, 15, 30, 45, 60])), int(rng.choice([0, 6, 12, 24])),
                           "Yes" if w or rng.random() > .12 else "Partial", iso(on + timedelta(days=45)), iso(on) + " 11:00:00", "Selected" if w else state))
        return won

    for d in days:
        od = start + timedelta(days=int(d))
        it = items[int(rng.integers(len(items)))]
        c = [v for v in vend if it["cat"] in v["cats"]]
        c = [v for v in c if v["status"] != "Inactive" or d < 700]
        v = c[int(rng.integers(len(c)))]
        v["open"] = [e for e in v["open"] if e > od]
        load = len(v["open"])
        size = float(rng.lognormal(0, .8))
        qty = max(1, round(size * min(60000, 9000 + it["price"] * 40) / it["price"] * 4)) if it["price"] < 5000 else max(1, round(size * 5))
        infl = 1 + .05 * d / 365
        up = round(it["price"] * infl * v["price"] * float(rng.normal(1, .04)) * (1.32 if rng.random() < .006 else 1), 2)
        lead = int(rng.integers(6, 34))
        festive = 0.8 if od.month in (10, 11) else 0
        late = max(0, (d - 600) / 300) * v["drift"]
        delay = v["delay"] + late + .75 * load + 1.1 * np.log1p(size) + max(0, 12 - lead) * .33 + festive + CATS[it["cat"]][0] * .5 - 4.7 + rng.normal(0, v["noise"])
        if rng.random() < .04: delay += rng.gamma(2, 4)
        delay = int(round(max(delay, -min(5, lead - 2))))
        promised = od + timedelta(days=lead)
        actual = promised + timedelta(days=delay)
        v["open"].append(actual)
        poid += 1
        seq[od.year] = seq.get(od.year, 0) + 1
        cancelled = rng.random() < .025
        rq = won = None
        if rng.random() < .33:
            rid += 1; rq = rid
            iss = od - timedelta(days=9)
            reqs.append((rid, f"PR-{iss.year}-H{rid:04d}", it["id"], "Standard grade", qty, iso(promised), round(it["price"] * infl, 2), "Approved", 3, iso(iss - timedelta(days=2)) + " 10:00:00", 2, iso(iss) + " 10:00:00"))
            rfqs.append((rid, f"RFQ-{iss.year}-H{rid:04d}", rid, iso(iss), iso(od - timedelta(days=2)), "Awarded", 3))
            won = quote_rows(rid, it, it["price"] * infl, od - timedelta(days=4), v, up, lead)
        got = qty if rng.random() > .05 else max(1, round(qty * float(rng.uniform(.75, .97))))
        val = round(qty * up, 2)
        done = actual <= T - timedelta(days=2) and not cancelled
        status, rq_qty, ad = ("Completed", got, iso(actual)) if done else ("Cancelled", 0, None) if cancelled else ("Ordered", 0, None)
        if status == "Ordered" and rng.random() < .3 and qty > 3 and (T - od).days > 4:
            status, rq_qty = "Partially Received", max(1, qty // 2)
        pos.append((poid, f"PO-{od.year}-{seq[od.year]:04d}", v["id"], it["id"], rq, won, qty, up, val, int(rng.choice([15, 30, 45])), iso(od), iso(promised), ad, rq_qty,
                    status, 3, iso(od) + " 10:00:00", 2 if val > 1e5 else None, iso(od) + " 12:00:00", 1 if val > 5e5 else None, "Selected after comparing quotations" if won else "Repeat order"))
        if rq_qty:
            rcid += 1
            rd = actual if done else min(T - timedelta(days=1), od + timedelta(days=4))
            recs.append((rcid, poid, iso(rd), rq_qty, f"DN-{poid:05d}", 4))
            p = 1 / (1 + np.exp(-(v["defect"] + .45 * np.log(size + .2) + max(0, 12 - lead) * .13 + late * .35 + CATS[it["cat"]][0] * .35 + .12 * load)))
            bad = rng.random() < p
            rej = round(rq_qty * float(rng.uniform(.06, .24))) if bad else round(rq_qty * float(rng.uniform(0, .025)))
            if bad: rej = max(1, rej)
            if done or rng.random() < .5:
                insp.append((poid, rcid, iso(rd + timedelta(days=1)), rq_qty, rej, rej if bad else 0, DEFECTS[int(rng.integers(5))] if rej else "", "Fail" if rej / rq_qty > .05 else "Pass", 4))
        if done:
            idt = actual + timedelta(days=2)
            age = (T - idt).days
            over = rng.random() < .02
            iq = got; ip = round(up * 1.06, 2) if over else up
            invs.append((poid, f"INV-{poid:05d}", iso(idt), iso(idt + timedelta(days=30)), iq, ip, round(iq * ip, 2), "Mismatch" if over else "Matched",
                         "Invoice unit price is higher than the PO price" if over else "PO, receipt and invoice agree",
                         "Paid" if age > (75 if over else 32) else "Unpaid", iso(idt + timedelta(days=28)) if age > (75 if over else 32) else None))
    # a deliberately repeated invoice, so the review-flag screen has something to find
    d0 = next(r for r in reversed(invs) if r[9] == "Unpaid")
    invs.append(d0)

    # live demo work: open RFQs, pending requisitions, pending PO approvals
    pick = {i["cat"]: i for i in items[::3]}
    for k, (cn, st) in enumerate([("Raw Materials", "Open"), ("Mechanical Parts", "Open"), ("IT Equipment", "Open"), ("Electrical", "Approved"), ("Packaging", "Submitted"), ("Safety Equipment", "Submitted")]):
        it = pick[cn]; rid += 1
        est = round(it["price"] * 1.12, 2); qty = 12 if cn == "IT Equipment" else round(260000 / est)
        reqs.append((rid, f"PR-{T.year}-{k + 1:04d}", it["id"], "Standard grade", qty, iso(T + timedelta(days=30)), est, "Approved" if st != "Submitted" else st, 3, now(), 2 if st != "Submitted" else None, now() if st != "Submitted" else None))
        if st == "Open":
            rfqs.append((rid, f"RFQ-{T.year}-{k + 1:04d}", rid, iso(T - timedelta(days=6)), iso(T + timedelta(days=k * 3 + 1)), "Open", 3))
            quote_rows(rid, it, est, T - timedelta(days=2), state="Submitted")
            if k == 0 and vend[0]["id"] not in [v for r, v in rfqv if r == rid]: rfqv.append((rid, vend[0]["id"]))
    for k in range(3):
        it = items[k * 5 + 1]; v = next(v for v in vend if it["cat"] in v["cats"] and v["status"] == "Active")
        poid += 1; seq[T.year] = seq.get(T.year, 0) + 1
        qty = round((180000 + 260000 * k) / it["price"])
        pos.append((poid, f"PO-{T.year}-{seq[T.year]:04d}", v["id"], it["id"], None, None, qty, it["price"], round(qty * it["price"], 2), 30, None, iso(T + timedelta(days=18)), None, 0, "Pending Approval", 3, now(), None, None, None, "Repeat order"))

    db.many("requisitions", "id code item_id specification quantity required_date est_unit_price status created_by created_at approved_by approved_at".split(), reqs)
    db.many("rfqs", "id code requisition_id issue_date close_date status created_by".split(), rfqs)
    db.many("rfq_vendors", ["rfq_id", "vendor_id"], rfqv)
    db.many("quotations", "id rfq_id vendor_id unit_price lead_time_days payment_days warranty_months spec_match valid_until submitted_at status".split(), quotes)
    db.many("purchase_orders", "id code vendor_id item_id requisition_id quotation_id quantity unit_price order_value payment_days order_date promised_date actual_date received_qty status created_by created_at approved_by approved_at final_approved_by selection_reason".split(), pos)
    db.many("receipts", "id po_id receipt_date quantity delivery_note received_by".split(), recs)
    db.many("inspections", "po_id receipt_id inspection_date inspected_qty rejected_qty returned_qty defect_type result inspector_id".split(), insp)
    db.many("invoices", "po_id invoice_no invoice_date due_date quantity unit_price amount match_status match_note payment_status paid_date".split(), invs)
    # budgets: based on the last 12 months of spend, with one category deliberately tight
    for c, cid in cats.items():
        sp = db.val("SELECT SUM(p.order_value) FROM purchase_orders p JOIN items i ON i.id=p.item_id WHERE i.category_id=? AND p.order_date>=? AND p.status<>'Cancelled'", [cid, iso(T - timedelta(days=365))]) or 1e5
        db.update("categories", cid, annual_budget=round(sp * {"Packaging": .94, "Chemicals": 1.15}.get(c, 1.45), -4) or 10000)
    db.set("sample_data", 1)
    db.set("company_name", "Demo Manufacturing Co.")
    audit(db, "system", "Sample data created", "system", "", f"{len(pos)} purchase orders (synthetic)")
    db.commit()
