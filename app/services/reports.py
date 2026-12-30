"""Report definitions plus CSV, Excel and PDF writers."""
import csv, io
from xml.sax.saxutils import escape
from ..util import show_date, num, now
from . import scoring

REPORTS = {"vendors": ("Vendor performance", "Scores, delivery, quality and risk for every vendor"), "orders": ("Purchase orders and delivery", "Every order with promised date, actual date and delay"),
           "quality": ("Quality inspections and rejections", "Inspected, rejected and returned quantities"), "quotations": ("Quotation comparison", "Quotes received for each request"),
           "invoices": ("Invoices and payments", "Three-way match result and payment status")}


def build(db, kind, f):
    cond, a = [], []
    def flt(col, key, op="="):
        if f.get(key): cond.append(f"{col}{op}?"); a.append(f[key])
    J = "JOIN vendors v ON v.id=p.vendor_id JOIN items i ON i.id=p.item_id JOIN categories c ON c.id=i.category_id"
    if kind == "vendors":
        cols = ["Rank", "Vendor", "Status", "Orders", "Score", "Price", "Quality", "Delivery", "Fulfilment", "Reliability", "On time %", "Avg delay (days)", "Rejected %", "Trend", "Risk"]
        rows = []
        for r in scoring.scorecards(db, category_id=int(f["category"]) if f.get("category") else None):
            if f.get("vendor") and str(r["vendor"]["id"]) != str(f["vendor"]): continue
            R = lambda x: None if x is None else round(x, 1)
            rows.append([r["rank"], r["vendor"]["name"], r["vendor"]["status"], r["m"]["orders"], R(r["score"])] + [R(r["c"][k]) for k, _ in scoring.COMPONENTS] + [R(r["m"]["on_time"]), R(r["m"]["avg_delay"]), R(r["m"]["reject"]), r["trend"]["label"], r["risk"]])
        return cols, rows
    date = {"orders": "p.order_date", "quality": "n.inspection_date", "quotations": "substr(q.submitted_at,1,10)", "invoices": "n.invoice_date"}[kind]
    flt(date, "from", ">="); flt(date, "to", "<="); flt("v.id", "vendor"); flt("c.id", "category")
    if kind == "orders": flt("p.status", "status")
    W = (" WHERE " + " AND ".join(cond)) if cond else ""
    if kind == "orders":
        cols = ["Order", "Vendor", "Item", "Category", "Ordered qty", "Received qty", "Unit price", "Order value", "Order date", "Promised", "Delivered", "Delay (days)", "Status"]
        from ..util import pdate
        rows = [[r["code"], r["vendor"], r["item"], r["category"], r["quantity"], r["received_qty"], r["unit_price"], r["order_value"], r["order_date"], r["promised_date"], r["actual_date"],
                 (pdate(r["actual_date"]) - pdate(r["promised_date"])).days if r["actual_date"] and r["promised_date"] else None, r["status"]]
                for r in db.q(f"SELECT p.*, v.name AS vendor, i.name AS item, c.name AS category FROM purchase_orders p {J}{W} ORDER BY p.order_date DESC, p.id DESC", a)]
    elif kind == "quality":
        cols = ["Order", "Vendor", "Item", "Inspected on", "Inspected qty", "Rejected qty", "Rejected %", "Returned qty", "Defect type", "Result"]
        rows = [[r["code"], r["vendor"], r["item"], r["inspection_date"], r["inspected_qty"], r["rejected_qty"], round(100 * r["rejected_qty"] / r["inspected_qty"], 1) if r["inspected_qty"] else None, r["returned_qty"], r["defect_type"], r["result"]]
                for r in db.q(f"SELECT n.*, p.code, v.name AS vendor, i.name AS item FROM inspections n JOIN purchase_orders p ON p.id=n.po_id {J}{W} ORDER BY n.inspection_date DESC", a)]
    elif kind == "quotations":
        cols = ["RFQ", "Item", "Quantity", "Vendor", "Unit price", "Total", "Lead time (days)", "Payment days", "Warranty (months)", "Meets spec", "Status"]
        rows = [[r["code"], r["item"], r["quantity"], r["vendor"], r["unit_price"], round(r["quantity"] * r["unit_price"], 2), r["lead_time_days"], r["payment_days"], r["warranty_months"], r["spec_match"], r["status"]]
                for r in db.q(f"SELECT q.*, f.code, i.name AS item, r.quantity, v.name AS vendor FROM quotations q JOIN rfqs f ON f.id=q.rfq_id JOIN requisitions r ON r.id=f.requisition_id JOIN items i ON i.id=r.item_id JOIN categories c ON c.id=i.category_id JOIN vendors v ON v.id=q.vendor_id{W} ORDER BY f.id DESC, q.unit_price", a)]
    else:
        cols = ["Invoice", "Order", "Vendor", "Invoice date", "Due date", "Quantity", "Unit price", "Amount", "Match", "Note", "Payment"]
        rows = [[r["invoice_no"], r["code"], r["vendor"], r["invoice_date"], r["due_date"], r["quantity"], r["unit_price"], r["amount"], r["match_status"], r["match_note"], r["payment_status"]]
                for r in db.q(f"SELECT n.*, p.code, v.name AS vendor FROM invoices n JOIN purchase_orders p ON p.id=n.po_id {J}{W} ORDER BY n.invoice_date DESC", a)]
    return cols, rows


