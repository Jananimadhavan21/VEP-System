"""Small database layer. The same SQL runs on SQLite (default) and MySQL."""
import os, sqlite3
from decimal import Decimal
from flask import g, current_app

SCHEMA = """
CREATE TABLE settings (name VARCHAR(60) PRIMARY KEY, value TEXT);
CREATE TABLE categories (id {PK}, name VARCHAR(100) NOT NULL UNIQUE, annual_budget DOUBLE DEFAULT 0);
CREATE TABLE vendors (id {PK}, code VARCHAR(20) UNIQUE, name VARCHAR(160) NOT NULL UNIQUE, contact_person VARCHAR(120),
  phone VARCHAR(40), email VARCHAR(160), address VARCHAR(255), city VARCHAR(80), tax_no VARCHAR(40),
  status VARCHAR(20) NOT NULL DEFAULT 'Active', notes TEXT, created_at VARCHAR(19));
CREATE TABLE users (id {PK}, username VARCHAR(60) NOT NULL UNIQUE, full_name VARCHAR(120), email VARCHAR(160),
  role VARCHAR(20) NOT NULL, vendor_id INT, password_hash VARCHAR(255) NOT NULL, active INT DEFAULT 1,
  failed_logins INT DEFAULT 0, locked_until VARCHAR(19), created_at VARCHAR(19),
  FOREIGN KEY (vendor_id) REFERENCES vendors(id));
CREATE TABLE vendor_categories (vendor_id INT NOT NULL, category_id INT NOT NULL, PRIMARY KEY (vendor_id, category_id),
  FOREIGN KEY (vendor_id) REFERENCES vendors(id), FOREIGN KEY (category_id) REFERENCES categories(id));
CREATE TABLE vendor_documents (id {PK}, vendor_id INT NOT NULL, doc_type VARCHAR(80) NOT NULL, reference_no VARCHAR(80),
  issue_date VARCHAR(10), expiry_date VARCHAR(10), mandatory INT DEFAULT 0, file_name VARCHAR(200), file_path VARCHAR(80),
  FOREIGN KEY (vendor_id) REFERENCES vendors(id));
CREATE TABLE contracts (id {PK}, vendor_id INT NOT NULL, title VARCHAR(160) NOT NULL, reference_no VARCHAR(80),
  start_date VARCHAR(10), end_date VARCHAR(10), contract_value DOUBLE DEFAULT 0, notes TEXT,
  FOREIGN KEY (vendor_id) REFERENCES vendors(id));
CREATE TABLE items (id {PK}, name VARCHAR(140) NOT NULL UNIQUE, category_id INT NOT NULL, unit VARCHAR(20), specification VARCHAR(255),
  FOREIGN KEY (category_id) REFERENCES categories(id));
CREATE TABLE requisitions (id {PK}, code VARCHAR(20) UNIQUE, item_id INT NOT NULL, specification VARCHAR(255), quantity DOUBLE NOT NULL,
  required_date VARCHAR(10), est_unit_price DOUBLE, justification TEXT, status VARCHAR(20) NOT NULL, created_by INT, created_at VARCHAR(19),
  approved_by INT, approved_at VARCHAR(19), decision_note VARCHAR(255), FOREIGN KEY (item_id) REFERENCES items(id));
CREATE TABLE rfqs (id {PK}, code VARCHAR(20) UNIQUE, requisition_id INT NOT NULL, issue_date VARCHAR(10), close_date VARCHAR(10),
  status VARCHAR(20) NOT NULL, created_by INT, FOREIGN KEY (requisition_id) REFERENCES requisitions(id));
CREATE TABLE rfq_vendors (rfq_id INT NOT NULL, vendor_id INT NOT NULL, PRIMARY KEY (rfq_id, vendor_id),
  FOREIGN KEY (rfq_id) REFERENCES rfqs(id), FOREIGN KEY (vendor_id) REFERENCES vendors(id));
CREATE TABLE quotations (id {PK}, rfq_id INT NOT NULL, vendor_id INT NOT NULL, unit_price DOUBLE NOT NULL, lead_time_days INT NOT NULL,
  payment_days INT DEFAULT 30, warranty_months INT DEFAULT 0, spec_match VARCHAR(10) DEFAULT 'Yes', valid_until VARCHAR(10), notes TEXT,
  file_name VARCHAR(200), file_path VARCHAR(80), submitted_at VARCHAR(19), status VARCHAR(20) DEFAULT 'Submitted', UNIQUE (rfq_id, vendor_id),
  FOREIGN KEY (rfq_id) REFERENCES rfqs(id), FOREIGN KEY (vendor_id) REFERENCES vendors(id));
CREATE TABLE purchase_orders (id {PK}, code VARCHAR(30) UNIQUE, vendor_id INT NOT NULL, item_id INT NOT NULL, requisition_id INT, quotation_id INT,
  quantity DOUBLE NOT NULL, unit_price DOUBLE NOT NULL, order_value DOUBLE NOT NULL, payment_days INT DEFAULT 30, order_date VARCHAR(10), promised_date VARCHAR(10),
  actual_date VARCHAR(10), received_qty DOUBLE DEFAULT 0, status VARCHAR(30) NOT NULL, created_by INT, created_at VARCHAR(19),
  approved_by INT, approved_at VARCHAR(19), final_approved_by INT, vendor_ack_at VARCHAR(19), selection_reason TEXT, remarks TEXT,
  FOREIGN KEY (vendor_id) REFERENCES vendors(id), FOREIGN KEY (item_id) REFERENCES items(id));
CREATE TABLE receipts (id {PK}, po_id INT NOT NULL, receipt_date VARCHAR(10), quantity DOUBLE NOT NULL, delivery_note VARCHAR(80), received_by INT,
  FOREIGN KEY (po_id) REFERENCES purchase_orders(id));
CREATE TABLE inspections (id {PK}, po_id INT NOT NULL, receipt_id INT, inspection_date VARCHAR(10), inspected_qty DOUBLE NOT NULL, rejected_qty DOUBLE DEFAULT 0,
  returned_qty DOUBLE DEFAULT 0, defect_type VARCHAR(80), result VARCHAR(10), remarks TEXT, inspector_id INT,
  FOREIGN KEY (po_id) REFERENCES purchase_orders(id));
CREATE TABLE invoices (id {PK}, po_id INT NOT NULL, invoice_no VARCHAR(60) NOT NULL, invoice_date VARCHAR(10), due_date VARCHAR(10), quantity DOUBLE,
  unit_price DOUBLE, amount DOUBLE, match_status VARCHAR(20), match_note TEXT, payment_status VARCHAR(20) DEFAULT 'Unpaid', paid_date VARCHAR(10), payment_ref VARCHAR(80),
  FOREIGN KEY (po_id) REFERENCES purchase_orders(id));
CREATE TABLE decisions (id {PK}, rfq_id INT NOT NULL, quotation_id INT NOT NULL, ranking_json TEXT, reason TEXT, decided_by INT, decided_at VARCHAR(19),
  FOREIGN KEY (rfq_id) REFERENCES rfqs(id));
CREATE TABLE model_versions (id {PK}, version VARCHAR(30), model_type VARCHAR(20), algorithm VARCHAR(60), trained_at VARCHAR(19), dataset_version VARCHAR(40),
  n_train INT, n_test INT, metrics_json TEXT, file_path VARCHAR(80), active INT DEFAULT 0);
CREATE TABLE predictions (id {PK}, po_id INT NOT NULL UNIQUE, model_version VARCHAR(30), predicted_delay DOUBLE, low_delay DOUBLE, high_delay DOUBLE, delay_risk VARCHAR(10),
  quality_prob DOUBLE, quality_risk VARCHAR(10), created_at VARCHAR(19), FOREIGN KEY (po_id) REFERENCES purchase_orders(id));
CREATE TABLE alerts (id {PK}, alert_key VARCHAR(120) UNIQUE, alert_type VARCHAR(40), severity VARCHAR(10), title VARCHAR(200), message TEXT, link VARCHAR(200),
  status VARCHAR(20) DEFAULT 'Open', created_at VARCHAR(19), resolved_by INT, resolved_at VARCHAR(19), note VARCHAR(255));
CREATE TABLE audit_log (id {PK}, ts VARCHAR(19), username VARCHAR(60), action VARCHAR(60), entity VARCHAR(40), entity_id VARCHAR(40), detail TEXT, prev_hash VARCHAR(64), row_hash VARCHAR(64));
CREATE INDEX ix_po_vendor ON purchase_orders (vendor_id);
CREATE INDEX ix_po_date ON purchase_orders (order_date);
CREATE INDEX ix_insp_po ON inspections (po_id);
CREATE INDEX ix_quote_rfq ON quotations (rfq_id)
"""

