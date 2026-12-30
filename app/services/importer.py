"""Imports vendors or past orders from CSV / Excel, checking every row before anything is saved."""
import re
from datetime import date
import pandas as pd
from ..util import now, iso, today, next_code

COLS = {
    "vendors": ["vendor_name", "contact_person", "phone", "email", "address", "city", "tax_no", "category"],
    "orders": ["order_no", "vendor_name", "item_name", "category", "unit", "quantity", "unit_price", "order_date", "promised_date", "actual_date", "received_qty", "rejected_qty", "status"],
}
NEED = {"vendors": ["vendor_name"], "orders": ["order_no", "vendor_name", "item_name", "category", "quantity", "unit_price", "order_date", "promised_date"]}
EXAMPLE = {"vendors": ["Example Traders", "Kumar", "00000 11111", "sales@example.com", "1 Main Road", "Chennai", "TAX-001", "Electrical"],
           "orders": ["PO-1001", "Example Traders", "Copper cable", "Electrical", "m", 500, 62.5, "2026-01-05", "2026-01-20", "2026-01-23", 500, 12, "Completed"]}


def _date(v):
    s = str(v).strip()
    if not s: return None
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", s)
    try:
        if m: return iso(date(*map(int, m.groups())))
        m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$", s)      # Indian style: day first
        if m: return iso(date(int(m[3]), int(m[2]), int(m[1])))
    except ValueError: pass
    raise ValueError(f"'{s}' is not a valid date (use YYYY-MM-DD or DD-MM-YYYY)")


def parse(path, ext, kind, db):
    df = pd.read_excel(path, dtype=str) if ext == "xlsx" else pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    df.columns = [re.sub(r"\W+", "_", str(c).strip().lower()) for c in df.columns]
    miss = [c for c in NEED[kind] if c not in df.columns]
    if miss: raise ValueError("Missing columns: " + ", ".join(miss) + ". Download the template to see the expected layout.")
    if len(df) > 20000: raise ValueError("Please import at most 20,000 rows at a time.")
    df = df.reindex(columns=COLS[kind]).fillna("").map(lambda x: str(x).strip())
    good, bad, seen = [], [], set()
    key = "vendor_name" if kind == "vendors" else "order_no"
    exist = {r["k"].lower() for r in db.q("SELECT name AS k FROM vendors" if kind == "vendors" else "SELECT code AS k FROM purchase_orders")}
    for i, r in enumerate(df.to_dict("records")):
        e = [f"{c} is empty" for c in NEED[kind] if not r[c]]
        k = r[key].lower()
        if k in seen: e.append(f"{key} is repeated in the file")
        elif k in exist: e.append(f"{r[key]} already exists in the system")
        seen.add(k)
        if kind == "orders":
            for c in ("quantity", "unit_price", "received_qty", "rejected_qty"):
                if r[c]:
                    try:
                        r[c] = float(r[c].replace(",", ""))
                        if not (0 <= r[c] < 1e12): raise ValueError
                    except ValueError: e.append(f"{c} is not a valid number"); r[c] = None
                else: r[c] = None
            for c in ("order_date", "promised_date", "actual_date"):
                try: r[c] = _date(r[c])
                except ValueError as x: e.append(f"{c}: {x}"); r[c] = None
            if r["quantity"] == 0 or r["unit_price"] == 0: e.append("quantity and unit_price must be above zero")
            if r["order_date"] and r["promised_date"] and r["promised_date"] < r["order_date"]: e.append("promised_date is before order_date")
            if r["order_date"] and r["actual_date"] and r["actual_date"] < r["order_date"]: e.append("actual_date is before order_date")
            if r["actual_date"] and r["actual_date"] > iso(today()): e.append("actual_date is in the future")
            st = (r["status"] or ("Completed" if r["actual_date"] else "Ordered")).title()
            if st not in ("Completed", "Ordered", "Cancelled"): e.append("status must be Completed, Ordered or Cancelled")
            if st == "Completed" and not r["actual_date"]: e.append("completed orders need an actual_date")
            r["status"] = st
            got = r["received_qty"] if r["received_qty"] is not None else r["quantity"]
            if r["rejected_qty"] is not None and got is not None and r["rejected_qty"] > got: e.append("rejected_qty is more than received_qty")
        (bad.append(dict(row=i + 2, name=r[key], errors=e)) if e else good.append(r))
    return good, bad


def save(db, kind, rows, user_id):
    fail = float(db.settings()["quality_fail_pct"])
    cats = {r["name"].lower(): r["id"] for r in db.q("SELECT id, name FROM categories")}
    vend = {r["name"].lower(): r["id"] for r in db.q("SELECT id, name FROM vendors")}
    items = {r["name"].lower(): r["id"] for r in db.q("SELECT id, name FROM items")}
    links = {(r["vendor_id"], r["category_id"]) for r in db.q("SELECT vendor_id, category_id FROM vendor_categories")}
    seq = db.val("SELECT MAX(id) FROM vendors") or 0

    def cat(n):
        if n.lower() not in cats: cats[n.lower()] = db.insert("categories", name=n, annual_budget=0)
        return cats[n.lower()]

    def vendor(n, **kw):
        nonlocal seq
        if n.lower() not in vend:
            seq += 1; vend[n.lower()] = db.insert("vendors", code=f"V{seq:03d}", name=n, status="Active", created_at=now(), **kw)
        return vend[n.lower()]

    def link(v, c):
        if (v, c) not in links: links.add((v, c)); db.insert("vendor_categories", vendor_id=v, category_id=c)
    for r in rows:
        if kind == "vendors":
            v = vendor(r["vendor_name"], **{k: r[k] for k in ("contact_person", "phone", "email", "address", "city", "tax_no")})
            for c in re.split(r"[;,]", r["category"]):
                if c.strip(): link(v, cat(c.strip()))
            continue
        c = cat(r["category"]); v = vendor(r["vendor_name"]); link(v, c)
        if r["item_name"].lower() not in items: items[r["item_name"].lower()] = db.insert("items", name=r["item_name"], category_id=c, unit=r["unit"] or "pcs")
        done = r["status"] == "Completed"
        got = (r["received_qty"] if r["received_qty"] is not None else r["quantity"]) if done else 0
        po = db.insert("purchase_orders", code=r["order_no"], vendor_id=v, item_id=items[r["item_name"].lower()], quantity=r["quantity"], unit_price=r["unit_price"], order_value=round(r["quantity"] * r["unit_price"], 2),
                       order_date=r["order_date"], promised_date=r["promised_date"], actual_date=r["actual_date"] if done else None, received_qty=got, status=r["status"], created_by=user_id, created_at=now(), remarks="Imported record")
        if done and got:
            rc = db.insert("receipts", po_id=po, receipt_date=r["actual_date"], quantity=got, delivery_note="Imported", received_by=user_id)
            if r["rejected_qty"] is not None:
                db.insert("inspections", po_id=po, receipt_id=rc, inspection_date=r["actual_date"], inspected_qty=got, rejected_qty=r["rejected_qty"], returned_qty=0, result="Fail" if 100 * r["rejected_qty"] / got > fail else "Pass", inspector_id=user_id)
    db.commit()
