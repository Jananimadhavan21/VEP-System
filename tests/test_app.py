"""Run from the project folder:  python -m unittest tests.test_app -v
Uses a temporary database, so your own data is never touched."""
import io, os, re, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app, first_run
from app.db import DB
from app.services import ml, reports, scoring, insights
from app.util import iso, today, plus, verify_audit, group_inr

PW = dict(admin="Admin@123", manager="Manager@123", officer="Officer@123", inspector="Inspect@123", vendor="Vendor@123")


class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.dir = tempfile.mkdtemp(); c.app = create_app(INSTANCE=c.dir, TESTING=False, DB_TYPE="sqlite"); first_run(c.app, say=lambda *_: None)

    @classmethod
    def tearDownClass(c): shutil.rmtree(c.dir, ignore_errors=True)

    def setUp(self): self.db = DB(self.app.config)
    def tearDown(self): self.db.close()

    def as_(self, u):
        c = self.app.test_client(); r = c.get("/login"); c.tok = re.search(r'name="csrf" value="(\w+)"', r.text)[1]
        r = c.post("/login", data=dict(csrf=c.tok, username=u, password=PW[u])); self.assertEqual(r.status_code, 302)
        r = c.get("/", follow_redirects=True); self.assertEqual(r.status_code, 200); c.tok = re.search(r'name="csrf" value="(\w+)"', r.text)[1]; return c

    def post(self, c, url, _bad=False, **d):
        r = c.post(url, data=dict(d, csrf=c.tok), follow_redirects=True, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, url); err = re.findall(r'alert-danger" role="status">(.*?)</div>', r.text)
        (self.assertTrue if _bad else self.assertFalse)(err, f"{url}: {err}"); return r

    def test_01_every_page_opens(self):
        c = self.as_("admin"); vid = 1; po = self.db.val("SELECT MIN(id) FROM purchase_orders"); rf = [r["id"] for r in self.db.q("SELECT id FROM rfqs WHERE status='Open'")]
        urls = ["/dashboard/admin", "/vendors", "/vendors?q=metal&status=Active&category=1", "/vendors/new", "/vendors/1", "/vendors/1/edit", "/requisitions", "/rfqs", f"/rfqs/{rf[0]}", "/rfqs/1", "/orders", "/orders?status=Overdue", "/orders?status=To+inspect", "/orders?q=x%27&page=99", f"/orders/{po}", f"/orders/{po}/pdf",
                "/approvals", "/invoices", "/invoices?status=Mismatch", "/budgets", "/evaluation", "/evaluation?category=2&risk=High", "/trends", "/trends?vendor=5&by=month", "/predict", "/predict?vendor=5&item=4&quantity=500&price=70&lead=10", "/predict?vendor=5&item=4&quantity=0&price=70&lead=10",
                "/recommendations", f"/compare?rfq={rf[0]}", "/compare?v=1&v=2&v=3", "/analytics", "/analytics?vendor=1&status=Completed", "/forecast", "/forecast?category=3", "/flags", "/alerts", "/alerts?status=All", "/history", "/history?q=po&type=Invoice", "/models", "/import", "/import/template/orders", "/users", "/settings", "/audit", "/password", "/ask"]
        from app.services.assistant import EXAMPLES
        urls += ["/ask?q=" + e.replace(" ", "+").replace("?", "%3F") for e in EXAMPLES] + [f"/reports?kind={k}{f}" for k in reports.REPORTS for f in ("", "&format=csv", "&format=xlsx")] + ["/reports?kind=vendors&format=pdf", "/reports?kind=orders&format=pdf&from=" + plus(-60)]
        for u in urls: self.assertEqual(c.get(u).status_code, 200, u)
        self.assertEqual(c.get("/nothing").status_code, 404)

    def test_02_access_rules(self):
        self.assertEqual(self.app.test_client().get("/vendors").status_code, 302)
        v = self.as_("vendor")
        for u in ("/vendors", "/orders/1", "/rfqs/1", "/reports", "/files/quotation/1"): self.assertEqual(v.get(u).status_code, 403, u)
        other = self.db.val("SELECT MAX(f.id) FROM rfqs f WHERE NOT EXISTS (SELECT 1 FROM rfq_vendors x WHERE x.rfq_id=f.id AND x.vendor_id=1)")
        self.assertEqual(v.get(f"/portal/rfqs/{other}").status_code, 404)
        i = self.as_("inspector")
        for u in ("/users", "/settings", "/audit", "/import"): self.assertEqual(i.get(u).status_code, 403, u)
        self.assertEqual(i.post("/orders/new", data=dict(csrf=i.tok)).status_code, 403)
        self.assertEqual(i.post("/alerts/refresh", data=dict(csrf="wrong")).status_code, 400)

    def test_03_full_buying_cycle(self):
        o, m, a, i, v, db = self.as_("officer"), self.as_("manager"), self.as_("admin"), self.as_("inspector"), self.as_("vendor"), self.db
        item = db.one("SELECT i.id, i.category_id FROM items i JOIN vendor_categories x ON x.category_id=i.category_id WHERE x.vendor_id=1")
        self.post(o, "/requisitions", item_id=item["id"], quantity="1000", required_date=plus(40), est_unit_price="70")
        rq = db.val("SELECT MAX(id) FROM requisitions")
        self.assertEqual(o.post(f"/requisitions/{rq}/decide", data=dict(csrf=o.tok, decision="approve")).status_code, 403)
        self.post(m, f"/requisitions/{rq}/decide", decision="approve")
        others = [r["vendor_id"] for r in db.q("SELECT x.vendor_id FROM vendor_categories x JOIN vendors v ON v.id=x.vendor_id WHERE x.category_id=? AND v.status='Active' AND v.id<>1", [item["category_id"]])][:2]
        self.post(o, f"/rfqs/new/{rq}", close_date=plus(5), vendors=["1"] + [str(x) for x in others])
        rf = db.val("SELECT MAX(id) FROM rfqs")
        q = dict(unit_price="700", lead_time_days="15", payment_days="30", warranty_months="12", spec_match="Yes", valid_until=plus(30))
        self.post(v, f"/portal/rfqs/{rf}", **q, file=(io.BytesIO(b"%PDF-1.4 test"), "quote.pdf"))
        self.post(o, f"/rfqs/{rf}/quote", **dict(q, vendor_id=others[0], unit_price="650"))
        self.post(o, f"/rfqs/{rf}/quote", _bad=True, **dict(q, vendor_id=others[1]), file=(io.BytesIO(b"x"), "bad.exe"))
        self.post(o, f"/rfqs/{rf}/quote", **dict(q, vendor_id=others[1], spec_match="No"))
        qid = {r["vendor_id"]: r["id"] for r in db.q("SELECT id, vendor_id FROM quotations WHERE rfq_id=?", [rf])}
        self.assertEqual(o.get(f"/files/quotation/{qid[1]}").data, b"%PDF-1.4 test")
        self.post(o, f"/rfqs/{rf}/award", _bad=True, quotation_id=qid[others[1]], reason="A long enough explanation here")   # does not meet specification
        self.post(o, f"/rfqs/{rf}/award", quotation_id=qid[1], reason="Better warranty and local support for this item")
        po = db.val("SELECT MAX(id) FROM purchase_orders"); U = f"/orders/{po}/"
        st = lambda: (db.commit(), db.val("SELECT status FROM purchase_orders WHERE id=?", [po]))[1]
        self.assertEqual(st(), "Draft"); self.post(o, U + "submit"); self.assertEqual(st(), "Pending Approval")
        self.post(m, U + "approve"); self.assertEqual(st(), "Pending Final Approval")                                       # above the administrator limit
        self.post(m, U + "approve", _bad=True); self.post(a, U + "approve"); self.assertEqual(st(), "Approved")
        self.post(o, U + "place", promised_date=plus(15)); self.assertEqual(st(), "Ordered")
        self.assertIsNotNone(db.one("SELECT * FROM predictions WHERE po_id=?", [po]))
        self.post(v, f"/portal/orders/{po}/ack")
        self.post(o, U + "receive", _bad=True, quantity="1001", receipt_date=iso(today()))
        self.post(o, U + "receive", quantity="400", receipt_date=iso(today())); self.assertEqual(st(), "Partially Received")
        self.post(o, U + "receive", quantity="600", receipt_date=iso(today())); self.assertEqual(st(), "Completed")
        rc = [r["id"] for r in db.q("SELECT id FROM receipts WHERE po_id=? ORDER BY id", [po])]
        self.post(i, U + "inspect", receipt_id=rc[0], inspected_qty="400", rejected_qty="40", returned_qty="40", inspection_date=iso(today()), defect_type="Surface damage")
        self.post(i, U + "inspect", _bad=True, receipt_id=rc[0], inspected_qty="400", rejected_qty="0", inspection_date=iso(today()))
        self.assertEqual(db.val("SELECT result FROM inspections WHERE po_id=?", [po]), "Fail")
        inv = dict(invoice_date=iso(today()), unit_price="700")
        self.post(o, U + "invoice", invoice_no="A-1", quantity="960", **inv); self.post(o, U + "invoice", invoice_no="a-1", quantity="40", **inv)
        n = db.q("SELECT * FROM invoices WHERE po_id=? ORDER BY id", [po]); self.assertEqual([x["match_status"] for x in n], ["Matched", "Mismatch"])
        self.post(m, f"/invoices/{n[0]['id']}/pay", payment_ref="BANK-1"); self.post(m, f"/invoices/{n[1]['id']}/pay", _bad=True, payment_ref="BANK-2")
        for c, u in ((o, f"/rfqs/{rf}"), (o, f"/orders/{po}"), (v, "/portal"), (o, "/models")): self.assertEqual(c.get(u).status_code, 200)
        self.assertEqual(verify_audit(db), (True, None))

    def test_04_own_order_cannot_be_approved(self):
        m = self.as_("manager"); self.post(m, "/orders/new", vendor_id=1, item_id=1, quantity="2000", unit_price="100", promised_date=plus(10), reason="Urgent repeat")
        po = self.db.val("SELECT MAX(id) FROM purchase_orders"); self.post(m, f"/orders/{po}/submit"); self.post(m, f"/orders/{po}/approve", _bad=True)

    def test_05_no_data_leakage(self):
        """Changing an order's own result, or anything later, must not change its features."""
        h = ml.History(self.db, 5); t = h.table(); k = len(t) // 2; r = h.o.iloc[k]
        self.db.x("UPDATE purchase_orders SET actual_date='2099-01-01' WHERE order_date>=? AND status='Completed'", [r.order_date])
        self.db.x("UPDATE inspections SET rejected_qty=inspected_qty WHERE inspection_date>=?", [r.order_date])
        t2 = ml.History(self.db, 5).table(); self.db.rollback()
        a, b = t[t.id == r.id].iloc[0], t2[t2.id == r.id].iloc[0]
        for f in ml.NAMES: self.assertAlmostEqual(a[f], b[f], msg=f)
        d = t[t.delay.notna()]; tr, te, cut = ml.time_split(d, "actual"); self.assertTrue((tr.actual < cut).all() and (te.order >= cut).all())

    def test_06_explanation_adds_up(self):
        p = ml.predict(self.db, self.app.config["MODELS"], [dict(vendor_id=5, item_id=4, category_id=2, quantity=800, unit_price=70, lead=9)])[0]
        for k, want in (("delay", p["delay"]), ("quality", p["q"])):
            e = ml.explain(self.db, self.app.config["MODELS"], p["features"], k)
            if e: self.assertAlmostEqual(e["base"] + sum(i["effect"] for i in e["items"]), want, places=6)

    def test_07_import(self):
        c = self.as_("officer"); head = "order_no,vendor_name,item_name,category,quantity,unit_price,order_date,promised_date,actual_date,rejected_qty\n"
        rows = head + "X-1,New Vendor,New Item,New Category,10,5,05-01-2026,20-01-2026,22-01-2026,1\nX-2,New Vendor,New Item,New Category,abc,5,2026-01-05,2026-01-01,,\nX-1,New Vendor,New Item,New Category,1,5,2026-01-05,2026-01-09,,\n"
        r = self.post(c, "/import", kind="orders", file=(io.BytesIO(rows.encode()), "o.csv")); self.assertIn("1 rows are ready, 2 rows have problems", r.text)
        self.post(c, "/import", kind="orders", token=re.search(r'name="token" value="(\w+)"', r.text)[1])
        p = self.db.one("SELECT * FROM purchase_orders WHERE code='X-1'"); self.assertEqual((p["order_date"], p["status"], p["order_value"]), ("2026-01-05", "Completed", 50))

    def test_08_settings_users_tampering(self):
        a = self.as_("admin"); s = self.db.settings()
        from app.routes.admin import GROUPS
        d = {k: s[k] for _, f in GROUPS for k, _, _ in f}; self.post(a, "/settings", **dict(d, w_price="40")); self.post(a, "/settings", _bad=True, **dict(d, delay_high="1"))
        self.post(a, "/users", act="add", username="new.user", full_name="New", role="officer", password="LongPass1"); self.post(a, "/users", _bad=True, act="add", username="new.user", full_name="N", role="officer", password="LongPass1")
        self.assertEqual(self.post(a, "/models/train").status_code, 200); self.assertEqual(a.post("/backup", data=dict(csrf=a.tok)).data[:6], b"SQLite")
        self.db.commit(); self.db.x("UPDATE audit_log SET detail='changed' WHERE id=2"); self.assertFalse(verify_audit(self.db)[0]); self.db.rollback()

    def test_09_small_rules(self):
        self.assertEqual(group_inr(12345678), "1,23,45,678"); self.assertEqual(reports.safe("=1+1"), "'=1+1")
        types = {f["type"] for f in insights.review_flags(self.db)}; self.assertIn("Repeated invoice", types)
        self.assertTrue(all(0 <= c["score"] <= 100 for c in scoring.scorecards(self.db) if c["score"] is not None))

    def test_10_empty_system_and_reload(self):
        a = self.as_("admin"); self.post(a, "/settings/data", _bad=True, act="clear", confirm="no"); self.post(a, "/settings/data", act="clear", confirm="DELETE")
        for u in ("/dashboard/admin", "/dashboard/admin/table/approvals", "/dashboard/admin/table/vendors", "/search?q=pump", "/vendors", "/orders", "/evaluation", "/trends", "/predict", "/recommendations", "/compare", "/analytics", "/forecast", "/flags", "/alerts", "/history", "/models", "/budgets", "/reports", "/reports?format=pdf", "/reports?kind=orders&format=xlsx", "/ask?q=top+vendors", "/ask?q=spend"): self.assertEqual(a.get(u).status_code, 200, u)
        r = a.post("/models/train", data=dict(csrf=a.tok), follow_redirects=True); self.assertIn("not trained", r.text)
        self.post(a, "/settings/data", act="sample"); self.assertGreater(DB(self.app.config).val("SELECT COUNT(*) FROM purchase_orders"), 1000)

        for n in ("manager", "officer", "inspector"): self.assertEqual(self.as_(n).get(f"/dashboard/{n}").status_code, 200)

    def test_11_each_role_has_its_own_dashboard(self):
        home = dict(admin="/dashboard/admin", manager="/dashboard/manager", officer="/dashboard/officer", inspector="/dashboard/inspector", vendor="/portal")
        for u in home:
            c = self.app.test_client(); tok = re.search(r'name="csrf" value="(\w+)"', c.get("/login").text)[1]
            self.assertEqual(c.post("/login", data=dict(csrf=tok, username=u, password=PW[u])).location, home[u])
            self.assertEqual(c.get("/").location, home[u])
            for r, url in home.items(): self.assertEqual(c.get(url).status_code, 200 if r == u else 403, f"{u} -> {url}")

    def test_12_role_is_read_from_the_database(self):
        c = self.as_("officer"); role = lambda r: (self.db.x("UPDATE users SET role=? WHERE username='officer'", [r]), self.db.commit())
        try:
            role("inspector"); self.assertEqual(c.get("/").location, "/dashboard/inspector"); self.assertEqual(c.get("/dashboard/officer").status_code, 403)
            role("unknown"); self.assertEqual(c.get("/").status_code, 403); self.assertEqual(c.get("/dashboard/admin").status_code, 403)
        finally: role("officer")

    def test_13_admin_dashboard_uses_the_database(self):
        from app.routes.admin_home import TABLES
        a, o, db = self.as_("admin"), self.as_("officer"), self.db; page = a.get("/dashboard/admin").text
        tile = lambda n: re.search(r'<span class="l">' + n + r"</span>.*?<strong[^>]*>(.*?)</strong>", page, re.S)[1].strip().replace(",", "")
        one = lambda q, *a: db.val("SELECT COUNT(*) FROM " + q, a); late = one("purchase_orders WHERE status IN ('Ordered','Partially Received') AND promised_date<?", iso(today()))
        self.assertEqual(tile("Purchase orders"), str(one("purchase_orders"))); self.assertEqual(tile("Overdue orders"), str(late)); self.assertIn(f"{one('vendors')} vendors, ", page)
        self.assertEqual(tile("Pending approvals"), str(one("requisitions WHERE status='Submitted'") + one("purchase_orders WHERE status LIKE 'Pending%'")))
        step = {a: int(b.replace(",", "")) for a, b in re.findall(r'<span class="s">(.*?)</span>\s*<strong>([\d,]+)</strong>', page)}
        self.assertEqual(step, {"Requisitions": one("requisitions WHERE status='Submitted'"), "Quotations": one("rfqs WHERE status='Open'"), "Order approval": one("purchase_orders WHERE status LIKE 'Pending%'"), "Ready to place": one("purchase_orders WHERE status='Approved'"),
                                "On order": one("purchase_orders WHERE status IN ('Ordered','Partially Received')"), "Inspection": one("receipts r WHERE NOT EXISTS (SELECT 1 FROM inspections n WHERE n.receipt_id=r.id)"), "Payment": one("invoices WHERE payment_status<>'Paid'")})
        for n, (_, filters, _) in TABLES.items():
            for f in [""] + filters:
                for q in ("", "a", "100%' _!"): self.assertEqual(a.get(f"/dashboard/admin/table/{n}", query_string=dict(q=q, f=f, page=99)).status_code, 200, (n, f, q))
            self.assertEqual(o.get(f"/dashboard/admin/table/{n}").status_code, 403)
        self.assertEqual(a.get("/dashboard/admin/table/users").status_code, 404)
        r = a.get("/dashboard/admin/table/orders?f=Completed").text; self.assertIn(f"of {db.val('SELECT COUNT(*) FROM purchase_orders WHERE status=?', ['Completed']):,}", r)

    def test_14_global_search(self):
        o, v = self.as_("officer"), self.as_("vendor"); name = self.db.val("SELECT name FROM vendors WHERE id=2")
        self.assertEqual(o.get("/search.json", query_string=dict(q=name)).json[0]["rows"][0], dict(title=name, sub=o.get("/search.json", query_string=dict(q=name)).json[0]["rows"][0]["sub"], status="Active", url="/vendors/2"))
        self.assertEqual(o.get("/search.json?q=%25%25").json, []); self.assertIn(name, o.get("/search", query_string=dict(q=name)).text.replace("&amp;", "&"))
        for u in ("/search?q=metal", "/search.json?q=metal"): self.assertEqual(v.get(u).status_code, 403); self.assertEqual(self.app.test_client().get(u).status_code, 302)

    def test_15_manager_menu(self):
        """All 23 menu entries are there, open their own page without a redirect, and lead to no administrator page."""
        c = self.as_("manager"); side = re.search(r'<nav class="side".*?</nav>', c.get("/dashboard/manager").text, re.S)[0]
        links = re.findall(r'<a class="nav[^"]*" href="([^"]+)"', side)
        self.assertEqual(links, ["/dashboard/manager", "/vendors", "/requisitions", "/rfqs", "/orders", "/approvals", "/invoices", "/budgets", "/evaluation", "/trends", "/predict", "/recommendations", "/compare", "/forecast", "/flags", "/ask", "/analytics", "/reports", "/history", "/alerts", "/models", "/import", "/audit"])
        for u in links: self.assertEqual(c.get(u).status_code, 200, u)
        for u in ("/dashboard/admin", "/users", "/settings"): self.assertEqual(c.get(u).status_code, 403, u)

    def test_16_manager_dashboard_uses_the_database(self):
        """Totals, trends and the budget warnings on the manager's page match the records."""
        from app.routes.dashboards import manager_extra, flag
        from app.services.insights import budgets
        from flask import g
        db = self.db; page = self.as_("manager").get("/dashboard/manager").text; one = lambda q, *a: db.val("SELECT " + q, a)
        fig = lambda n: re.search(r'<span class="l">' + n + r"</span>.*?<strong>(.*?)</strong>", page, re.S)[1]
        self.assertEqual(fig("Requisitions to approve"), str(one("COUNT(*) FROM requisitions WHERE status='Submitted'"))); self.assertEqual(fig("Orders to approve"), str(one("COUNT(*) FROM purchase_orders WHERE status='Pending Approval'")))
        self.assertEqual(fig("Overdue orders"), str(one("COUNT(*) FROM purchase_orders WHERE status IN ('Ordered','Partially Received') AND promised_date<?", iso(today()))))
        with self.app.test_request_context():
            g.s = db.settings(); bud = budgets(db); pos = db.q("SELECT p.*, i.category_id FROM purchase_orders p JOIN items i ON i.id=p.item_id WHERE p.status='Pending Approval'"); x = manager_extra(db, scoring.scorecards(db, g.s), bud, [], pos)
        first = x["spend"][0][1]["labels"][0] + "-01"; live = "purchase_orders WHERE status IN ('Ordered','Partially Received','Completed') AND order_date>=?"
        self.assertAlmostEqual(x["total"], one("SUM(order_value) FROM " + live, first), 2); self.assertEqual(sum(x["orders"]), one("COUNT(*) FROM purchase_orders WHERE created_at>=?", first))
        self.assertEqual(sum(x["wrong"]), one("COUNT(*) FROM invoices WHERE match_status='Mismatch' AND invoice_date>=?", first)); self.assertAlmostEqual(x["po_value"], one("SUM(order_value) FROM purchase_orders WHERE status='Pending Approval'"), 2)
        cat = dict(id=1, name="A", annual_budget=100, spent=90, pct=90); row = dict(category_id=1, created_at=iso(today()))
        self.assertIsNone(flag(row, 5, plus(30), {1: cat}, 0)); self.assertEqual(flag(row, 20, plus(30), {1: cat}, 0)["text"], "Budget goes to 110%"); self.assertEqual(flag(row, 5, plus(3), {1: cat}, 0)["text"], "Needed in 3 days")
        self.assertEqual(flag(row, 5, None, {}, 4)["text"], "Needs final approval"); self.assertEqual(flag(dict(row, created_at=plus(-9)), 5, plus(30), {1: cat}, 0)["text"], "Waiting 9 days")

    def test_17_only_the_administrator_manages_passwords(self):
        hashes = lambda: {r["username"]: r["password_hash"] for r in self.db.q("SELECT username, password_hash FROM users")}
        before = hashes(); ids = {r["username"]: r["id"] for r in self.db.q("SELECT id, username FROM users")}
        for u in ("manager", "officer", "inspector", "vendor"):
            c = self.as_(u); page = c.get("/", follow_redirects=True).text
            self.assertNotIn("/password", page, u); self.assertNotIn("Change password", page, u); self.assertNotIn('href="/users"', page, u)
            for url in ("/password", "/password?x=1", "/users"): self.assertEqual(c.get(url).status_code, 403, (u, url))
            self.assertEqual(c.post("/password", data=dict(csrf=c.tok, old=PW[u], new="Changed@999", again="Changed@999")).status_code, 403, u)
            for d in (dict(act="reset", id=ids["admin"], password="Changed@999"), dict(act="reset", id=ids[u], password="Changed@999"), dict(act="add", username="x.y", full_name="X", role="admin", password="Changed@999")):
                self.assertEqual(c.post("/users", data=dict(d, csrf=c.tok)).status_code, 403, u)
        self.assertEqual(hashes(), before); self.assertEqual(self.app.test_client().get("/password").location, "/login")
        a = self.as_("admin"); self.assertIn('href="/password"', a.get("/dashboard/admin").text); self.assertEqual(a.get("/password").status_code, 200)
        try:
            self.post(a, "/password", _bad=True, old="wrong", new="Changed@999", again="Changed@999"); self.assertEqual(hashes(), before)
            self.post(a, "/password", old=PW["admin"], new="Changed@999", again="Changed@999")
            for u in ("manager", "officer", "inspector", "vendor"): self.post(a, "/users", act="reset", id=ids[u], password="Changed@999")
            for u in PW:
                for p, code in ((PW[u], 200), ("Changed@999", 302)):
                    c = self.app.test_client(); tok = re.search(r'name="csrf" value="(\w+)"', c.get("/login").text)[1]
                    self.assertEqual(c.post("/login", data=dict(csrf=tok, username=u, password=p)).status_code, code, (u, p))
        finally:                                     # the other tests sign in with the first passwords
            for u, h in before.items(): self.db.update("users", ids[u], password_hash=h, failed_logins=0, locked_until=None)
            self.db.commit()


if __name__ == "__main__": unittest.main()