DEFAULT_SETTINGS = {
    "company_name": "My Company", "sample_data": "0", "currency_symbol": "₹",
    "w_price": "25", "w_quality": "25", "w_delivery": "25", "w_fulfilment": "15", "w_reliability": "10",
    "eval_months": "12", "min_orders": "3",
    "r_price": "35", "r_quality": "15", "r_delivery": "15", "r_delay_risk": "20", "r_quality_risk": "10", "r_payment": "5",
    "delay_medium": "2", "delay_high": "5", "quality_fail_pct": "5",
    "alert_ontime_drop": "15", "alert_reject_pct": "6", "alert_expiry_days": "30", "alert_budget_pct": "80",
    "approval_limit": "100000", "final_approval_limit": "500000", "match_tolerance_pct": "2",
}


def _clean(v):
    if v is None or isinstance(v, (str, int, float, bytes)):
        return float(v) if type(v).__module__ == "numpy" else v
    return v.item() if hasattr(v, "item") else v


class DB:
    def __init__(self, cfg):
        self.kind = cfg["DB_TYPE"]
        if self.kind == "mysql":
            import pymysql
            self.c = pymysql.connect(host=cfg["MYSQL_HOST"], port=int(cfg["MYSQL_PORT"]), user=cfg["MYSQL_USER"],
                                     password=cfg["MYSQL_PASSWORD"], database=cfg["MYSQL_DATABASE"], charset="utf8mb4",
                                     cursorclass=pymysql.cursors.DictCursor)
        else:
            self.c = sqlite3.connect(cfg["SQLITE_PATH"], timeout=20)
            self.c.row_factory = sqlite3.Row
            self.c.execute("PRAGMA foreign_keys=ON")

    def _sql(self, s):
        return s.replace("%", "%%").replace("?", "%s") if self.kind == "mysql" else s

    def _run(self, sql, p=()):
        cur = self.c.cursor()
        cur.execute(self._sql(sql), tuple(_clean(v) for v in p))
        return cur

    def q(self, sql, p=()):
        return [{k: float(v) if isinstance(v, Decimal) else v for k, v in dict(r).items()} for r in self._run(sql, p).fetchall()]

    def one(self, sql, p=()):
        r = self.q(sql, p)
        return r[0] if r else None

    def val(self, sql, p=()):
        r = self.one(sql, p)
        return next(iter(r.values())) if r else None

    def x(self, sql, p=()):
        """Execute one write; returns the new row id for INSERT."""
        return self._run(sql, p).lastrowid

    def insert(self, table, **kw):
        return self.x(f"INSERT INTO {table} ({','.join(kw)}) VALUES ({','.join('?' * len(kw))})", list(kw.values()))

    def update(self, table, id_, **kw):
        self.x(f"UPDATE {table} SET {','.join(k + '=?' for k in kw)} WHERE id=?", list(kw.values()) + [id_])

    def many(self, table, cols, rows):
        if rows:
            self.c.cursor().executemany(self._sql(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"),
                                        [tuple(_clean(v) for v in r) for r in rows])

    def commit(self): self.c.commit()
    def rollback(self): self.c.rollback()
    def close(self): self.c.close()

    # settings -------------------------------------------------------------
    def settings(self):
        s = dict(DEFAULT_SETTINGS)
        s.update({r["name"]: r["value"] for r in self.q("SELECT name, value FROM settings")})
        return s

    def set(self, name, value):
        if self.one("SELECT name FROM settings WHERE name=?", [name]):
            self.x("UPDATE settings SET value=? WHERE name=?", [str(value), name])
        else:
            self.insert("settings", name=name, value=str(value))

    def has_schema(self):
        try:
            self.val("SELECT COUNT(*) FROM settings")
            return True
        except Exception:
            self.rollback()
            return False


def schema_sql(kind):
    pk = "INT AUTO_INCREMENT PRIMARY KEY" if kind == "mysql" else "INTEGER PRIMARY KEY AUTOINCREMENT"
    return [s.strip() for s in SCHEMA.replace("{PK}", pk).split(";") if s.strip()]


TABLES = [s.split()[2] for s in schema_sql("sqlite") if s.startswith("CREATE TABLE")]


def create_schema(db):
    for s in schema_sql(db.kind):
        db.c.cursor().execute(s)
    db.many("settings", ["name", "value"], list(DEFAULT_SETTINGS.items()))
    db.commit()


def get_db():
    if "db" not in g:
        g.db = DB(current_app.config)
    return g.db


def close_db(_=None):
    db = g.pop("db", None)
    if db:
        db.close()