def safe(v):
    """Stops spreadsheet programs from running text that starts like a formula."""
    return "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v


def to_csv(cols, rows):
    f = io.StringIO(); w = csv.writer(f); w.writerow(cols)
    w.writerows([[("" if v is None else safe(v)) for v in r] for r in rows])
    return io.BytesIO(f.getvalue().encode("utf-8-sig"))


def to_xlsx(title, cols, rows, note):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = Workbook(); ws = wb.active; ws.title = title[:31]
    ws["A1"], ws["A2"] = title, note; ws["A1"].font = Font(bold=True, size=14); ws["A2"].font = Font(color="666666")
    ws.append([]); ws.append(cols)
    for c in ws[4]: c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="17403A"); c.alignment = Alignment(wrap_text=True, vertical="center")
    for r in rows: ws.append([safe(v) for v in r])
    for i, c in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = min(42, max([len(str(c))] + [len(str(r[i - 1])) for r in rows[:200] if r[i - 1] is not None]) + 3)
        if any(isinstance(r[i - 1], float) for r in rows[:50]):
            for cell in ws[get_column_letter(i)][4:]: cell.number_format = "#,##0.##"
    ws.freeze_panes = "A5"; ws.auto_filter.ref = f"A4:{get_column_letter(len(cols))}{max(4, len(rows) + 4)}"
    b = io.BytesIO(); wb.save(b); b.seek(0); return b


def _doc(b, title, wide):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate
    def foot(c, d):
        c.setFont("Helvetica", 8); c.setFillGray(.4); c.drawRightString(d.pagesize[0] - 36, 20, f"Page {d.page}"); c.drawString(36, 20, title)
    d = SimpleDocTemplate(b, pagesize=landscape(A4) if wide else A4, leftMargin=36, rightMargin=36, topMargin=34, bottomMargin=36, title=title)
    return d, foot


def _pdf(v):
    if v is None: return "-"
    if isinstance(v, float): return num(v, 2)
    s = str(v)
    if len(s) == 10 and s[4] == s[7] == "-": return show_date(s)
    return escape(s.replace("₹", "Rs. ").replace("–", "-"))


def to_pdf(title, cols, rows, note):
    from reportlab.platypus import Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
    ss = getSampleStyleSheet(); cell = ParagraphStyle("c", parent=ss["Normal"], fontSize=7, leading=8.6); head = ParagraphStyle("h", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")
    b = io.BytesIO(); d, foot = _doc(b, title, True)
    wt = [max(5, min(22, max([len(c) * .75] + [len(_pdf(r[i])) for r in rows[:150]]))) for i, c in enumerate(cols)]
    T = Table([[Paragraph(escape(c), head) for c in cols]] + [[Paragraph(_pdf(v), cell) for v in r] for r in rows], repeatRows=1, colWidths=[d.width * w / sum(wt) for w in wt])
    T.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#17403A")), ("LINEBELOW", (0, 1), (-1, -1), .25, colors.HexColor("#CCCCCC")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    d.build([Paragraph(escape(title), ss["Title"]), Paragraph(_pdf(note), ss["Normal"]), Spacer(1, 8), T], onFirstPage=foot, onLaterPages=foot)
    b.seek(0); return b


def po_pdf(po, company, sample):
    from reportlab.platypus import Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib import colors
    ss = getSampleStyleSheet(); P = lambda t, s="Normal": Paragraph(_pdf(t), ss[s])
    b = io.BytesIO(); d, foot = _doc(b, f"Purchase order {po['code']}", False)
    info = Table([[P("Order number"), P(po["code"]), P("Order date"), P(po["order_date"])], [P("Vendor"), P(po["vendor"]), P("Deliver by"), P(po["promised_date"])],
                  [P("Vendor address"), P(", ".join(x for x in (po["address"], po["city"]) if x) or "-"), P("Payment terms"), P(f"{po['payment_days']} days")], [P("Vendor contact"), P(po["contact_person"] or "-"), P("Status"), P(po["status"])]], colWidths=[90, 180, 90, 160])
    info.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#BBBBBB")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    ln = Table([["Item", "Quantity", "Unit price (Rs.)", "Amount (Rs.)"], [P(po["item"]), f"{num(po['quantity'], 2)} {po['unit'] or ''}", f"{po['unit_price']:,.2f}", f"{po['order_value']:,.2f}"], ["", "", "Total", f"{po['order_value']:,.2f}"]], colWidths=[220, 90, 105, 105])
    ln.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#17403A")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#BBBBBB")), ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("FONTNAME", (2, 2), (-1, 2), "Helvetica-Bold"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    el = [P(company, "Heading2"), P("Purchase order", "Title")]
    if sample: el.append(P("SAMPLE DATA - this is a demonstration document, not a real order."))
    el += [Spacer(1, 8), info, Spacer(1, 14), ln, Spacer(1, 16), P("Specification: " + (po["specification"] or "As agreed")), Spacer(1, 40), P("Authorised signature: ______________________________")]
    d.build(el, onFirstPage=foot, onLaterPages=foot); b.seek(0); return b
