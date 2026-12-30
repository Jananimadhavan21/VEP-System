import hashlib
from datetime import date, datetime, timedelta


def today(): return date.today()
def iso(d): return d.isoformat() if d else None
def now(): return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
def plus(days, base=None): return iso((base or today()) + timedelta(days=days))


def pdate(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (ValueError, TypeError):
        return None


def show_date(s):
    d = pdate(s)
    return d.strftime("%d %b %Y") if d else "–"


def group_inr(n):
    """1234567 -> 12,34,567"""
    s, neg = str(abs(int(round(n)))), n < 0
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        s = ",".join(([head] if head else []) + parts) + "," + tail
    return ("-" if neg else "") + s


def money(n, sym="₹"):
    if n is None: return "–"
    if abs(n) < 1000 and n != int(n): return f"{sym}{n:,.2f}"
    return sym + group_inr(n)


def money_short(n, sym="₹"):
    if n is None: return "–"
    if abs(n) >= 1e7: return f"{sym}{n / 1e7:.2f} Cr"
    if abs(n) >= 1e5: return f"{sym}{n / 1e5:.2f} L"
    return money(n, sym)


def num(n, dp=1):
    if n is None: return "–"
    n = round(n, dp) + 0.0  # + 0.0 turns -0.0 into 0.0
    return f"{n:,.{dp}f}".rstrip("0").rstrip(".") if dp else f"{n:,.0f}"


def next_code(db, table, prefix):
    y = today().year
    pre = f"{prefix}-{y}-"
    codes = [r["code"] for r in db.q(f"SELECT code FROM {table} WHERE code LIKE ?", [pre + "%"])]
    n = max([int(c[len(pre):]) for c in codes if c[len(pre):].isdigit()] or [0]) + 1
    return f"{pre}{n:04d}"


# ---- audit log: every row stores the hash of the row before it, so edits are detectable ----
def _hash(prev, *parts):
    return hashlib.sha256("|".join([prev] + [str(p) for p in parts]).encode()).hexdigest()


def audit(db, username, action, entity="", entity_id="", detail=""):
    last = db.one("SELECT row_hash FROM audit_log ORDER BY id DESC LIMIT 1")
    prev = last["row_hash"] if last else "0" * 64
    ts = now()
    db.insert("audit_log", ts=ts, username=username, action=action, entity=entity, entity_id=str(entity_id), detail=detail,
              prev_hash=prev, row_hash=_hash(prev, ts, username, action, entity, entity_id, detail))


def verify_audit(db):
    prev = "0" * 64
    for r in db.q("SELECT * FROM audit_log ORDER BY id"):
        if r["prev_hash"] != prev or r["row_hash"] != _hash(prev, r["ts"], r["username"], r["action"], r["entity"], r["entity_id"], r["detail"]):
            return False, r["id"]
        prev = r["row_hash"]
    return True, None
