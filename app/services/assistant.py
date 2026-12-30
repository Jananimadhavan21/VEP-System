"""Offline question box. It matches keywords (English and simple Tanglish) to safe, fixed queries. It is not a language model."""
import difflib, re
from ..util import today, iso, money, show_date, num
from . import scoring, insights

EXAMPLES = ["Top 5 vendors", "Which orders are overdue?", "Spend this year by category", "High risk vendors", "Pending approvals", "Documents expiring soon", "Unpaid invoices", "How is Kaveri Metals performing?", "Late aana orders ethana?", "Budget status"]


def answer(db, text):
    t = " " + re.sub(r"[^a-z0-9 ]", " ", text.lower()) + " "
    has = lambda *w: any(f" {x}" in t for x in w)
    n = int((re.search(r"\b(\d{1,2})\b", t) or [0, 5])[1]) or 5
    T = iso(today())
    vs = db.q("SELECT id, name FROM vendors")
    hit = next((v for v in vs if v["name"].lower() in t), None)
    if not hit:
        for v in vs:
            w = v["name"].lower().split()[0]
            if len(w) > 3 and difflib.get_close_matches(w, t.split(), 1, .86): hit = v; break
    if hit:
        c = next(c for c in scoring.scorecards(db) if c["vendor"]["id"] == hit["id"])
        if c["score"] is None: return dict(text=f"{hit['name']} does not have enough completed orders for a score yet.", link=f"/vendors/{hit['id']}")
        m = c["m"]
        return dict(text=f"{hit['name']} scores {c['score']:.0f} out of 100 (rank {c['rank']}). On time {m['on_time']:.0f}%, average delay {m['avg_delay']:.1f} days, rejection {num(m['reject'])}%. Risk: {c['risk']}. Trend: {c['trend']['label'].lower()}.", cols=["Why this risk level"], rows=[[w] for w in c["why"]], link=f"/vendors/{hit['id']}")
    if has("overdue", "late", "delayed", "thamatham"):
        r = db.q("SELECT p.code, v.name, p.promised_date, p.order_value FROM purchase_orders p JOIN vendors v ON v.id=p.vendor_id WHERE p.status IN ('Ordered','Partially Received') AND p.promised_date<? ORDER BY p.promised_date", [T])
        return dict(text=f"{len(r)} open orders are past their promised date.", cols=["Order", "Vendor", "Promised", "Value"], rows=[[x["code"], x["name"], show_date(x["promised_date"]), money(x["order_value"])] for x in r[:20]], link="/orders?status=Overdue")
    if has("budget"):
        return dict(text=f"Budget use for {today().year}:", cols=["Category", "Ordered", "Budget", "Used"], rows=[[b["name"], money(b["spent"]), money(b["annual_budget"]), "–" if b["pct"] is None else f"{b['pct']:.0f}%"] for b in insights.budgets(db)], link="/budgets")
    if has("expir", "document", "certificate", "licence", "license"):
        r = db.q("SELECT v.name, d.doc_type, d.expiry_date FROM vendor_documents d JOIN vendors v ON v.id=d.vendor_id WHERE d.expiry_date<=? ORDER BY d.expiry_date", [iso(today().fromordinal(today().toordinal() + 60))])
        return dict(text=f"{len(r)} vendor documents have expired or will expire within 60 days.", cols=["Vendor", "Document", "Expiry"], rows=[[x["name"], x["doc_type"], show_date(x["expiry_date"])] for x in r[:20]], link="/alerts")
    if has("approv", "pending"):
        a = db.q("SELECT code, status, order_value FROM purchase_orders WHERE status IN ('Pending Approval','Pending Final Approval')"); b = db.q("SELECT code, status, quantity*COALESCE(est_unit_price,0) AS v FROM requisitions WHERE status='Submitted'")
        return dict(text=f"{len(a)} purchase orders and {len(b)} requisitions are waiting for approval.", cols=["Number", "Status", "Value"], rows=[[x["code"], x["status"], money(x["order_value"])] for x in a] + [[x["code"], x["status"], money(x["v"])] for x in b], link="/approvals")
    if has("invoice", "unpaid", "payment", "bill"):
        r = db.q("SELECT n.invoice_no, v.name, n.due_date, n.amount FROM invoices n JOIN purchase_orders p ON p.id=n.po_id JOIN vendors v ON v.id=p.vendor_id WHERE n.payment_status<>'Paid' ORDER BY n.due_date")
        return dict(text=f"{len(r)} invoices are unpaid, {money(sum(x['amount'] for x in r))} in total.", cols=["Invoice", "Vendor", "Due", "Amount"], rows=[[x["invoice_no"], x["name"], show_date(x["due_date"]), money(x["amount"])] for x in r[:20]], link="/invoices")
    if has("risk", "worst", "bad", "poor", "mosam"):
        c = [x for x in scoring.scorecards(db) if x["score"] is not None]; c.sort(key=lambda x: (-x["points"], x["score"]))
        return dict(text="Vendors with the most risk points:", cols=["Vendor", "Risk", "Score", "Main reason"], rows=[[x["vendor"]["name"], x["risk"], f"{x['score']:.0f}", x["why"][0]] for x in c[:n]], link="/evaluation")
    if has("top", "best", "good vendor", "nalla", "rank", "score"):
        c = [x for x in scoring.scorecards(db) if x["score"] is not None][:n]
        return dict(text=f"Top {len(c)} vendors by overall score:", cols=["Rank", "Vendor", "Score", "Risk"], rows=[[x["rank"], x["vendor"]["name"], f"{x['score']:.0f}", x["risk"]] for x in c], link="/evaluation")
    if has("spend", "spent", "expend", "selavu", "cost", "purchase value"):
        per, lab = (T[:7], "this month") if has("month") else (T[:4], "this year")
        r = db.q("SELECT c.name, SUM(p.order_value) AS v, COUNT(*) AS n FROM purchase_orders p JOIN items i ON i.id=p.item_id JOIN categories c ON c.id=i.category_id WHERE p.status IN ('Ordered','Partially Received','Completed') AND p.order_date LIKE ? GROUP BY c.name ORDER BY v DESC", [per + "%"])
        return dict(text=f"Total ordered {lab}: {money(sum(x['v'] for x in r))}.", cols=["Category", "Orders", "Value"], rows=[[x["name"], x["n"], money(x["v"])] for x in r], link="/analytics")
    if has("how many", "count", "total", "ethana", "evlo"):
        a, b = db.val("SELECT COUNT(*) FROM vendors WHERE status='Active'"), db.val("SELECT COUNT(*) FROM purchase_orders")
        return dict(text=f"There are {a} active vendors and {b} purchase orders.", link="/")
    return dict(text="I could not match that question. I can only answer a fixed set of questions; try one of the examples.")
